import logging
import os
import subprocess
from pathlib import Path
from typing import Dict, Optional

import onnxruntime as ort
import requests

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("RenderPrep.Config")

APP_NAME = "RenderPrep AI Studio"
APP_VERSION = "1.0"

# Base installation directory (read-only inside WindowsApps / Program Files for MSIX, writable for Portable)
BASE_DIR = Path(__file__).resolve().parent.parent


def _is_writable_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".write_probe_{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _detect_packaged_mode() -> bool:
    if os.environ.get("RENDERPREP_PACKAGED") == "1":
        return True
    norm = str(BASE_DIR).replace("/", "\\").lower()
    if "\\windowsapps\\" in norm or "\\program files" in norm:
        return True
    return not _is_writable_dir(BASE_DIR)


IS_PACKAGED = _detect_packaged_mode()

# Writable root: inside install folder for Portable (user preference), or %LOCALAPPDATA%\RenderPrepAIStudio when OS locks install dir (MSIX)
if IS_PACKAGED:
    _local_app_data = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    WRITABLE_ROOT = (_local_app_data / "RenderPrepAIStudio").resolve()
else:
    WRITABLE_ROOT = BASE_DIR

_data_dir_setting = Path(os.environ.get("UPGRADE4K_DATA_DIR", "data")).expanduser()
DATA_DIR = (
    _data_dir_setting
    if _data_dir_setting.is_absolute()
    else WRITABLE_ROOT / _data_dir_setting
).resolve()

MODELS_DIR = BASE_DIR / "models"
USER_MODELS_DIR = (WRITABLE_ROOT / "models").resolve()
INPUTS_DIR = (WRITABLE_ROOT / "inputs").resolve()
OUTPUTS_DIR = (WRITABLE_ROOT / "outputs").resolve()
TEMP_DIR = (WRITABLE_ROOT / "temp").resolve()

for _d in [DATA_DIR, USER_MODELS_DIR, INPUTS_DIR, OUTPUTS_DIR, TEMP_DIR]:
    _d.mkdir(parents=True, exist_ok=True)
if not IS_PACKAGED:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)

# Dynamic output directory (defaults to install dir's outputs/ in Portable, or AppData outputs/ in MSIX)
current_output_dir: Path = OUTPUTS_DIR


def get_output_dir() -> Path:
    global current_output_dir
    current_output_dir.mkdir(parents=True, exist_ok=True)
    return current_output_dir


def set_output_dir(new_path_str: str) -> Path:
    global current_output_dir
    clean = new_path_str.strip('"\' \t\r\n')
    if not clean:
        current_output_dir = OUTPUTS_DIR
    else:
        p = Path(clean).expanduser()
        if not p.is_absolute():
            p = WRITABLE_ROOT / p
        p = p.resolve()
        p.mkdir(parents=True, exist_ok=True)
        current_output_dir = p
    return current_output_dir


def find_model_path(filename: str) -> Optional[Path]:
    """Locate a bundled model in MODELS_DIR first, then USER_MODELS_DIR."""
    for folder in (MODELS_DIR, USER_MODELS_DIR):
        candidate = folder / filename
        if candidate.is_file() and candidate.stat().st_size > 1024 * 1024:
            return candidate
    return None


# Registry of 4 bundled ONNX Super-Resolution models (DirectML GPU accelerated on NVIDIA/AMD/Intel)
MODEL_REGISTRY: Dict[str, dict] = {
    "4x-ultrasharp": {
        "name": "4x-UltraSharp Pro (Glass, Crystal & Architectural Detail)",
        "description": "Crisp specular reflections, glass caustics, fine wood grain, and zero plastic blur.",
        "filename": "4x-UltraSharp.onnx",
        "scale": 4,
        "url": "",
        "size_mb": 64.0,
    },
    "realesrgan-x4plus": {
        "name": "Real-ESRGAN x4 Plus",
        "description": "Balanced photographic restoration for interiors, landscapes, portraits, wood, and fabric.",
        "filename": "RealESRGAN_x4plus.onnx",
        "scale": 4,
        "url": "",
        "size_mb": 64.0,
    },
    "realesrgan-x4plus-anime": {
        "name": "Real-ESRGAN Anime 6B",
        "description": "Optimized for 2D illustrations, line art, conceptual sketches, and clean graphics.",
        "filename": "RealESRGAN_x4plus_anime_6B.onnx",
        "scale": 4,
        "url": "",
        "size_mb": 17.1,
    },
    "realesr-general-x4v3": {
        "name": "Real-ESRGAN General v3 Fast",
        "description": "Ultra-lightweight and blazing fast for quick previews and JPEG artifact cleanup.",
        "filename": "realesr-general-x4v3.onnx",
        "scale": 4,
        "url": "",
        "size_mb": 4.6,
    },
}

DEFAULT_MODEL_KEY = "4x-ultrasharp"

# Registry of ONNX Inpainting model (Big-LaMa offline)
INPAINT_MODEL_REGISTRY: Dict[str, dict] = {
    "big-lama": {
        "name": "Big-LaMa ONNX (Smart Object & Corner Reconstruction)",
        "description": "Fourier convolution inpainting (~198MB) running 100% offline with crisp edge & texture continuity.",
        "filename": "lama_fp32.onnx",
        "url": "https://huggingface.co/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx",
        "size_mb": 198.4,
        "min_bytes": 180 * 1024 * 1024,
    }
}

DEFAULT_INPAINT_MODEL_KEY = "big-lama"

_cached_device_info: Optional[dict] = None


