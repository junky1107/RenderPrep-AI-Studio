"""Local Cycles final-render adapter for the material studio."""

from __future__ import annotations

import json
import hashlib
import logging
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import re
from collections import deque
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import quote

from PIL import Image

from app.config import BASE_DIR, OUTPUTS_DIR, TEMP_DIR
from app.material_output_paths import OutputPathError, plan_render_outputs
from app.material_scene_spec import SceneSpecError, resolve_scene_spec, scene_spec_hash
from app.material_quality import QualityProfileError, resolve_quality
from app.material_surface import MaterialSurfaceError, resolve_map_uv, resolve_surface

RENDER_OUTPUT_DIR = OUTPUTS_DIR / "material_renders"
MATERIAL_PREVIEW_DIR = TEMP_DIR / "material_previews"
WORKER_SCRIPT = Path(__file__).with_name("cycles_render_worker.py")
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".exr"}
MAX_BATCH_RENDER_ITEMS = 100
_INVALID_OUTPUT_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_CYCLES_RENDER_LOCK = threading.Lock()
logger = logging.getLogger(__name__)


class MaterialRenderError(RuntimeError):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


class MaterialRenderCancelled(MaterialRenderError):
    def __init__(self, message: str = "Render đã được hủy."):
        super().__init__(message, 409)


def _notify_progress(progress_callback, update: Dict[str, Any]) -> None:
    """Progress reporting is observational and must not invalidate a render."""
    if not progress_callback:
        return
    try:
        progress_callback(update)
    except Exception:
        logger.warning("Material render progress callback failed.", exc_info=True)


def _stop_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            subprocess.run(
                ["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
                check=False,
                creationflags=creationflags,
            )
        except (OSError, subprocess.TimeoutExpired):
            process.terminate()
    else:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _run_cancellable_process(
    command,
    cwd: Path,
    timeout_seconds: int,
    cancel_event: Optional[threading.Event],
    progress_callback=None,
):
    """Run a child process while streaming status and honoring cancellation."""
    if cancel_event is not None and cancel_event.is_set():
        raise MaterialRenderCancelled()
    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        cwd=str(cwd),
        creationflags=creationflags,
    )
    lines = deque(maxlen=500)
    output_queue = queue.Queue()

    def collect_output():
        try:
            if process.stdout is not None:
                for line in process.stdout:
                    output_queue.put(line)
        finally:
            if process.stdout is not None:
                process.stdout.close()
            output_queue.put(None)

    reader = threading.Thread(target=collect_output, name="CyclesOutputReader", daemon=True)
    reader.start()
    def emit_progress(update):
        _notify_progress(progress_callback, update)

    last_progress_percent = 0
    if progress_callback:
        emit_progress({
            "stage": "rendering",
            "message": "Blender Cycles đang render.",
            "progress": {"percent": 0, "samples": 0, "samples_total": None},
        })
    started_at = time.monotonic()
    eof = False
    last_stage = "rendering"
    while True:
        if cancel_event is not None and cancel_event.is_set():
            _stop_process(process)
            reader.join(timeout=1)
            raise MaterialRenderCancelled()
        if time.monotonic() - started_at > timeout_seconds:
            _stop_process(process)
            reader.join(timeout=1)
            raise MaterialRenderError("Render Cycles vượt quá thời gian cho phép (tối đa 2 giờ).", 504)
        try:
            line = output_queue.get(timeout=0.1)
        except queue.Empty:
            line = ""
        if line is None:
            eof = True
        elif line:
            lines.append(line)
            lower = line.lower()
            stage = "denoising" if "denois" in lower else "finalizing" if "composit" in lower else "rendering"
            sample_match = re.search(r"\bSample\s+(\d+)\s*/\s*(\d+)\b", line, re.IGNORECASE)
            if sample_match:
                samples_done = int(sample_match.group(1))
                samples_total = max(1, int(sample_match.group(2)))
                sample_percent = min(90, round(90 * samples_done / samples_total))
                last_progress_percent = max(last_progress_percent, sample_percent)
                emit_progress({
                    "stage": "rendering",
                    "message": f"Cycles đang render • Sample {samples_done}/{samples_total}",
                    "progress": {
                        "percent": last_progress_percent,
                        "samples": samples_done,
                        "samples_total": samples_total,
                    },
                })
            elif stage != last_stage:
                if stage == "denoising":
                    last_progress_percent = max(last_progress_percent, 94)
                elif stage == "finalizing":
                    last_progress_percent = max(last_progress_percent, 97)
                emit_progress({
                    "stage": stage,
                    "message": line.strip()[:300],
                    "progress": {"percent": last_progress_percent},
                })
            last_stage = stage
        if process.poll() is not None and eof:
            break
    return process.returncode, "".join(lines)


def find_blender_executable() -> Optional[Path]:
    """Find the pinned portable runtime, an explicit override, or a system install."""
    override = os.environ.get("UPGRADE4K_BLENDER_PATH", "").strip().strip('"')
    candidates = [Path(override)] if override else []
    candidates.extend([
        BASE_DIR / "render_runtime" / "blender-4.5.14-windows-x64" / "blender.exe",
        BASE_DIR / "render_runtime" / "blender" / "blender.exe",
        BASE_DIR / "render_runtime" / "blender.exe",
        BASE_DIR / "Upgrade4K_Portable" / "render_runtime" / "blender-4.5.14-windows-x64" / "blender.exe",
        BASE_DIR / "Upgrade4K_Portable" / "render_runtime" / "blender" / "blender.exe",
        BASE_DIR.parent / "Upgrade4K_Portable" / "render_runtime" / "blender-4.5.14-windows-x64" / "blender.exe",
        BASE_DIR.parent / "Upgrade4K_Portable" / "render_runtime" / "blender" / "blender.exe",
    ])
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate.resolve()
        except OSError:
            continue
    located = shutil.which("blender") or shutil.which("blender.exe")
    return Path(located).resolve() if located else None


def _image_path(map_data: Any, label: str) -> Optional[str]:
    if not isinstance(map_data, dict):
        return None
    raw = str(map_data.get("path") or "").strip()
    if not raw:
        return None
    try:
        path = Path(raw).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise MaterialRenderError(f"Không đọc được map {label}.", 400) from exc
    if not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS:
        raise MaterialRenderError(f"Map {label} không phải file ảnh được hỗ trợ.", 400)
    if path.stat().st_size > 2 * 1024 * 1024 * 1024:
        raise MaterialRenderError(f"Map {label} vượt quá giới hạn 2 GB.", 413)
    return str(path)


def _clamp_number(value: Any, default: float, minimum: float, maximum: float) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    if not (result == result and abs(result) != float("inf")):
        return default
    return max(minimum, min(maximum, result))


def _cycles_roughness_multiplier(scene: Dict[str, Any]) -> float:
    response = scene.get("material_response") or {}
    return _clamp_number(response.get("roughness_multiplier"), 1.0, 0.25, 2.0)


def _resolve_cycles_roughness(roughness: Any, scene: Dict[str, Any]) -> float:
    base_roughness = _clamp_number(roughness, 0.3, 0.0, 1.0)
    return _clamp_number(base_roughness * _cycles_roughness_multiplier(scene), base_roughness, 0.0, 1.0)


def _safe_output_component(value: Any, fallback: str) -> str:
    """Keep readable material names while preventing Windows/path traversal names."""
    raw = str(value or "").strip()
    safe = _INVALID_OUTPUT_NAME.sub("_", raw).strip(" .")
    if not safe:
        safe = fallback
    if safe.split(".", 1)[0].upper() in {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{number}" for number in range(1, 10)),
        *(f"LPT{number}" for number in range(1, 10)),
    }:
        safe = f"_{safe}"
    return safe[:100].rstrip(" .") or fallback


def _validated_render_output_path(output_path: Optional[Path], allow_preview: bool = False) -> Optional[Path]:
    if output_path is None:
        return None
    try:
        resolved = Path(output_path).expanduser().resolve()
        allowed_roots = [RENDER_OUTPUT_DIR.resolve()]
        if allow_preview:
            allowed_roots.append(MATERIAL_PREVIEW_DIR.resolve())
        if not any(resolved != root and resolved.is_relative_to(root) for root in allowed_roots):
            raise ValueError("output path outside render roots")
    except (OSError, RuntimeError, ValueError) as exc:
        raise MaterialRenderError("Đường dẫn ảnh render phải nằm trong thư mục material_renders.", 400) from exc
    if resolved.suffix.lower() != ".png":
        raise MaterialRenderError("Ảnh render hiện chỉ hỗ trợ định dạng PNG.", 400)
    return resolved


def material_preview_output_path(session_id: str, revision: int) -> Path:
    """Create a bounded preview path under the private temporary preview cache."""
    if not isinstance(session_id, str) or not re.fullmatch(r"[0-9a-f]{32}", session_id):
        raise MaterialRenderError("Mã phiên preview không hợp lệ.", 400)
    if isinstance(revision, bool) or not isinstance(revision, (int, str)):
        raise MaterialRenderError("Lần cập nhật preview không hợp lệ.", 400)
    if isinstance(revision, str) and not re.fullmatch(r"[0-9]{1,16}", revision):
        raise MaterialRenderError("Lần cập nhật preview không hợp lệ.", 400)
    try:
        revision_number = int(revision)
    except (TypeError, ValueError) as exc:
        raise MaterialRenderError("Lần cập nhật preview không hợp lệ.", 400) from exc
    if revision_number < 1 or revision_number > 2**53 - 1:
        raise MaterialRenderError("Lần cập nhật preview nằm ngoài giới hạn.", 400)
    return MATERIAL_PREVIEW_DIR / session_id / f"{revision_number}.png"