def _detect_windows_gpu_name() -> str:
    """Query the primary DirectX 12 GPU adapter name on Windows without requiring PyTorch."""
    if os.name != "nt":
        return "DirectML GPU"
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        out = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-CimInstance Win32_VideoController | Where-Object { $_.Name -notlike '*Basic*' } | Sort-Object AdapterRAM -Descending | Select-Object -First 1 -ExpandProperty Name)",
            ],
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
            text=True,
            timeout=4,
        ).strip()
        if out:
            return out
    except Exception:
        pass
    return "DirectML GPU (DX12)"


def get_device_info() -> dict:
    """Detect ONNX Runtime DirectML (NVIDIA / AMD / Intel) or CPU fallback."""
    global _cached_device_info
    if _cached_device_info is not None:
        return dict(_cached_device_info)

    providers = ort.get_available_providers()
    if "DmlExecutionProvider" in providers:
        gpu_name = _detect_windows_gpu_name()
        _cached_device_info = {
            "device": "directml",
            "device_name": gpu_name,
            "vram_gb": 0,
            "providers": providers,
            "status": f"DirectML GPU: {gpu_name}",
        }
    else:
        _cached_device_info = {
            "device": "cpu",
            "device_name": "CPU",
            "vram_gb": 0,
            "providers": providers,
            "status": "CPU Mode (ONNX Runtime)",
        }
    return dict(_cached_device_info)


def download_model(model_key: str) -> Path:
    """Locate bundled ONNX upscaler model (or download if URL configured)."""
    if model_key not in MODEL_REGISTRY:
        raise ValueError(f"Invalid model key: {model_key}")

    info = MODEL_REGISTRY[model_key]
    existing = find_model_path(info["filename"])
    if existing is not None:
        return existing

    url = info.get("url", "")
    if not url:
        raise FileNotFoundError(
            f"Bundled model file not found: {info['filename']} (checked {MODELS_DIR} and {USER_MODELS_DIR})"
        )

    target_dir = USER_MODELS_DIR if IS_PACKAGED else MODELS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    model_path = target_dir / info["filename"]
    tmp_path = model_path.with_suffix(".onnx.tmp")

    logger.info(f"Downloading model {info['name']} from {url}...")
    try:
        response = requests.get(url, stream=True, timeout=90)
        response.raise_for_status()
        with open(tmp_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    f.write(chunk)
        if model_path.exists():
            model_path.unlink()
        tmp_path.rename(model_path)
        return model_path
    except Exception as exc:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"Failed to download model {model_key}: {exc}") from exc


def get_inpaint_model_status(model_key: str = DEFAULT_INPAINT_MODEL_KEY) -> dict:
    """Return offline installation status for the ONNX Big-LaMa model."""
    if model_key not in INPAINT_MODEL_REGISTRY:
        raise ValueError(f"Invalid inpaint model key: {model_key}")
    info = INPAINT_MODEL_REGISTRY[model_key]
    min_bytes = int(info.get("min_bytes", 1024 * 1024))
    found = find_model_path(info["filename"])
    installed = bool(found is not None and found.stat().st_size >= min_bytes)
    actual_size_mb = round(found.stat().st_size / (1024 * 1024), 1) if found is not None else 0.0
    default_path = (USER_MODELS_DIR if IS_PACKAGED else MODELS_DIR) / info["filename"]
    return {
        "key": model_key,
        "name": info["name"],
        "description": info["description"],
        "filename": info["filename"],
        "expected_size_mb": info["size_mb"],
        "actual_size_mb": actual_size_mb,
        "installed": installed,
        "path": str(found or default_path),
    }


def download_inpaint_model(model_key: str = DEFAULT_INPAINT_MODEL_KEY, progress_callback=None) -> Path:
    """Return bundled lama_fp32.onnx or download it once for permanent offline use."""
    if model_key not in INPAINT_MODEL_REGISTRY:
        raise ValueError(f"Invalid inpaint model key: {model_key}")

    info = INPAINT_MODEL_REGISTRY[model_key]
    min_bytes = int(info.get("min_bytes", 1024 * 1024))
    existing = find_model_path(info["filename"])
    if existing is not None and existing.stat().st_size >= min_bytes:
        size_mb = round(existing.stat().st_size / (1024 * 1024), 1)
        if progress_callback:
            progress_callback(100.0, size_mb, size_mb)
        return existing

    target_dir = USER_MODELS_DIR if IS_PACKAGED else MODELS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    model_path = target_dir / info["filename"]
    tmp_path = model_path.with_suffix(".onnx.tmp")

    logger.info(f"Downloading inpaint model {info['name']} from {info['url']}...")
    try:
        response = requests.get(info["url"], stream=True, timeout=120)
        response.raise_for_status()
        total_size = int(response.headers.get("content-length", 0))
        downloaded = 0

        with open(tmp_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    f.write(chunk)
                    downloaded += len(chunk)
                    if total_size > 0 and progress_callback:
                        pct = min(99.0, (downloaded / total_size) * 100.0)
                        progress_callback(
                            round(pct, 1),
                            round(downloaded / (1024 * 1024), 1),
                            round(total_size / (1024 * 1024), 1),
                        )

        if tmp_path.stat().st_size < min_bytes:
            raise RuntimeError(
                f"Downloaded model is incomplete ({tmp_path.stat().st_size} < {min_bytes} bytes)."
            )

        if model_path.exists():
            model_path.unlink()
        tmp_path.rename(model_path)
        if progress_callback:
            final_mb = round(model_path.stat().st_size / (1024 * 1024), 1)
            progress_callback(100.0, final_mb, final_mb)
        logger.info(f"Successfully downloaded inpaint model: {model_path.name}")
        return model_path
    except Exception as exc:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        logger.error(f"Error downloading inpaint model {model_key}: {exc}")
        raise RuntimeError(f"Failed to download model {model_key}: {exc}") from exc