def _build_render_provenance(spec: Dict[str, Any], worker_metadata: Dict[str, Any]) -> Dict[str, Any]:
    """Create a portable render record without copying local source paths."""
    inputs = {}
    for role in ("base_color", "bump", "normal", "noise"):
        raw_path = spec.get(role)
        if not raw_path:
            continue
        path = Path(raw_path)
        if not path.is_file():
            raise MaterialRenderError(f"Không còn đọc được map {role} để ghi metadata render.", 500)
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        try:
            with Image.open(path) as image:
                dimensions = [int(image.width), int(image.height)]
        except Exception as exc:
            raise MaterialRenderError(f"Không đọc được kích thước map {role} để ghi metadata render.", 500) from exc
        inputs[role] = {"sha256": digest.hexdigest(), "size": dimensions}

    params = {
        key: spec.get(key)
        for key in (
            "level", "roughness", "cycles_roughness", "cycles_roughness_multiplier", "surface_mode", "normal_strength", "height_amount",
            "bump_amount", "bump_distance_mm", "cycles_height_distance_multiplier", "ior", "texture_scale",
            "tiling_u", "tiling_v", "rotation_degrees", "uv_crop_center_u", "uv_crop_center_v",
            "uv_crop_size_u", "uv_crop_size_v", "metalness", "clearcoat",
            "clearcoat_rough", "refract_amount", "opacity", "map_uv", "map_color_space",
            "normal_convention",
        )
    }
    record = {
        "schema_version": 1,
        "engine": "Blender Cycles",
        "worker": {
            "blender_version": str(worker_metadata.get("blender_version") or "unknown")[:80],
            "device": str(worker_metadata.get("device") or "unknown")[:80],
            "device_name": str(worker_metadata.get("device_name") or "")[:160],
            "warnings": [str(value)[:500] for value in worker_metadata.get("warnings", [])[:20]],
        },
        "scene_preset": spec.get("scene_preset"),
        "scene_hash": spec.get("scene_hash"),
        "scene": spec.get("scene"),
        "camera": spec.get("camera"),
        "light_angle": spec.get("light_angle"),
        "environment_preset": spec.get("environment_preset"),
        "material": {"name": str(spec.get("name") or "Material")[:120], "params": params, "inputs": inputs},
        "quality": {
            "profile": spec.get("quality_profile"),
            "width": spec.get("width"),
            "height": spec.get("height"),
            "samples": spec.get("samples"),
            "min_samples": spec.get("min_samples"),
            "noise_threshold": spec.get("noise_threshold"),
            "denoise": spec.get("denoise"),
            "output_depth": spec.get("output_depth"),
        },
    }
    canonical = json.dumps(record, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    record["snapshot_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return record


def _resolve_surface_map_uvs(surface: Dict[str, Any], scene: Dict[str, Any]) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """Resolve independent UV transforms for the preview object and room surfaces."""
    room = scene.get("room") or {}
    material_response = scene.get("material_response") or {}
    material_uv_defaults: Dict[str, Any] = {}
    if material_response.get("align_object_maps_to_normal") and surface.get("maps", {}).get("normal", {}).get("enabled"):
        unscaled_surface = {**surface, "geometry_uv_defaults": {"material": {}}}
        normal_uv = resolve_map_uv(unscaled_surface, "normal", "material")
        for role in ("base_color", "height", "noise"):
            role_map = surface.get("maps", {}).get(role) or {}
            if not role_map.get("enabled"):
                continue
            current_uv = resolve_map_uv(unscaled_surface, role, "material")
            role_override = role_map.get("uv") or {}
            for axis in ("u", "v"):
                repeat_key = f"repeat_{axis}"
                if repeat_key in role_override:
                    continue
                current_repeat = current_uv[repeat_key]
                if current_repeat > 0:
                    material_uv_defaults[f"{role}_repeat_{axis}"] = normal_uv[repeat_key] / current_repeat
    surface_with_geometry = {
        **surface,
        "geometry_uv_defaults": {
            "material": material_uv_defaults,
            "room_floor": {
                "repeat_u": room.get("room_repeat_u", 5.0),
                "repeat_v": room.get("room_repeat_v", 3.0),
                "normal_repeat_u": room.get("room_normal_repeat_u", room.get("room_repeat_u", 5.0)),
                "normal_repeat_v": room.get("room_normal_repeat_v", room.get("room_repeat_v", 3.0)),
                "rotation_degrees": room.get("floor_uv_rotation_degrees", 90.0),
            },
            "room_wall": {
                "repeat_u": room.get("room_repeat_u", 5.0),
                "repeat_v": room.get("room_repeat_v", 3.0),
                "normal_repeat_u": room.get("room_normal_repeat_u", room.get("room_repeat_u", 5.0)),
                "normal_repeat_v": room.get("room_normal_repeat_v", room.get("room_repeat_v", 3.0)),
            },
        },
    }
    return {
        geometry: {role: resolve_map_uv(surface_with_geometry, role, geometry) for role in surface["maps"]}
        for geometry in ("material", "room_floor", "room_wall")
    }


def render_material_cycles(
    material: Dict[str, Any],
    width: int = 2048,
    height: int = 2048,
    samples: int = 256,
    denoise: bool = True,
    camera_state: Optional[Dict[str, Any]] = None,
    light_angle: float = 75.0,
    environment_preset: str = "window_sun",
    scene_preset: str = "wood_product_v1",
    timeout_seconds: int = 3600,
    progress_callback=None,
    cancel_event: Optional[threading.Event] = None,
    output_path: Optional[Path] = None,
    quality_profile: str = "final",
    preview_quality_profile: str = "balanced",
    output_depth: int = 8,
    noise_threshold: Optional[float] = None,
    preview_session_id: Optional[str] = None,
    preview_revision: Optional[int] = None,
    render_settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    quality_profile = "preview" if quality_profile == "preview" else "final"
    is_preview = quality_profile == "preview"
    if is_preview:
        if preview_session_id is None or preview_revision is None:
            raise MaterialRenderError("Preview Cycles thiếu mã phiên hoặc phiên bản ảnh.", 400)
        expected_path = material_preview_output_path(preview_session_id, preview_revision)
        if output_path is not None and Path(output_path).resolve() != expected_path.resolve():
            raise MaterialRenderError("Đường dẫn ảnh preview không hợp lệ.", 400)
        output_path = expected_path
    if not is_preview and output_path is None:
        try:
            output_plan = plan_render_outputs([material], RENDER_OUTPUT_DIR)[0]
        except OutputPathError as exc:
            raise MaterialRenderError(str(exc), 422) from exc
        output_path = Path(output_plan["resolved_path"])
    destination_path = _validated_render_output_path(output_path, allow_preview=is_preview)
    blender = find_blender_executable()
    if not blender:
        raise MaterialRenderError(
            "Chưa có Blender Cycles portable. Hãy đặt Blender vào render_runtime\\blender-4.5.14-windows-x64 hoặc đặt biến UPGRADE4K_BLENDER_PATH.",
            503,
        )
    if not WORKER_SCRIPT.is_file():
        raise MaterialRenderError("Thiếu worker render Cycles trong gói ứng dụng.", 500)
    if not isinstance(material, dict):
        raise MaterialRenderError("Dữ liệu vật liệu không hợp lệ.", 400)

    width = int(_clamp_number(width, 2048, 256, 4096))
    height = int(_clamp_number(height, 2048, 256, 4096))
    if width * height > 16_777_216:
        raise MaterialRenderError("Kích thước render vượt giới hạn 16.7 triệu pixel.", 413)
    samples = int(_clamp_number(samples, 256, 16, 2048))
    try:
        output_depth = int(output_depth)
    except (TypeError, ValueError, OverflowError) as exc:
        raise MaterialRenderError("Độ sâu ảnh phải là 8-bit hoặc 16-bit.", 422) from exc
    if output_depth not in {8, 16}:
        raise MaterialRenderError("Độ sâu ảnh phải là 8-bit hoặc 16-bit.", 422)
    quality = {
        "profile": "final",
        "samples": samples,
        "max_samples": samples,
        "min_samples": min(samples, 64),
        "noise_threshold": _clamp_number(noise_threshold, 0.005, 0.0005, 0.05),
        "denoise": bool(denoise),
        "denoiser": "OPENIMAGEDENOISE",
        "denoising_prefilter": "ACCURATE",
        "denoising_quality": "HIGH",
    }
    if is_preview:
        try:
            quality = resolve_quality(preview_quality_profile, width, height)
        except QualityProfileError as exc:
            raise MaterialRenderError(str(exc), 422) from exc
        width = quality["width"]
        height = quality["height"]
        samples = quality["samples"]
        denoise = True

    params = material.get("params") if isinstance(material.get("params"), dict) else {}
    try:
        surface = resolve_surface(material)
    except MaterialSurfaceError as exc:
        raise MaterialRenderError(str(exc), 422) from exc
    effective_maps = surface["maps"]
    maps = {
        "base_color": effective_maps["base_color"]["asset"] or {},
        "bump": effective_maps["height"]["asset"] or {},
        "normal": effective_maps["normal"]["asset"] or {},
        "noise": effective_maps["noise"]["asset"] or {},
    }
    preview_model = str(material.get("preview_model") or "sphere")
    if preview_model not in {"sphere", "shader_ball", "box", "plank", "product_ring"}:
        preview_model = "sphere"
    camera = None
    if isinstance(camera_state, dict):
        position = camera_state.get("position")
        quaternion = camera_state.get("quaternion")
        if isinstance(position, (list, tuple)) and len(position) == 3 and isinstance(quaternion, (list, tuple)) and len(quaternion) == 4:
            position_values = [_clamp_number(value, 0.0, -10000.0, 10000.0) for value in position]
            quaternion_values = [_clamp_number(value, 0.0, -1.0, 1.0) for value in quaternion]
            if sum(value * value for value in quaternion_values) > 1e-8:
                camera = {
                    "position": position_values,
                    "quaternion": quaternion_values,
                    "fov": _clamp_number(camera_state.get("fov"), 32.0, 10.0, 100.0),
                    "aspect": _clamp_number(camera_state.get("aspect"), 1.0, 0.25, 4.0),
                }
    environment_preset = environment_preset if environment_preset in {"window_sun", "softbox_clean", "dark_luxury"} else "window_sun"
    try:
        scene = resolve_scene_spec(
            scene_preset,
            aspect=width / height,
            overrides={"camera": camera} if camera else None,
            render_settings=render_settings,
        )
    except SceneSpecError as exc:
        raise MaterialRenderError(str(exc), 422) from exc
    map_uv = _resolve_surface_map_uvs(surface, scene)
    spec = {
        "name": str(material.get("custom_name") or material.get("id") or "Material")[:120],
        "model": "legacy" if params.get("corona_model") == "legacy" else "physical",
        "base_color": _image_path(maps["base_color"], "Base Color"),
        "bump": _image_path(maps["bump"], "Bump"),
        "bump_kind": str(maps["bump"].get("map_kind") or "height"),
        "normal": _image_path(maps["normal"], "Normal"),
        "noise": _image_path(maps["noise"], "Noise"),
        "noise_kind": str(maps["noise"].get("map_kind") or "scalar"),
        "noise_target": str(params.get("noise_target") or "refraction"),
        "surface_mode": surface["mode"],
        "map_uv": map_uv,
        "map_color_space": {role: surface["maps"][role]["color_space"] for role in surface["maps"]},
        "normal_convention": surface["maps"]["normal"]["normal_convention"] or "unknown",
        "normal_strength": surface["normal_strength"],
        "height_amount": surface["height_amount"],
        "level": _clamp_number(params.get("level"), 1.0, 0.0, 1.0),
        "roughness": _clamp_number(params.get("roughness"), 0.3, 0.0, 1.0),
        "cycles_roughness": _resolve_cycles_roughness(params.get("roughness"), scene),
        "cycles_roughness_multiplier": _cycles_roughness_multiplier(scene),
        "bump_amount": _clamp_number(params.get("bump"), 0.35, 0.0, 1.0),
        "bump_distance_mm": surface["height_distance_mm"],
        "cycles_height_distance_multiplier": _clamp_number(
            (scene.get("material_response") or {}).get("height_distance_multiplier"), 1.0, 0.25, 6.0,
        ),
        "ior": _clamp_number(params.get("ior"), 1.52, 0.0, 3.0),
        "texture_scale": _clamp_number(params.get("texture_scale"), 1.0, 1.0, 3.0),
        "tiling_u": _clamp_number(params.get("tiling_u", params.get("tilingU")), 1.0, 0.1, 12.0),
        "tiling_v": _clamp_number(params.get("tiling_v", params.get("tilingV")), 1.0, 0.1, 12.0),
        "rotation_degrees": _clamp_number(params.get("rotation"), 0.0, -180.0, 180.0),
        "uv_crop_center_u": _clamp_number(params.get("uv_crop_center_u"), 0.5, 0.0, 1.0),
        "uv_crop_center_v": _clamp_number(params.get("uv_crop_center_v"), 0.5, 0.0, 1.0),
        "uv_crop_size_u": _clamp_number(params.get("uv_crop_size_u"), 1.0, 0.05, 1.0),
        "uv_crop_size_v": _clamp_number(params.get("uv_crop_size_v"), 1.0, 0.05, 1.0),
        "refract_amount": _clamp_number(params.get("refract_amount"), 0.0, 0.0, 1.0),
        "opacity": _clamp_number(params.get("opacity"), 1.0, 0.0, 1.0),
        "metalness": _clamp_number(params.get("metalness"), 0.0, 0.0, 1.0),
        "clearcoat": _clamp_number(params.get("clearcoat"), 0.0, 0.0, 1.0),
        "clearcoat_rough": _clamp_number(params.get("clearcoat_rough"), 0.2, 0.0, 1.0),
        "width": width,
        "height": height,
        "samples": samples,
        "max_samples": quality["max_samples"],
        "min_samples": quality["min_samples"],
        "noise_threshold": quality["noise_threshold"],
        "denoise": bool(denoise),
        "output_depth": 8 if is_preview else output_depth,
        "quality_profile": quality_profile,
        "preview_model": preview_model,
        "scene_preset": scene["preset_id"],
        "scene": scene,
        "scene_hash": scene_spec_hash(scene),
        "camera": None if scene.get("camera", {}).get("locked") is True else camera,
        "light_angle": _clamp_number(
            scene.get("render_settings", {}).get("lighting", {}).get("angle_degrees", light_angle),
            75.0, 0.0, 360.0,
        ),
        "environment_preset": environment_preset,
    }
    if spec["noise_target"] not in {"refraction", "roughness", "ior", "displacement", "opacity", "none"}:
        spec["noise_target"] = "refraction"
    if spec["bump_kind"] not in {"height", "normal"}:
        spec["bump_kind"] = "height"

    RENDER_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    if is_preview:
        MATERIAL_PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    render_id = uuid.uuid4().hex
    output_name = _safe_output_component(material.get("custom_name") or material.get("name") or material.get("id"), "Material")
    image_path = destination_path or (RENDER_OUTPUT_DIR / render_id / f"{output_name}.png").resolve()
    image_path.parent.mkdir(parents=True, exist_ok=True)
    if is_preview:
        for previous_preview in image_path.parent.glob("*.png"):
            if previous_preview != image_path:
                previous_preview.unlink(missing_ok=True)
    temporary_image_path = (TEMP_DIR / f"material_{render_id}.partial.png").resolve()
    metadata_path = (TEMP_DIR / f"cycles_render_{render_id}.json").resolve()
    temporary_sidecar_path = image_path.with_name(f".{image_path.name}.{render_id}.partial.json")
    sidecar_path = image_path.with_suffix(".render.json")
    spec["output_path"] = str(temporary_image_path)
    spec["metadata_path"] = str(metadata_path)

    fd, request_name = tempfile.mkstemp(prefix="material_render_", suffix=".json", dir=str(TEMP_DIR))
    request_path = Path(request_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as request_file:
            json.dump(spec, request_file, ensure_ascii=False)
        command = [
            str(blender), "--background", "--factory-startup",
            "--python-exit-code", "1", "--python", str(WORKER_SCRIPT), "--", str(request_path),
        ]
        lock_timeout = max(60, min(int(timeout_seconds), 7200))
        lock_started = time.monotonic()
        while not _CYCLES_RENDER_LOCK.acquire(timeout=0.2):
            if cancel_event is not None and cancel_event.is_set():
                raise MaterialRenderCancelled()
            if time.monotonic() - lock_started > lock_timeout:
                raise MaterialRenderError("Hết thời gian chờ GPU Cycles đang được một job khác sử dụng.", 504)
        try:
            return_code, output = _run_cancellable_process(
                command,
                cwd=blender.parent,
                timeout_seconds=lock_timeout,
                cancel_event=cancel_event,
                progress_callback=progress_callback,
            )
        finally:
            _CYCLES_RENDER_LOCK.release()
        if return_code != 0 or not temporary_image_path.is_file():
            detail = (output or "Blender không trả ảnh render.")[-5000:]
            raise MaterialRenderError(f"Cycles không hoàn tất render. Chi tiết: {detail}", 500)
        _notify_progress(
            progress_callback,
            {
                "stage": "finalizing",
                "message": "Đang kiểm tra kích thước và ghi ảnh hoàn chỉnh.",
                "progress": {"percent": 97},
            },
        )
        try:
            with Image.open(temporary_image_path) as rendered_image:
                if rendered_image.format != "PNG" or rendered_image.size != (width, height):
                    raise MaterialRenderError("Cycles trả ảnh sai định dạng hoặc sai độ phân giải.", 500)
                rendered_image.verify()
        except MaterialRenderError:
            raise
        except Exception as exc:
            raise MaterialRenderError("Ảnh render PNG chưa hoàn chỉnh hoặc không đọc được.", 500) from exc
        metadata = {}
        if metadata_path.is_file():
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise MaterialRenderError("Cycles trả thông tin render không hợp lệ.", 500) from exc
        else:
            raise MaterialRenderError("Cycles không trả metadata thiết bị render.", 500)
        provenance = _build_render_provenance(spec, metadata)
        try:
            with temporary_sidecar_path.open("w", encoding="utf-8") as sidecar_file:
                json.dump(provenance, sidecar_file, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2)
                sidecar_file.flush()
                os.fsync(sidecar_file.fileno())
        except (OSError, TypeError, ValueError) as exc:
            raise MaterialRenderError("Không ghi được metadata cạnh ảnh render.", 500) from exc
        image_existed = image_path.exists()
        os.replace(temporary_image_path, image_path)
        try:
            os.replace(temporary_sidecar_path, sidecar_path)
        except OSError as exc:
            if not image_existed:
                image_path.unlink(missing_ok=True)
            raise MaterialRenderError("Không hoàn tất được metadata cạnh ảnh render.", 500) from exc
        _notify_progress(
            progress_callback,
            {
                "stage": "finalizing",
                "message": "Đã lưu ảnh và metadata render hoàn chỉnh.",
                "progress": {"percent": 100, "samples": samples, "samples_total": samples},
            },
        )
        return {
            "success": True,
            "render_id": render_id,
            "image_url": (
                f"/api/material/previews/{preview_session_id}/{int(preview_revision)}.png"
                if is_preview else
                "/files/outputs/material_renders/" + quote(image_path.relative_to(RENDER_OUTPUT_DIR.resolve()).as_posix(), safe="/")
            ),
            "image_path": str(image_path),
            "metadata_path": None if is_preview else str(sidecar_path),
            "metadata_url": None if is_preview else "/files/outputs/material_renders/" + quote(
                sidecar_path.relative_to(RENDER_OUTPUT_DIR.resolve()).as_posix(), safe="/"
            ),
            "width": width,
            "height": height,
            "samples": samples,
            "denoise": bool(denoise),
            "quality_profile": quality_profile,
            "scene_preset": scene["preset_id"],
            "scene_hash": scene_spec_hash(scene),
            "quality_profile": quality["profile"],
            "output_depth": 8 if is_preview else output_depth,
            "engine": "Cycles",
            "device": metadata.get("device", "unknown"),
            "device_name": metadata.get("device_name", ""),
            "warnings": metadata.get("warnings", []),
        }
    finally:
        request_path.unlink(missing_ok=True)
        metadata_path.unlink(missing_ok=True)
        temporary_image_path.unlink(missing_ok=True)
        temporary_sidecar_path.unlink(missing_ok=True)


def render_material_batch_cycles(
    materials: list,
    width: int = 2048,
    height: int = 2048,
    samples: int = 256,
    denoise: bool = True,
    camera_state: Optional[Dict[str, Any]] = None,
    light_angle: float = 75.0,
    environment_preset: str = "window_sun",
    scene_preset: str = "wood_product_v1",
    preview_model: str = "sphere",
    output_depth: int = 8,
    render_settings: Optional[Dict[str, Any]] = None,
    progress_callback=None,
    cancel_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """Render a frozen material list serially into per-material output folders."""
    if not isinstance(materials, list) or not materials:
        raise MaterialRenderError("Chọn ít nhất một vật liệu để render hàng loạt.", 422)
    if len(materials) > MAX_BATCH_RENDER_ITEMS:
        raise MaterialRenderError(f"Một lượt render hỗ trợ tối đa {MAX_BATCH_RENDER_ITEMS} vật liệu.", 422)
    width = int(_clamp_number(width, 2048, 256, 4096))
    height = int(_clamp_number(height, 2048, 256, 4096))
    if width * height > 16_777_216:
        raise MaterialRenderError("Kích thước render vượt giới hạn 16.7 triệu pixel cho mỗi vật liệu.", 413)
    samples = int(_clamp_number(samples, 256, 16, 2048))
    denoise = bool(denoise)
    try:
        output_depth = int(output_depth)
    except (TypeError, ValueError, OverflowError) as exc:
        raise MaterialRenderError("Độ sâu ảnh phải là 8-bit hoặc 16-bit.", 422) from exc
    if output_depth not in {8, 16}:
        raise MaterialRenderError("Độ sâu ảnh phải là 8-bit hoặc 16-bit.", 422)
    try:
        resolve_scene_spec(scene_preset, aspect=width / height, render_settings=render_settings)
    except SceneSpecError as exc:
        raise MaterialRenderError(str(exc), 422) from exc

    for index, material in enumerate(materials, start=1):
        if not isinstance(material, dict):
            raise MaterialRenderError(f"Dữ liệu vật liệu thứ {index} không hợp lệ.", 422)
    try:
        output_plans = plan_render_outputs(materials, RENDER_OUTPUT_DIR)
    except OutputPathError as exc:
        raise MaterialRenderError(str(exc), 422) from exc

    batch_id = uuid.uuid4().hex
    run_directory = output_plans[0]["run_directory"]
    batch_root = (RENDER_OUTPUT_DIR / run_directory).resolve() if run_directory else RENDER_OUTPUT_DIR.resolve()
    try:
        batch_root.relative_to(RENDER_OUTPUT_DIR.resolve())
    except (OSError, RuntimeError, ValueError) as exc:
        raise MaterialRenderError("Không tạo được thư mục render hàng loạt an toàn.", 500) from exc

    batch_root.mkdir(parents=True, exist_ok=True)
    relative_output_dir = batch_root
    try:
        relative_output_dir = batch_root.relative_to(BASE_DIR.resolve())
    except (OSError, RuntimeError, ValueError):
        pass
    output_dir_relative = str(relative_output_dir).replace("\\", "/")

    results = []
    total = len(materials)
    for index, (material, output_plan) in enumerate(zip(materials, output_plans), start=1):
        if cancel_event is not None and cancel_event.is_set():
            _notify_progress(progress_callback, {
                "stage": "rendering",
                "message": f"Đã dừng sau {len(results)}/{total} vật liệu.",
                "progress": {"percent": round(len(results) / total * 100), "current": len(results), "total": total, "items": results, "batch_id": batch_id, "output_dir_relative": output_dir_relative},
            })
            raise MaterialRenderCancelled("Đã hủy render hàng loạt.")

        material_id = str(material.get("id") or f"material-{index}")[:128]
        display_name = str(material.get("custom_name") or material.get("name") or material_id)[:120]
        item = {
            "id": material_id,
            "name": display_name,
            "output_folder": Path(output_plan["relative_path"]).parent.as_posix(),
            "status": "rendering",
            "message": "Đang chuẩn bị scene.",
        }
        _notify_progress(progress_callback, {
            "stage": "preparing",
            "message": f"Đang chuẩn bị {index}/{total}: {display_name}",
            "progress": {"percent": round((index - 1) / total * 100), "current": index - 1, "current_material": display_name, "material_percent": 0, "total": total, "completed": sum(result["status"] == "completed" for result in results), "failed": sum(result["status"] == "failed" for result in results), "items": [*results, item], "batch_id": batch_id, "output_dir_relative": output_dir_relative},
        })
        try:
            if not isinstance(material, dict):
                raise MaterialRenderError("Dữ liệu vật liệu không hợp lệ.", 422)
            render_material = dict(material)
            render_material["preview_model"] = preview_model
            output_path = Path(output_plan["resolved_path"])

            def report_item_progress(update):
                child_progress = update.get("progress") if isinstance(update, dict) and isinstance(update.get("progress"), dict) else {}
                material_percent = int(_clamp_number(child_progress.get("percent"), 0, 0, 100))
                overall_percent = round(((index - 1) + material_percent / 100) / total * 100)
                item["message"] = str(update.get("message") or item["message"])[:300]
                if child_progress.get("samples") is not None:
                    item["samples_progress"] = child_progress.get("samples")
                    item["samples_total"] = child_progress.get("samples_total")
                _notify_progress(progress_callback, {
                    "stage": update.get("stage", "rendering"),
                    "message": f"{index}/{total} • {display_name}: {item['message']}",
                    "progress": {
                        **child_progress,
                        "percent": overall_percent,
                        "material_percent": material_percent,
                        "current": index - 1,
                        "total": total,
                        "completed": sum(result["status"] == "completed" for result in results),
                        "failed": sum(result["status"] == "failed" for result in results),
                        "current_material": display_name,
                        "items": [*results, item],
                        "batch_id": batch_id,
                        "output_dir_relative": output_dir_relative,
                    },
                })

            rendered = render_material_cycles(
                material=render_material,
                width=width,
                height=height,
                samples=samples,
                denoise=denoise,
                camera_state=camera_state,
                light_angle=light_angle,
                environment_preset=environment_preset,
                scene_preset=scene_preset,
                render_settings=render_settings,
                output_depth=output_depth,
                progress_callback=report_item_progress,
                cancel_event=cancel_event,
                output_path=output_path,
            )
            item.update({
                "status": "completed",
                "message": "Render hoàn tất.",
                "image_url": rendered.get("image_url"),
                "width": rendered.get("width"),
                "height": rendered.get("height"),
                "samples": rendered.get("samples"),
                "device": rendered.get("device"),
                "device_name": rendered.get("device_name"),
                "warnings": rendered.get("warnings", []),
            })
        except MaterialRenderCancelled:
            raise
        except Exception as exc:
            item.update({"status": "failed", "message": str(exc)[:500] or "Render thất bại."})
            logger.warning("Material batch render failed for %s: %s", material_id, item["message"])
        results.append(item)
        completed_count = sum(result["status"] == "completed" for result in results)
        failed_count = sum(result["status"] == "failed" for result in results)
        _notify_progress(progress_callback, {
            "stage": "finalizing" if index == total else "rendering",
            "message": f"Đã xong {index}/{total}: {display_name}",
            "progress": {"percent": round(index / total * 100), "current": index, "total": total, "completed": completed_count, "failed": failed_count, "items": results, "batch_id": batch_id, "output_dir_relative": output_dir_relative},
        })

    completed_count = sum(result["status"] == "completed" for result in results)
    failed_count = len(results) - completed_count
    return {
        "success": True,
        "batch_id": batch_id,
        "output_dir": str(batch_root),
        "output_dir_relative": output_dir_relative,
        "total_count": total,
        "completed_count": completed_count,
        "failed_count": failed_count,
        "width": int(width),
        "height": int(height),
        "samples": int(samples),
        "denoise": bool(denoise),
        "output_depth": output_depth,
        "engine": "Cycles (Corona-style material mapping)",
        "scene_preset": scene_preset,
        "items": results,
    }
