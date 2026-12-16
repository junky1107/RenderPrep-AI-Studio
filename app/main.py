import ipaddress
import os
import io
import time
import json
import hashlib
import re
import uuid
import asyncio
import zipfile
import shutil
import logging
import subprocess
import threading
from pathlib import Path, PurePosixPath
from typing import List, Optional, Dict, Any
from urllib.parse import quote as url_quote

from fastapi import FastAPI, File, UploadFile, Form, HTTPException, BackgroundTasks, Body, Request
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image, ImageOps
import numpy as np

from app.config import (
    APP_NAME,
    APP_VERSION,
    IS_PACKAGED,
    BASE_DIR,
    DATA_DIR,
    MODELS_DIR,
    INPUTS_DIR,
    OUTPUTS_DIR,
    get_output_dir,
    set_output_dir,
    MODEL_REGISTRY,
    DEFAULT_MODEL_KEY,
    DEFAULT_INPAINT_MODEL_KEY,
    get_inpaint_model_status,
    download_inpaint_model,
    get_device_info
)
from app.upscaler import release_upscaler_model, upscaler_engine
from app.inpainter import (
    build_corner_mask,
    build_rect_mask,
    inpainter_engine,
    normalize_mask_array,
    release_inpainter_model,
)
from app.gpu_scheduler import GPUScheduler, GPUWaitCancelled
from app.processor import (
    process_single_image,
    PHOTOSHOP_QUANT_TABLES,
    scan_local_folder,
    process_local_folder
)
from app.material_renderer import (
    render_material_cycles,
    render_material_batch_cycles,
    find_blender_executable,
    material_preview_output_path,
    MATERIAL_PREVIEW_DIR,
    MaterialRenderCancelled,
    MaterialRenderError,
    RENDER_OUTPUT_DIR,
    MAX_BATCH_RENDER_ITEMS,
)
from app.material_render_backend import probe_corona_runtime
from app.corona_render_worker import (
    CoronaRenderCancelled,
    render_corona,
    render_corona_batch,
)
from app.material_render_jobs import (
    IdempotencyConflict,
    MaterialRenderJobManager,
    RenderJobCancelled,
    RenderJobError,
)
from app.material_render_settings import RenderSettingsError, normalize_render_settings
from app.material_repository import (
    MaterialDocumentError,
    MaterialRevisionConflict,
    MaterialRepository,
)

logger = logging.getLogger("Upgrade4K.API")
MAX_MATERIAL_MAP_UPLOAD_BYTES = 512 * 1024 * 1024
MATERIAL_MAP_UPLOAD_CHUNK_BYTES = 1024 * 1024
MAX_MATERIAL_FOLDER_UPLOAD_FILES = 256
MAX_MATERIAL_FOLDER_UPLOAD_TOTAL_BYTES = 1024 * 1024 * 1024

app = FastAPI(
    title=f"{APP_NAME} v{APP_VERSION}",
    description="Offline 4K/8K AI Upscaler, Smart Object Eraser & 3D Material Studio",
    version=APP_VERSION
)

# Strictly local loopback CORS supporting dynamic ports
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount các thư mục tĩnh và thư mục chứa ảnh
STATIC_DIR = Path(__file__).resolve().parent / "static"


def resolve_app_path(raw_path: str) -> Path:
    """Resolve relative UI paths from the application root, independent of CWD."""
    path = Path(raw_path.strip('"\' \t\r\n')).expanduser()
    if not path.is_absolute():
        path = BASE_DIR / path
    return path.resolve()


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/files/inputs", StaticFiles(directory=str(INPUTS_DIR)), name="inputs")
RENDER_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/files/outputs/material_renders", StaticFiles(directory=str(RENDER_OUTPUT_DIR)), name="material-renders")
if (BASE_DIR / "sample").exists():
    app.mount("/sample", StaticFiles(directory=str(BASE_DIR / "sample")), name="sample")

# Trạng thái khởi tạo động cơ AI
ai_system_ready = False
ai_system_status_msg = "Đang nạp nhân AI PyTorch & kiểm tra card đồ họa NVIDIA RTX..."

@app.on_event("startup")
async def startup_event():
    """Khởi chạy nền nạp AI engine để server uvicorn mở cổng 7860 ngay tức thì không bị nghẽn kết nối"""
    async def _init_ai_background():
        global ai_system_ready, ai_system_status_msg
        try:
            ai_system_status_msg = "Đang nạp nhân AI PyTorch & nạp mô hình vào VRAM..."
            from app.upscaler import get_upscaler
            upscaler = await asyncio.to_thread(get_upscaler)
            ai_system_ready = True
            ai_system_status_msg = f"Hệ thống sẵn sàng ({upscaler.device_info.get('status', 'OK')})"
            logger.info("AI Upscaler engine đã nạp hoàn tất và sẵn sàng phục vụ!")
        except Exception as e:
            ai_system_status_msg = f"Lỗi khởi động AI: {e}"
            logger.error(f"Lỗi khởi động AI nền: {e}", exc_info=True)

    asyncio.create_task(_init_ai_background())

@app.get("/api/ping")
def api_ping():
    """Endpoint phản hồi tức thì cho launcher kiểm tra và bật trình duyệt"""
    return {
        "status": "ok",
        "ready": ai_system_ready,
        "status_msg": ai_system_status_msg
    }

@app.get("/files/outputs/{filename:path}")
def serve_output_file(filename: str):
    """Phục vụ file ảnh từ thư mục output hiện tại hoặc mặc định"""
    curr_dir = get_output_dir()
    p = curr_dir / filename
    if p.exists() and p.is_file():
        return FileResponse(str(p))
    def_p = OUTPUTS_DIR / filename
    if def_p.exists() and def_p.is_file():
        return FileResponse(str(def_p))
    raise HTTPException(status_code=404, detail="File không tồn tại")

@app.get("/api/info")
def get_system_info():
    """Trả về thông tin hệ thống phần cứng và cấu hình các model hỗ trợ"""
    dev_info = get_device_info()
    models_list = [
        {
            "key": k,
            "name": v["name"],
            "description": v["description"],
            "scale": v["scale"],
            "size_mb": v["size_mb"],
            "is_default": (k == DEFAULT_MODEL_KEY)
        }
        for k, v in MODEL_REGISTRY.items()
    ]
    return {
        "app_name": APP_NAME,
        "app_version": APP_VERSION,
        "is_packaged": IS_PACKAGED,
        "ready": ai_system_ready,
        "status_msg": ai_system_status_msg,
        "hardware": dev_info,
        "models": models_list,
        "inpaint_model": get_inpaint_model_status(DEFAULT_INPAINT_MODEL_KEY),
        "paths": {
            "base_dir": str(BASE_DIR.resolve()),
            "outputs_dir": str(get_output_dir().resolve()),
            "inputs_dir": str(INPUTS_DIR.resolve()),
            "sample_dir": str((BASE_DIR / "sample" / "MELAMINE S6").resolve()) if (BASE_DIR / "sample").exists() else ""
        },
        "color_modes": [
            {
                "key": "ycbcr",
                "name": "Khóa màu YCbCr (Zero Color Drift - Khuyên Dùng)",
                "description": "Bảo toàn 100% sắc thái màu gốc, chỉ tăng nét & chi tiết 4K trên kênh độ sáng (Luminance)."
            },
            {
                "key": "lab",
                "name": "Cân bằng sắc thái LAB (Reinhard Transfer)",
                "description": "Đồng bộ giá trị trung bình và độ tương phản màu sắc theo ảnh gốc."
            },
            {
                "key": "native",
                "name": "Màu AI Tự Nhiên (Native AI)",
                "description": "Để mạng nơ-ron tự điều chỉnh cân bằng trắng và độ bão hòa."
            }
        ],
        "target_resolutions": [
            {"key": "4k", "name": "Chuẩn 4K UHD (3840px)", "description": "Cạnh dài nhất đạt 3840px, giữ nguyên tỉ lệ khung hình."},
            {"key": "2k", "name": "Chuẩn 2K QHD (2560px)", "description": "Cạnh dài nhất đạt 2560px."},
            {"key": "4x", "name": "Phóng to x4 lần", "description": "Gấp 4 lần chiều dài và chiều rộng gốc."},
            {"key": "2x", "name": "Phóng to x2 lần", "description": "Gấp 2 lần kích thước gốc."},
            {"key": "custom", "name": "Tùy chỉnh hệ số", "description": "Tự do chọn hệ số phóng to từ 1.0x đến 8.0x."}
        ]
    }

import asyncio

progress_store = {}
gpu_scheduler = GPUScheduler()


def _run_upscaler_with_gpu(**kwargs):
    with gpu_scheduler.acquire("upscale"):
        return upscaler_engine.upscale(**kwargs)


def _run_inpainter_with_gpu(**kwargs):
    with gpu_scheduler.acquire("inpaint"):
        return inpainter_engine.inpaint(**kwargs)


inpaint_download_state: Dict[str, Any] = {
    "downloading": False,
    "pct": 0.0,
    "downloaded_mb": 0.0,
    "total_mb": 196.1,
    "error": None,
}
_inpaint_download_lock = threading.Lock()


_ILLEGAL_WIN_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _sanitize_rel_dir(rel_dir: Optional[str]) -> Path:
    """Chuyển đường dẫn thư mục con tương đối thành Path an toàn, chống path traversal."""
    if not rel_dir:
        return Path()
    raw = str(rel_dir).replace("\\", "/").strip()
    parts: List[str] = []
    for seg in raw.split("/"):
        cleaned = _ILLEGAL_WIN_CHARS_RE.sub("_", seg).strip(" .")
        if not cleaned or cleaned in (".", ".."):
            continue
        parts.append(cleaned)
    return Path(*parts) if parts else Path()


def _sanitize_filename_stem(stem: Optional[str], fallback: str = "image") -> str:
    """Làm sạch tên file (không gồm phần mở rộng) để an toàn trên Windows."""
    raw = str(stem or "").strip()
    cleaned = _ILLEGAL_WIN_CHARS_RE.sub("_", raw).strip(" .")
    return cleaned or fallback


def _sanitize_suffix(suffix: Optional[str]) -> str:
    """Làm sạch hậu tố tùy chọn (ví dụ _clean, _4k)."""
    raw = str(suffix or "").strip()
    if not raw:
        return ""
    return _ILLEGAL_WIN_CHARS_RE.sub("_", raw).rstrip(" .")


def _encode_rel_url_path(rel_posix: str) -> str:
    return url_quote(rel_posix.lstrip("/"), safe="/")


def _build_unique_output_path(
    base_dir: Path,
    rel_dir: Optional[str],
    stem: str,
    ext: str,
    naming_mode: str = "keep",
    suffix: str = "",
) -> tuple[Path, str]:
    """Tạo đường dẫn lưu trong outputs/(rel_dir)/ với tên gốc hoặc tên+hậu tố; nếu trùng tự thêm _1, _2..."""
    safe_rel = _sanitize_rel_dir(rel_dir)
    dest_dir = base_dir / safe_rel if safe_rel != Path() else base_dir
    dest_dir.mkdir(parents=True, exist_ok=True)

    clean_stem = _sanitize_filename_stem(stem, fallback="image")
    mode = (naming_mode or "keep").strip().lower()
    if mode == "suffix":
        clean_sfx = _sanitize_suffix(suffix)
        desired_stem = f"{clean_stem}{clean_sfx}" if clean_sfx else clean_stem
    else:
        desired_stem = clean_stem

    clean_ext = str(ext or "png").lstrip(".")
    candidate = dest_dir / f"{desired_stem}.{clean_ext}"
    counter = 1
    while candidate.exists():
        candidate = dest_dir / f"{desired_stem}_{counter}.{clean_ext}"
        counter += 1

    rel_posix = candidate.relative_to(base_dir).as_posix()
    return candidate, rel_posix


def _parse_hex_rgb(hex_color: Optional[str], default: tuple[int, int, int] = (255, 255, 255)) -> tuple[int, int, int]:
    raw = str(hex_color or "").strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) != 6:
        return default
    try:
        return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16))
    except ValueError:
        return default


def _flatten_alpha_to_rgb(image: Image.Image, bg_rgb: tuple[int, int, int] = (255, 255, 255)) -> Image.Image:
    if image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, bg_rgb)
        background.paste(rgba, mask=rgba.split()[3])
        return background
    if image.mode != "RGB":
        return image.convert("RGB")
    return image


def _save_pil_image(
    image: Image.Image,
    output_path: Path,
    output_format: str,
    *,
    quality: int = 98,
    webp_lossless: bool = False,
    bg_color: str = "#ffffff",
    keep_icc: bool = True,
    strip_exif: bool = False,
    exif_bytes: Optional[bytes] = None,
    icc_profile: Optional[bytes] = None,
) -> str:
    ext = (output_format or "png").lower().lstrip(".")
    if ext not in ("png", "jpg", "jpeg", "webp", "bmp", "tiff", "tif"):
        ext = "png"
    fmt_map = {
        "png": "PNG",
        "jpg": "JPEG",
        "jpeg": "JPEG",
        "webp": "WEBP",
        "bmp": "BMP",
        "tiff": "TIFF",
        "tif": "TIFF",
    }
    save_format = fmt_map[ext]
    q = max(1, min(100, int(quality)))
    save_kwargs: Dict[str, Any] = {}
    img_to_save = image
    icc = icc_profile if icc_profile is not None else image.info.get("icc_profile")
    exif = exif_bytes if exif_bytes is not None else image.info.get("exif")

    if save_format == "JPEG":
        img_to_save = _flatten_alpha_to_rgb(img_to_save, _parse_hex_rgb(bg_color))
        save_kwargs = {"quality": q, "subsampling": 0 if q >= 90 else 2, "optimize": True}
    elif save_format == "WEBP":
        if webp_lossless:
            save_kwargs = {"lossless": True, "quality": 100}
        else:
            save_kwargs = {"quality": q, "lossless": False, "method": 4}
    elif save_format == "PNG":
        save_kwargs = {"compress_level": 3}
    elif save_format == "BMP":
        img_to_save = _flatten_alpha_to_rgb(img_to_save, _parse_hex_rgb(bg_color))
    elif save_format == "TIFF":
        save_kwargs = {"compression": "tiff_adobe_deflate"}

    if keep_icc and icc and save_format in ("JPEG", "PNG", "WEBP", "TIFF"):
        save_kwargs["icc_profile"] = icc
    if not strip_exif and exif and save_format in ("JPEG", "PNG", "WEBP", "TIFF"):
        save_kwargs["exif"] = exif

    img_to_save.save(output_path, format=save_format, **save_kwargs)
    return ext


def _is_supported_image_upload(file: UploadFile) -> bool:
    content_type = getattr(file, "content_type", "") or ""
    if content_type.startswith("image/"):
        return True
    if file.filename:
        return Path(file.filename).suffix.lower() in {
            ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"
        }
    return False

@app.get("/api/progress/{session_id}")
def get_progress(session_id: str):
    """Lấy tiến độ xử lý từng tile thời gian thực"""
    return progress_store.get(session_id, {"current": 0, "total": 1, "pct": 0, "status": "waiting"})

@app.post("/api/upscale")
async def upscale_image(
    file: UploadFile = File(...),
    model_key: str = Form(DEFAULT_MODEL_KEY),
    target_mode: str = Form("4k"),
    color_mode: str = Form("ycbcr"),
    custom_scale: float = Form(4.0),
    tile_size: int = Form(256),
    output_format: str = Form("png"),
    glass_mode: bool = Form(True),
    client_session_id: Optional[str] = Form(None),
    rel_dir: str = Form(""),
    naming_mode: str = Form("keep"),
    output_suffix: str = Form("_4k"),
):
    """Xử lý nâng cấp 1 ảnh đơn lẻ lên 4K"""
    if not _is_supported_image_upload(file):
        raise HTTPException(status_code=400, detail="Vui lòng tải lên tệp định dạng hình ảnh hợp lệ (PNG, JPG, WEBP,...)")

    contents = await file.read()
    try:
        pil_image = ImageOps.exif_transpose(Image.open(io.BytesIO(contents)))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Không thể đọc file ảnh: {e}")

    # Tạo mã định danh duy nhất cho phiên xử lý
    session_id = client_session_id or uuid.uuid4().hex[:10]
    original_stem = _sanitize_filename_stem(Path(file.filename or "image").stem, fallback="image")
    
    # Lưu ảnh gốc vào thư mục inputs
    input_filename = f"{session_id}_orig_{original_stem}.png"
    input_path = INPUTS_DIR / input_filename
    pil_image.save(input_path, format="PNG")

    progress_store[session_id] = {"current": 0, "total": 1, "pct": 0, "status": "initializing", "step": "initializing"}

    def on_progress(cur, tot):
        pct = round((cur / tot) * 100) if tot > 0 else 0
        progress_store[session_id] = {
            "current": cur,
            "total": tot,
            "pct": min(96, pct),
            "status": "processing",
            "step": "upscaling",
        }

    try:
        # Chạy quy trình AI Upscale trên thread riêng để không block API
        result = await asyncio.to_thread(
            _run_upscaler_with_gpu,
            input_image=pil_image,
            model_key=model_key,
            target_mode=target_mode,
            color_mode=color_mode,
            custom_scale=custom_scale,
            tile_size=tile_size,
            progress_callback=on_progress,
            glass_enhancement=glass_mode
        )

        progress_store[session_id] = {"current": 1, "total": 1, "pct": 98, "status": "saving", "step": "saving"}

        # Lưu ảnh đầu ra 4K vào thư mục outputs/(rel_dir) với quy tắc đặt tên chuẩn
        ext = (output_format or "png").lower().lstrip(".")
        if ext not in ("png", "jpg", "jpeg", "webp"):
            ext = "png"

        output_path, output_rel_posix = _build_unique_output_path(
            get_output_dir(),
            rel_dir=rel_dir,
            stem=original_stem,
            ext=ext,
            naming_mode=naming_mode,
            suffix=output_suffix,
        )
        _save_pil_image(result["image"], output_path, ext, quality=98, keep_icc=True, icc_profile=pil_image.info.get("icc_profile"))

        progress_store[session_id] = {"current": 1, "total": 1, "pct": 100, "status": "completed", "step": "completed"}

        out_w, out_h = result["output_size"]
        file_size_mb = round(output_path.stat().st_size / (1024 * 1024), 2)
        encoded_rel = _encode_rel_url_path(output_rel_posix)

        return {
            "success": True,
            "session_id": session_id,
            "original_filename": file.filename,
            "output_filename": output_path.name,
            "output_rel_path": output_rel_posix,
            "original_url": f"/files/inputs/{url_quote(input_filename)}",
            "output_url": f"/files/outputs/{encoded_rel}",
            "download_url": f"/api/download/{encoded_rel}",
            "original_size": result["orig_size"],
            "output_size": [out_w, out_h],
            "resolution_label": f"{out_w} × {out_h}",
            "output_filesize_mb": file_size_mb,
            "elapsed_seconds": result["elapsed_seconds"],
            "color_stats": result["color_stats"],
            "model_used": result["model_used"],
            "color_mode": result["color_mode"],
            "hardware": upscaler_engine.device_info["status"]
        }

    except Exception as e:
        progress_store[session_id] = {"current": 0, "total": 1, "pct": 0, "status": "error", "step": "error"}
        logger.error(f"Lỗi khi xử lý ảnh: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Lỗi xử lý AI: {str(e)}")

@app.post("/api/batch-upscale")
async def batch_upscale(
    files: List[UploadFile] = File(...),
    model_key: str = Form(DEFAULT_MODEL_KEY),
    target_mode: str = Form("4k"),
    color_mode: str = Form("ycbcr"),
    custom_scale: float = Form(4.0)
):
    """Xử lý nâng cấp nhiều ảnh liên tiếp theo hàng đợi"""
    results = []
    errors = []

    for file in files:
        try:
            contents = await file.read()
            pil_image = Image.open(io.BytesIO(contents))
            session_id = uuid.uuid4().hex[:8]
            original_stem = Path(file.filename).stem or "batch_image"

            input_filename = f"{session_id}_orig_{original_stem}.png"
            pil_image.save(INPUTS_DIR / input_filename, format="PNG")

            res = await asyncio.to_thread(
                _run_upscaler_with_gpu,
                input_image=pil_image,
                model_key=model_key,
                target_mode=target_mode,
                color_mode=color_mode,
                custom_scale=custom_scale
            )

            output_filename = f"{session_id}_4k_{original_stem}.png"
            output_path = get_output_dir() / output_filename
            res["image"].save(output_path, format="PNG")

            results.append({
                "filename": file.filename,
                "output_filename": output_filename,
                "output_url": f"/files/outputs/{output_filename}",
                "download_url": f"/api/download/{output_filename}",
                "original_size": res["orig_size"],
                "output_size": res["output_size"],
                "elapsed_seconds": res["elapsed_seconds"],
                "color_stats": res["color_stats"]
            })
        except Exception as e:
            errors.append({"filename": file.filename, "error": str(e)})

    return {
        "success": True,
        "processed_count": len(results),
        "error_count": len(errors),
        "results": results,
        "errors": errors
    }


@app.get("/api/inpaint/status")
def get_inpaint_status():
    """Trả về trạng thái mô hình Big-LaMa offline và tiến độ tải (nếu có)."""
    model_status = get_inpaint_model_status(DEFAULT_INPAINT_MODEL_KEY)
    return {
        "model": model_status,
        "download": dict(inpaint_download_state),
        "hardware": get_device_info(),
    }


@app.post("/api/inpaint/download-model")
async def api_download_inpaint_model():
    """Tải mô hình Big-LaMa (~196MB) về thư mục models/ để dùng offline vĩnh viễn."""
    status = get_inpaint_model_status(DEFAULT_INPAINT_MODEL_KEY)
    if status["installed"]:
        return {"success": True, "already_installed": True, "model": status}

    with _inpaint_download_lock:
        if inpaint_download_state["downloading"]:
            return {
                "success": True,
                "downloading": True,
                "download": dict(inpaint_download_state),
                "model": status,
            }
        inpaint_download_state.update({
            "downloading": True,
            "pct": 0.0,
            "downloaded_mb": 0.0,
            "total_mb": status["expected_size_mb"],
            "error": None,
        })

    def _on_dl_progress(pct: float, dl_mb: float, tot_mb: float):
        inpaint_download_state["pct"] = pct
        inpaint_download_state["downloaded_mb"] = dl_mb
        inpaint_download_state["total_mb"] = tot_mb

    try:
        await asyncio.to_thread(download_inpaint_model, DEFAULT_INPAINT_MODEL_KEY, _on_dl_progress)
        updated = get_inpaint_model_status(DEFAULT_INPAINT_MODEL_KEY)
        inpaint_download_state.update({
            "downloading": False,
            "pct": 100.0,
            "downloaded_mb": updated["actual_size_mb"],
            "total_mb": updated["actual_size_mb"],
            "error": None,
        })
        return {"success": True, "already_installed": False, "model": updated}
    except Exception as exc:
        inpaint_download_state["downloading"] = False
        inpaint_download_state["error"] = str(exc)
        logger.error("Lỗi khi tải Big-LaMa: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Không thể tải mô hình Big-LaMa: {exc}")


@app.post("/api/inpaint")
async def api_inpaint_single(
    file: UploadFile = File(...),
    mask_file: Optional[UploadFile] = File(None),
    engine: str = Form("lama"),
    mask_mode: str = Form("brush"),
    use_box: Optional[bool] = Form(None),
    box_x_pct: Optional[float] = Form(None),
    box_y_pct: Optional[float] = Form(None),
    box_w_pct: Optional[float] = Form(None),
    box_h_pct: Optional[float] = Form(None),
    corner: str = Form("bottom-right"),
    corner_width_pct: float = Form(12.0),
    corner_height_pct: float = Form(10.0),
    corner_margin_x_pct: float = Form(0.0),
    corner_margin_y_pct: float = Form(0.0),
    corner_shape: str = Form("rect"),
    mask_dilate: int = Form(8),
    feather_px: int = Form(6),
    output_format: str = Form("png"),
    auto_upscale: bool = Form(False),
    upscale_model_key: str = Form(DEFAULT_MODEL_KEY),
    upscale_target_mode: str = Form("4k"),
    upscale_color_mode: str = Form("ycbcr"),
    rel_dir: str = Form(""),
    naming_mode: str = Form("keep"),
    output_suffix: str = Form("_clean"),
    client_session_id: Optional[str] = Form(None),
    save_input_preview: bool = Form(True),
):
    """Xóa dấu góc / vật thể và dựng lại chi tiết bằng Big-LaMa AI hoặc OpenCV."""
    if not _is_supported_image_upload(file):
        raise HTTPException(status_code=400, detail="Vui lòng tải lên tệp hình ảnh hợp lệ (PNG, JPG, WEBP,...)")

    contents = await file.read()
    try:
        pil_image = ImageOps.exif_transpose(Image.open(io.BytesIO(contents)))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Không thể đọc file ảnh: {exc}")

    w, h = pil_image.size
    combined_mask = np.zeros((h, w), dtype=np.uint8)
    mode_norm = (mask_mode or "brush").strip().lower()
    use_free_rect = (
        box_x_pct is not None
        and box_y_pct is not None
        and box_w_pct is not None
        and box_h_pct is not None
    )

    if (mode_norm in ("brush", "combined") or use_box is not None) and mask_file is not None:
        mask_bytes = await mask_file.read()
        if mask_bytes:
            try:
                mask_pil = Image.open(io.BytesIO(mask_bytes))
                brush_mask = normalize_mask_array(mask_pil, (w, h))
                combined_mask = np.maximum(combined_mask, brush_mask)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Không thể đọc mặt nạ xóa: {exc}")

    should_build_box = (use_box is True) or (use_box is None and mode_norm in ("corner", "combined"))
    if should_build_box:
        try:
            if use_free_rect:
                box_mask = build_rect_mask(
                    w,
                    h,
                    x_pct=box_x_pct,
                    y_pct=box_y_pct,
                    w_pct=box_w_pct,
                    h_pct=box_h_pct,
                    shape=corner_shape,
                )
            else:
                box_mask = build_corner_mask(
                    w,
                    h,
                    corner=corner,
                    width_pct=corner_width_pct,
                    height_pct=corner_height_pct,
                    margin_x_pct=corner_margin_x_pct,
                    margin_y_pct=corner_margin_y_pct,
                    shape=corner_shape,
                )
            combined_mask = np.maximum(combined_mask, box_mask)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    if not np.any(combined_mask):
        raise HTTPException(
            status_code=400,
            detail="Chưa có vùng xóa nào được chọn. Hãy tô cọ lên vùng cần xóa hoặc bật chọn nhanh góc ảnh.",
        )

    session_id = client_session_id or uuid.uuid4().hex[:10]
    original_stem = _sanitize_filename_stem(Path(file.filename or "image").stem, fallback="image")
    input_filename = f"{session_id}_inpaint_orig_{original_stem}.png"
    if save_input_preview:
        pil_image.save(INPUTS_DIR / input_filename, format="PNG")

    progress_store[session_id] = {
        "current": 0,
        "total": 2 if auto_upscale else 1,
        "pct": 10,
        "status": "processing",
        "step": "inpainting",
    }

    try:
        res = await asyncio.to_thread(
            _run_inpainter_with_gpu,
            input_image=pil_image,
            mask=combined_mask,
            engine=engine,
            mask_dilate=mask_dilate,
            feather_px=feather_px,
            allow_fallback=True,
        )

        final_image = res["image"]
        total_elapsed = float(res["elapsed_seconds"])
        upscaled = False
        if auto_upscale:
            progress_store[session_id] = {
                "current": 0,
                "total": 1,
                "pct": 45,
                "status": "processing",
                "step": "upscaling",
            }

            def _on_up_progress(cur, tot):
                tile_pct = round((cur / tot) * 100) if tot > 0 else 0
                overall = min(96, 45 + round(tile_pct * 0.5))
                progress_store[session_id] = {
                    "current": cur,
                    "total": tot,
                    "pct": overall,
                    "status": "processing",
                    "step": "upscaling",
                }

            up_res = await asyncio.to_thread(
                _run_upscaler_with_gpu,
                input_image=final_image,
                model_key=upscale_model_key,
                target_mode=upscale_target_mode,
                color_mode=upscale_color_mode,
                progress_callback=_on_up_progress,
            )
            final_image = up_res["image"]
            total_elapsed = round(total_elapsed + float(up_res["elapsed_seconds"]), 2)
            upscaled = True

        progress_store[session_id] = {
            "current": 1,
            "total": 1,
            "pct": 97,
            "status": "saving",
            "step": "saving",
        }

        ext = (output_format or "png").lower().lstrip(".")
        if ext not in ("png", "jpg", "jpeg", "webp"):
            ext = "png"

        output_path, output_rel_posix = _build_unique_output_path(
            get_output_dir(),
            rel_dir=rel_dir,
            stem=original_stem,
            ext=ext,
            naming_mode=naming_mode,
            suffix=output_suffix,
        )
        _save_pil_image(final_image, output_path, ext, quality=98, keep_icc=True, icc_profile=pil_image.info.get("icc_profile"))

        progress_store[session_id] = {
            "current": 1,
            "total": 1,
            "pct": 100,
            "status": "completed",
            "step": "completed",
        }

        out_w, out_h = final_image.size
        file_size_mb = round(output_path.stat().st_size / (1024 * 1024), 2)
        encoded_rel = _encode_rel_url_path(output_rel_posix)

        return {
            "success": True,
            "session_id": session_id,
            "original_filename": file.filename,
            "output_filename": output_path.name,
            "output_rel_path": output_rel_posix,
            "original_url": f"/files/inputs/{url_quote(input_filename)}" if save_input_preview else "",
            "output_url": f"/files/outputs/{encoded_rel}",
            "download_url": f"/api/download/{encoded_rel}",
            "original_size": res["orig_size"],
            "output_size": [out_w, out_h],
            "resolution_label": f"{out_w} × {out_h}",
            "output_filesize_mb": file_size_mb,
            "elapsed_seconds": total_elapsed,
            "engine_requested": res["engine_requested"],
            "engine_used": res["engine_used"],
            "fallback_reason": res["fallback_reason"],
            "roi_count": res["roi_count"],
            "mask_coverage_pct": res["mask_coverage_pct"],
            "upscaled": upscaled,
            "hardware": res["hardware"],
        }
    except HTTPException:
        progress_store[session_id] = {"current": 0, "total": 1, "pct": 0, "status": "error", "step": "error"}
        raise
    except Exception as exc:
        progress_store[session_id] = {"current": 0, "total": 1, "pct": 0, "status": "error", "step": "error"}
        logger.error("Lỗi khi xóa vùng / inpaint ảnh: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Lỗi xử lý xóa vùng ảnh: {exc}")


@app.post("/api/inpaint/batch")
async def api_inpaint_batch(
    files: List[UploadFile] = File(...),
    mask_file: Optional[UploadFile] = File(None),
    engine: str = Form("lama"),
    use_box: bool = Form(True),
    box_x_pct: Optional[float] = Form(None),
    box_y_pct: Optional[float] = Form(None),
    box_w_pct: Optional[float] = Form(None),
    box_h_pct: Optional[float] = Form(None),
    corner: str = Form("bottom-right"),
    corner_width_pct: float = Form(12.0),
    corner_height_pct: float = Form(10.0),
    corner_margin_x_pct: float = Form(0.0),
    corner_margin_y_pct: float = Form(0.0),
    corner_shape: str = Form("rect"),
    mask_dilate: int = Form(8),
    feather_px: int = Form(6),
    output_format: str = Form("png"),
    auto_upscale: bool = Form(False),
    upscale_model_key: str = Form(DEFAULT_MODEL_KEY),
    upscale_target_mode: str = Form("4k"),
    upscale_color_mode: str = Form("ycbcr"),
    rel_dirs_json: Optional[str] = Form(None),
    naming_mode: str = Form("keep"),
    output_suffix: str = Form("_clean"),
):
    """Xóa dấu góc / vùng chọn hàng loạt cho nhiều ảnh bằng khung kéo trực tiếp và/hoặc cọ bôi."""
    if not files:
        raise HTTPException(status_code=400, detail="Vui lòng chọn ít nhất 1 ảnh để xử lý hàng loạt.")

    rel_dirs: List[str] = []
    if rel_dirs_json:
        try:
            parsed_rel = json.loads(rel_dirs_json)
            if isinstance(parsed_rel, list):
                rel_dirs = [str(x or "") for x in parsed_rel]
        except Exception:
            rel_dirs = []

    shared_brush_pil: Optional[Image.Image] = None
    if mask_file is not None:
        mask_bytes = await mask_file.read()
        if mask_bytes:
            try:
                shared_brush_pil = Image.open(io.BytesIO(mask_bytes))
                shared_brush_pil.load()
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Không thể đọc mặt nạ cọ bôi hàng loạt: {exc}")

    if not use_box and shared_brush_pil is None:
        raise HTTPException(
            status_code=400,
            detail="Chưa có vùng xóa nào. Hãy kéo khung trực tiếp hoặc dùng cọ bôi lên ảnh mẫu.",
        )

    use_free_rect = (
        box_x_pct is not None
        and box_y_pct is not None
        and box_w_pct is not None
        and box_h_pct is not None
    )

    batch_start = time.time()
    results = []
    errors = []

    for idx, upload in enumerate(files):
        try:
            if not _is_supported_image_upload(upload):
                errors.append({"filename": upload.filename, "error": "Không phải tệp hình ảnh hợp lệ."})
                continue

            contents = await upload.read()
            pil_image = ImageOps.exif_transpose(Image.open(io.BytesIO(contents)))
            w, h = pil_image.size
            combined_mask = np.zeros((h, w), dtype=np.uint8)

            if use_box:
                if use_free_rect:
                    box_mask = build_rect_mask(
                        w,
                        h,
                        x_pct=box_x_pct,
                        y_pct=box_y_pct,
                        w_pct=box_w_pct,
                        h_pct=box_h_pct,
                        shape=corner_shape,
                    )
                else:
                    box_mask = build_corner_mask(
                        w,
                        h,
                        corner=corner,
                        width_pct=corner_width_pct,
                        height_pct=corner_height_pct,
                        margin_x_pct=corner_margin_x_pct,
                        margin_y_pct=corner_margin_y_pct,
                        shape=corner_shape,
                    )
                combined_mask = np.maximum(combined_mask, box_mask)

            if shared_brush_pil is not None:
                brush_mask = normalize_mask_array(shared_brush_pil, (w, h))
                combined_mask = np.maximum(combined_mask, brush_mask)

            if not np.any(combined_mask):
                errors.append({"filename": upload.filename, "error": "Mặt nạ xóa đang trống."})
                continue

            res = await asyncio.to_thread(
                _run_inpainter_with_gpu,
                input_image=pil_image,
                mask=combined_mask,
                engine=engine,
                mask_dilate=mask_dilate,
                feather_px=feather_px,
                allow_fallback=True,
            )

            final_image = res["image"]
            item_elapsed = float(res["elapsed_seconds"])
            upscaled = False
            if auto_upscale:
                up_res = await asyncio.to_thread(
                    _run_upscaler_with_gpu,
                    input_image=final_image,
                    model_key=upscale_model_key,
                    target_mode=upscale_target_mode,
                    color_mode=upscale_color_mode,
                )
                final_image = up_res["image"]
                item_elapsed = round(item_elapsed + float(up_res["elapsed_seconds"]), 2)
                upscaled = True

            original_stem = _sanitize_filename_stem(Path(upload.filename or "batch_image").stem, fallback="batch_image")
            ext = (output_format or "png").lower().lstrip(".")
            if ext not in ("png", "jpg", "jpeg", "webp"):
                ext = "png"
            file_rel_dir = rel_dirs[idx] if idx < len(rel_dirs) else ""
            output_path, output_rel_posix = _build_unique_output_path(
                get_output_dir(),
                rel_dir=file_rel_dir,
                stem=original_stem,
                ext=ext,
                naming_mode=naming_mode,
                suffix=output_suffix,
            )
            _save_pil_image(final_image, output_path, ext, quality=98, keep_icc=True, icc_profile=pil_image.info.get("icc_profile"))

            out_w, out_h = final_image.size
            encoded_rel = _encode_rel_url_path(output_rel_posix)
            results.append({
                "filename": upload.filename,
                "output_filename": output_path.name,
                "output_rel_path": output_rel_posix,
                "output_url": f"/files/outputs/{encoded_rel}",
                "download_url": f"/api/download/{encoded_rel}",
                "original_size": res["orig_size"],
                "output_size": [out_w, out_h],
                "elapsed_seconds": item_elapsed,
                "engine_used": res["engine_used"],
                "upscaled": upscaled,
            })
        except Exception as exc:
            logger.error("Lỗi batch inpaint với %s: %s", upload.filename, exc, exc_info=True)
            errors.append({"filename": upload.filename, "error": str(exc)})

    return {
        "success": True,
        "processed_count": len(results),
        "error_count": len(errors),
        "total_elapsed_seconds": round(time.time() - batch_start, 2),
        "results": results,
        "errors": errors,
    }


@app.post("/api/convert-rename")
async def api_convert_rename(
    file: UploadFile = File(...),
    rel_dir: str = Form(""),
    target_format: str = Form("keep"),
    quality: int = Form(95),
    webp_lossless: bool = Form(False),
    bg_color: str = Form("#ffffff"),
    keep_icc: bool = Form(True),
    strip_exif: bool = Form(True),
    lowercase_ext: bool = Form(True),
    normalize_jpeg: bool = Form(True),
    new_stem: str = Form(""),
):
    """Đổi đuôi (định dạng) và/hoặc đổi tên ảnh hàng loạt (xử lý từng ảnh cho tiến trình realtime)."""
    if not _is_supported_image_upload(file):
        raise HTTPException(status_code=400, detail="Vui lòng tải lên tệp hình ảnh hợp lệ (PNG, JPG, WEBP, BMP, TIFF).")

    t0 = time.time()
    contents = await file.read()
    input_bytes = len(contents)
    orig_path = Path(file.filename or "image.png")
    orig_ext_raw = orig_path.suffix.lstrip(".") or "png"

    try:
        raw_img = Image.open(io.BytesIO(contents))
        orig_icc = raw_img.info.get("icc_profile")
        orig_exif = raw_img.info.get("exif")
        pil_image = ImageOps.exif_transpose(raw_img)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Không thể đọc tệp ảnh: {exc}")

    fmt_req = (target_format or "keep").strip().lower()
    if fmt_req == "keep":
        out_ext = orig_ext_raw.lower() if lowercase_ext else orig_ext_raw
        if normalize_jpeg and out_ext.lower() == "jpeg":
            out_ext = "jpg" if lowercase_ext else "JPG"
        if out_ext.lower() not in ("png", "jpg", "jpeg", "webp", "bmp", "tiff", "tif"):
            out_ext = "png"
    else:
        out_ext = fmt_req
        if normalize_jpeg and out_ext == "jpeg":
            out_ext = "jpg"
        if not lowercase_ext:
            out_ext = out_ext.upper()

    desired_stem = _sanitize_filename_stem(new_stem or orig_path.stem, fallback="image")
    output_path, output_rel_posix = _build_unique_output_path(
        get_output_dir(),
        rel_dir=rel_dir,
        stem=desired_stem,
        ext=out_ext,
        naming_mode="keep",
        suffix="",
    )

    try:
        await asyncio.to_thread(
            _save_pil_image,
            pil_image,
            output_path,
            out_ext.lower(),
            quality=quality,
            webp_lossless=webp_lossless,
            bg_color=bg_color,
            keep_icc=keep_icc,
            strip_exif=strip_exif,
            exif_bytes=orig_exif,
            icc_profile=orig_icc,
        )
    except Exception as exc:
        logger.error("Lỗi khi convert-rename %s: %s", file.filename, exc, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Lỗi chuyển đổi ảnh: {exc}")

    output_bytes = output_path.stat().st_size
    size_delta_pct = round(((output_bytes - input_bytes) / max(1, input_bytes)) * 100, 1)
    encoded_rel = _encode_rel_url_path(output_rel_posix)
    w, h = pil_image.size

    return {
        "success": True,
        "original_filename": file.filename,
        "output_filename": output_path.name,
        "output_rel_path": output_rel_posix,
        "output_url": f"/files/outputs/{encoded_rel}",
        "download_url": f"/api/download/{encoded_rel}",
        "output_format": out_ext,
        "dimensions": [w, h],
        "input_bytes": input_bytes,
        "output_bytes": output_bytes,
        "size_delta_pct": size_delta_pct,
        "elapsed_seconds": round(time.time() - t0, 2),
    }

@app.post("/api/crop-downsize")
async def crop_and_downsize(
    file: UploadFile = File(...),
    crop_mode: str = Form("center_square"),
    downsize_preset: str = Form("sample_q8"),
    naming_mode: str = Form("five_digits"),
    rel_dir: Optional[str] = Form(""),
    custom_quality: Optional[int] = Form(None),
    custom_output_dir: Optional[str] = Form(None)
):
    """
    Xử lý 1 ảnh gốc để xuất ra đúng 3 file:
    - 1 file fullresolution: ảnh gốc nguyên bản, không chỉnh sửa gì cả, chỉ đổi tên
    - 1 file crop: cắt vuông 1:1 từ tâm (hoặc theo chế độ), giữ nguyên chất lượng tối đa
    - 1 file downsize: giữ nguyên 100% độ phân giải, giảm dung lượng ~40% chuẩn sample
    """
    content_type = getattr(file, "content_type", "") or ""
    is_img = content_type.startswith("image/")
    if not is_img and file.filename:
        ext = Path(file.filename).suffix.lower()
        if ext in [".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"]:
            is_img = True

    if not is_img:
        raise HTTPException(status_code=400, detail="Vui lòng tải lên tệp định dạng hình ảnh hợp lệ (PNG, JPG, WEBP,...)")

    contents = await file.read()
    try:
        pil_image = Image.open(io.BytesIO(contents))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Không thể đọc file ảnh: {e}")

    # Lưu ảnh gốc vào thư mục inputs
    input_path = INPUTS_DIR / file.filename
    try:
        with open(input_path, "wb") as f:
            f.write(contents)
    except Exception:
        pass

    target_out_dir = resolve_app_path(custom_output_dir) if custom_output_dir and custom_output_dir.strip() else get_output_dir()
    target_out_dir.mkdir(parents=True, exist_ok=True)

    try:
        result = await asyncio.to_thread(
            process_single_image,
            input_image=pil_image,
            original_filename=file.filename,
            output_dir=target_out_dir,
            rel_dir=rel_dir or "",
            naming_mode=naming_mode,
            crop_mode=crop_mode,
            downsize_preset=downsize_preset,
            custom_downsize_quality=custom_quality,
            raw_file_bytes=contents
        )
        return result
    except Exception as e:
        logger.error(f"Lỗi khi xử lý Crop & Downsize: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Lỗi xử lý Crop & Downsize: {str(e)}")

@app.post("/api/batch-crop-downsize")
async def batch_crop_and_downsize(
    files: List[UploadFile] = File(...),
    crop_mode: str = Form("center_square"),
    downsize_preset: str = Form("sample_q8"),
    naming_mode: str = Form("five_digits"),
    rel_dirs_json: Optional[str] = Form(None),
    custom_quality: Optional[int] = Form(None),
    custom_output_dir: Optional[str] = Form(None)
):
    """Xử lý hàng loạt ảnh theo quy trình Crop & Downsize, hỗ trợ bảo toàn cấu trúc thư mục con"""
    results = []
    errors = []
    all_output_files = []
    target_out_dir = resolve_app_path(custom_output_dir) if custom_output_dir and custom_output_dir.strip() else get_output_dir()
    target_out_dir.mkdir(parents=True, exist_ok=True)

    rel_dirs = []
    if rel_dirs_json:
        try:
            rel_dirs = json.loads(rel_dirs_json)
        except Exception:
            rel_dirs = []

    for idx, file in enumerate(files):
        try:
            contents = await file.read()
            pil_image = Image.open(io.BytesIO(contents))

            input_path = INPUTS_DIR / file.filename
            try:
                with open(input_path, "wb") as f:
                    f.write(contents)
            except Exception:
                pass

            file_rel_dir = rel_dirs[idx] if idx < len(rel_dirs) else ""

            res = await asyncio.to_thread(
                process_single_image,
                input_image=pil_image,
                original_filename=file.filename,
                output_dir=target_out_dir,
                rel_dir=file_rel_dir,
                naming_mode=naming_mode,
                crop_mode=crop_mode,
                downsize_preset=downsize_preset,
                custom_downsize_quality=custom_quality,
                raw_file_bytes=contents
            )
            results.append(res)

            # Thêm cả 3 file đầu ra vào danh sách tệp xuất
            dest_dir = target_out_dir / file_rel_dir if file_rel_dir else target_out_dir
            all_output_files.append(dest_dir / res["fullresolution"]["filename"])
            all_output_files.append(dest_dir / res["crop"]["filename"])
            all_output_files.append(dest_dir / res["downsize"]["filename"])
        except Exception as e:
            errors.append({"filename": file.filename, "error": str(e)})

    master_zip_url = None
    master_zip_name = None
    if len(all_output_files) > 0:
        batch_id = uuid.uuid4().hex[:6]
        master_zip_name = f"batch_crop_downsize_{batch_id}.zip"
        master_zip_path = target_out_dir / master_zip_name
        with zipfile.ZipFile(master_zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for p in all_output_files:
                if p.exists():
                    try:
                        arcname = str(p.relative_to(target_out_dir))
                    except Exception:
                        arcname = p.name
                    zf.write(p, arcname=arcname)
        master_zip_url = f"/files/outputs/{master_zip_name}"

    return {
        "success": True,
        "processed_count": len(results),
        "error_count": len(errors),
        "results": results,
        "errors": errors,
        "master_zip_name": master_zip_name,
        "master_zip_url": master_zip_url,
        "master_zip_download_url": f"/api/download/{master_zip_name}" if master_zip_name else None
    }

@app.post("/api/crop-downsize/scan-folder")
async def api_scan_folder(
    folder_path: str = Form(...),
    skip_existing: bool = Form(False)
):
    """Quét đệ quy các ảnh hợp lệ trong thư mục cục bộ và tất cả thư mục con"""
    res = await asyncio.to_thread(scan_local_folder, folder_path, skip_existing)
    return res

@app.post("/api/crop-downsize/process-folder")
async def api_process_folder(
    folder_path: str = Form(...),
    crop_mode: str = Form("center_square"),
    downsize_preset: str = Form("sample_q8"),
    naming_mode: str = Form("five_digits"),
    custom_quality: Optional[int] = Form(None),
    skip_existing: bool = Form(False),
    custom_output_dir: Optional[str] = Form(None)
):
    """Xử lý toàn bộ ảnh trong thư mục cục bộ và bảo toàn cấu trúc thư mục con sang outputs"""
    target_out_dir = resolve_app_path(custom_output_dir) if custom_output_dir and custom_output_dir.strip() else get_output_dir()
    target_out_dir.mkdir(parents=True, exist_ok=True)

    res = await asyncio.to_thread(
        process_local_folder,
        folder_path_str=folder_path,
        output_dir=target_out_dir,
        crop_mode=crop_mode,
        downsize_preset=downsize_preset,
        custom_quality=custom_quality,
        naming_mode=naming_mode,
        skip_existing_derivatives=skip_existing
    )
    return res

def open_folder_in_explorer(folder_path: Path):
    """Mở thư mục trên Windows File Explorer bằng Win32 API và subprocess để đảm bảo hiển thị cửa sổ"""
    folder_path.mkdir(parents=True, exist_ok=True)
    folder_str = os.path.normpath(str(folder_path.resolve()))
    logger.info(f"Yêu cầu mở thư mục trên File Explorer: {folder_str}")
    if os.name == "nt":
        opened = False
        # 1. Gọi trực tiếp explorer.exe với đường dẫn chuẩn Windows
        try:
            subprocess.Popen(["explorer.exe", folder_str])
            opened = True
        except Exception as e:
            logger.warning(f"Direct explorer Popen failed: {e}")

        # 2. Win32 ShellExecuteW đảm bảo hiển thị cửa sổ tương tác trên desktop người dùng
        try:
            import ctypes
            res = ctypes.windll.shell32.ShellExecuteW(None, "open", "explorer.exe", f'"{folder_str}"', None, 1)
            logger.info(f"ShellExecuteW explorer result: {res}")
        except Exception as e:
            logger.warning(f"ShellExecuteW explorer failed: {e}")

        # 3. Fallback os.startfile nếu cần
        if not opened:
            try:
                os.startfile(folder_str)
            except Exception:
                pass
    else:
        subprocess.Popen(["xdg-open", folder_str])

@app.post("/api/open-outputs")
def open_outputs_folder(folder_path: Optional[str] = Form(None)):
    """Mở thư mục outputs (hoặc thư mục tùy chọn) trên File Explorer của hệ điều hành Windows"""
    try:
        if folder_path and folder_path.strip():
            target_dir = resolve_app_path(folder_path)
        else:
            target_dir = get_output_dir()
        open_folder_in_explorer(target_dir)
        return {"success": True, "path": str(target_dir.resolve())}
    except Exception as e:
        logger.error(f"Lỗi khi mở thư mục outputs: {e}")
        return {"success": False, "error": str(e), "path": str(get_output_dir().resolve())}

@app.post("/api/open-folder")
def open_custom_folder(folder_path: str = Form(...)):
    """Mở trực tiếp một thư mục bất kỳ trên File Explorer của Windows"""
    try:
        p = resolve_app_path(folder_path)
        open_folder_in_explorer(p)
        return {"success": True, "path": str(p)}
    except Exception as e:
        return {"success": False, "error": str(e)}

@app.get("/api/output-folder")
def api_get_output_folder():
    """Lấy thông tin thư mục output hiện tại và thư mục mặc định"""
    return {
        "current": str(get_output_dir().resolve()),
        "default": str(OUTPUTS_DIR.resolve()),
        "base_dir": str(BASE_DIR.resolve())
    }

@app.post("/api/set-output-folder")
def api_set_output_folder(folder_path: Optional[str] = Form(None)):
    """Thiết lập thư mục xuất mới do người dùng chỉ định"""
    try:
        clean = (folder_path or "").strip()
        new_path = set_output_dir(clean)
        return {
            "success": True,
            "output_dir": str(new_path.resolve()),
            "base_dir": str(BASE_DIR.resolve()),
            "message": f"Đã đổi thư mục lưu sang: {new_path.resolve()}"
        }
    except Exception as e:
        return {"success": False, "error": str(e)}

@app.get("/api/local-thumbnail")
def get_local_thumbnail(path: str):
    """Tạo thumbnail thu nhỏ nhanh cho ảnh trên ổ cứng để hiển thị như Windows Explorer"""
    try:
        clean_path = path.strip('"\' \t\r\n')
        p = Path(clean_path).resolve()
        if not p.exists() or not p.is_file():
            raise HTTPException(status_code=404, detail="File không tồn tại")

        with Image.open(p) as img:
            # Dùng draft cho JPEG để giải mã siêu tốc
            if getattr(img, "format", "") == "JPEG":
                try:
                    img.draft("RGB", (200, 200))
                except Exception:
                    pass
            img.thumbnail((200, 200), Image.Resampling.BILINEAR)
            thumb_io = io.BytesIO()
            img.convert("RGB").save(thumb_io, format="JPEG", quality=75)
            thumb_io.seek(0)
            return Response(content=thumb_io.getvalue(), media_type="image/jpeg")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/history")
def get_recent_history():
    """Lấy danh sách các ảnh vừa tạo gần đây (gồm cả thư mục con trong outputs, trừ material_renders)."""
    active_dir = get_output_dir()
    supported_exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
    entries: List[tuple[Path, str]] = []
    seen_rel: set[str] = set()

    def _collect(root: Path):
        if not root.exists():
            return
        for p in root.rglob("*"):
            if not p.is_file() or p.suffix.lower() not in supported_exts:
                continue
            try:
                rel = p.relative_to(root).as_posix()
            except ValueError:
                continue
            if rel.startswith("material_renders/"):
                continue
            if rel not in seen_rel:
                seen_rel.add(rel)
                entries.append((p, rel))

    _collect(active_dir)
    if active_dir.resolve() != OUTPUTS_DIR.resolve():
        _collect(OUTPUTS_DIR)

    entries.sort(key=lambda item: item[0].stat().st_mtime, reverse=True)
    history = []
    for f, rel in entries[:40]:
        encoded_rel = _encode_rel_url_path(rel)
        history.append({
            "filename": rel,
            "url": f"/files/outputs/{encoded_rel}",
            "download_url": f"/api/download/{encoded_rel}",
            "size_mb": round(f.stat().st_size / (1024 * 1024), 2),
            "created_at": time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(f.stat().st_mtime))
        })
    return {"history": history}

@app.api_route("/api/download/{filename:path}", methods=["GET", "HEAD"])
def download_file(filename: str):
    """Tải tệp ảnh hoặc zip về máy, hỗ trợ cả GET và HEAD cho trình duyệt Chrome/Edge"""
    file_path = get_output_dir() / filename
    if not file_path.exists():
        file_path = OUTPUTS_DIR / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp yêu cầu.")
    
    ext = file_path.suffix.lower()
    media_types = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
        ".tif": "image/tiff",
        ".tiff": "image/tiff",
        ".zip": "application/zip"
    }
    media_type = media_types.get(ext, "application/octet-stream")

    return FileResponse(
        path=str(file_path),
        filename=Path(filename).name,
        media_type=media_type,
        content_disposition_type="attachment"
    )

@app.get("/api/download-bundle-zip")
def download_bundle_zip(
    crop: Optional[str] = None,
    downsize: Optional[str] = None,
    fullres: Optional[str] = None,
    filename: Optional[str] = None
):
    """
    Nén động (in-memory) cả 3 ảnh (fullres, crop, downsize) thành tệp ZIP theo yêu cầu của người dùng,
    tuyệt đối KHÔNG ghi tệp ZIP rác nào vào thư mục outputs trên ổ cứng.
    """
    out_dir = get_output_dir()
    targets = [p for p in [fullres, crop, downsize] if p]
    if not targets:
        raise HTTPException(status_code=400, detail="Không có tệp ảnh nào được chỉ định.")

    found_files = []
    for rel_p in targets:
        clean_rel = rel_p.strip('"\' \t\r\n')
        p = out_dir / clean_rel
        if not p.exists():
            p = OUTPUTS_DIR / clean_rel
        if p.exists() and p.is_file():
            found_files.append((p, Path(clean_rel).name))

    if not found_files:
        raise HTTPException(status_code=404, detail="Không tìm thấy các tệp ảnh để nén.")

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for f_path, arc_name in found_files:
            zf.write(f_path, arcname=arc_name)

    zip_buffer.seek(0)
    default_stem = Path(found_files[0][1]).stem
    for s in ["-fullresolution", "-crop", "-downsize"]:
        default_stem = default_stem.replace(s, "")
    out_filename = filename or f"{default_stem}-bundle.zip"
    if not out_filename.endswith(".zip"):
        out_filename += ".zip"

    return Response(
        content=zip_buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{out_filename}"'}
    )

@app.post("/api/crop-downsize/download-multi-zip")
def download_multi_zip(payload: dict = Body(...)):
    """Nén động in-memory gom toàn bộ các tệp kết quả của nhiều ảnh thành 1 tệp ZIP duy nhất"""
    out_dir = get_output_dir()
    custom_dir = payload.get("custom_output_dir")
    if custom_dir and custom_dir.strip():
        try:
            out_dir = resolve_app_path(custom_dir)
        except Exception:
            pass

    file_list = payload.get("files", [])
    if not file_list:
        raise HTTPException(status_code=400, detail="Không có tệp nào để nén.")

    found_files = []
    for rel_p in file_list:
        clean_rel = str(rel_p).replace("/files/outputs/", "").strip('"\' \t\r\n\\/')
        p = out_dir / clean_rel
        if not p.exists():
            p = OUTPUTS_DIR / clean_rel
        if p.exists() and p.is_file():
            found_files.append((p, clean_rel))

    if not found_files:
        raise HTTPException(status_code=404, detail="Không tìm thấy các tệp ảnh trên đĩa để nén.")

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for f_path, arc_name in found_files:
            zf.write(f_path, arcname=arc_name)

    zip_buffer.seek(0)
    zip_name = payload.get("filename", "batch-crop-downsize-bundle.zip")
    if not zip_name.endswith(".zip"):
        zip_name += ".zip"

    return Response(
        content=zip_buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{zip_name}"'}
    )

from app.material_exporter import (
    SUPPORTED_IMAGE_EXTS,
    scan_folder_with_material_grouping,
    get_or_create_thumbnail_bytes,
    get_or_create_preview_texture_bytes,
    build_master_batch_package_on_disk,
    sanitize_material_name
)

@app.get("/api/material/thumbnail")
def api_material_thumbnail(path: str, size: int = 240):
    """Trả về thumbnail thu nhỏ siêu tốc từ cache đĩa, giải phóng RAM trình duyệt"""
    try:
        clean_p = Path(path.strip('"\' \t\r\n')).resolve()
        thumb_bytes = get_or_create_thumbnail_bytes(clean_p, max_size=size)
        return Response(content=thumb_bytes, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})
    except Exception as e:
        logger.error(f"Lỗi thumbnail: {e}")
        raise HTTPException(status_code=404, detail="Không thể tạo thumbnail")

@app.get("/api/material/preview-texture")
def api_material_preview_texture(path: str, data_map: bool = False, max_size: int = 1024, lossless: bool = False):
    """Return a bounded preview texture; GPU shading can request lossless maps."""
    try:
        clean_p = Path(path.strip('"\' \t\r\n')).resolve()
        bounded_size = max(256, min(4096, int(max_size)))
        preview_bytes = get_or_create_preview_texture_bytes(
            clean_p,
            max_size=bounded_size,
            data_map=data_map,
            lossless=lossless,
        )
        media_type = "image/png" if data_map or lossless else "image/jpeg"
        return Response(content=preview_bytes, media_type=media_type, headers={"Cache-Control": "public, max-age=86400"})
    except Exception as e:
        logger.error(f"Lỗi preview texture: {e}")
        raise HTTPException(status_code=404, detail="Không thể tạo preview texture")

@app.get("/api/material/full-image")
def api_material_full_image(path: str):
    """Trả về trực tiếp file ảnh gốc độ phân giải đầy đủ cho Lightbox và soi siêu nét"""
    try:
        clean_p = Path(path.strip('"\' \t\r\n')).resolve()
        if not clean_p.exists() or not clean_p.is_file():
            raise HTTPException(status_code=404, detail="File ảnh không tồn tại")
        ext = clean_p.suffix.lower()
        media_type = "image/jpeg"
        if ext == ".png":
            media_type = "image/png"
        elif ext == ".webp":
            media_type = "image/webp"
        return FileResponse(clean_p, media_type=media_type)
    except Exception as e:
        logger.error(f"Lỗi đọc ảnh gốc: {e}")
        raise HTTPException(status_code=404, detail="Không thể tải ảnh gốc")


_material_document_repository: Optional[MaterialRepository] = None
_material_export_downloads: Dict[str, tuple[float, Path]] = {}
_material_export_download_lock = threading.Lock()
_MATERIAL_EXPORT_DOWNLOAD_TTL_SECONDS = 3600


def _register_material_export_download(zip_path: Path) -> str:
    resolved_path = Path(zip_path).resolve(strict=True)
    if not resolved_path.is_file():
        raise HTTPException(status_code=500, detail="Không tìm thấy file ZIP vừa xuất.")
    now = time.monotonic()
    token = uuid.uuid4().hex
    with _material_export_download_lock:
        expired = [
            key for key, (created_at, _) in _material_export_downloads.items()
            if now - created_at > _MATERIAL_EXPORT_DOWNLOAD_TTL_SECONDS
        ]
        for key in expired:
            _material_export_downloads.pop(key, None)
        while len(_material_export_downloads) >= 256:
            oldest = min(_material_export_downloads, key=lambda key: _material_export_downloads[key][0])
            _material_export_downloads.pop(oldest, None)
        _material_export_downloads[token] = (now, resolved_path)
    return token


def _get_material_export_download(token: str) -> Optional[Path]:
    if len(token) != 32 or any(character not in "0123456789abcdef" for character in token.lower()):
        return None
    now = time.monotonic()
    with _material_export_download_lock:
        entry = _material_export_downloads.get(token)
        if entry is None:
            return None
        created_at, path = entry
        if now - created_at > _MATERIAL_EXPORT_DOWNLOAD_TTL_SECONDS:
            _material_export_downloads.pop(token, None)
            return None
    return path


def get_material_document_repository() -> MaterialRepository:
    global _material_document_repository
    if _material_document_repository is None:
        _material_document_repository = MaterialRepository()
    return _material_document_repository


@app.get("/api/material/documents")
def api_list_material_documents():
    """List persisted v2 material documents for browser reload and recovery."""
    return {"documents": get_material_document_repository().list_documents()}


@app.get("/api/material/documents/{material_id}")
def api_get_material_document(material_id: str):
    document = get_material_document_repository().get(material_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy dữ liệu vật liệu đã lưu.")
    return {"document": document}


@app.put("/api/material/documents/{material_id}")
def api_save_material_document(material_id: str, payload: Dict[str, Any] = Body(...)):
    document = payload.get("document")
    expected_revision = payload.get("expected_revision")
    if not isinstance(document, dict) or document.get("id") != material_id:
        raise HTTPException(status_code=400, detail="Mã vật liệu không khớp dữ liệu gửi lên.")
    try:
        saved = get_material_document_repository().save(document, expected_revision)
    except MaterialRevisionConflict as exc:
        raise HTTPException(
            status_code=409,
            detail={"message": "Vật liệu đã được thay đổi ở một phiên khác.", "current_revision": exc.current_revision},
        ) from exc
    except MaterialDocumentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"document": saved}


_material_render_job_manager: Optional[MaterialRenderJobManager] = None


def _require_local_same_origin(request: Request) -> None:
    client = request.client
    try:
        is_local_client = bool(client and ipaddress.ip_address(client.host).is_loopback)
    except ValueError:
        is_local_client = False
    if not is_local_client:
        raise HTTPException(status_code=403, detail="Render vật liệu chỉ được phép từ thiết bị đang chạy ứng dụng.")
    origin = request.headers.get("origin")
    host = request.headers.get("host")
    if not host:
        raise HTTPException(status_code=403, detail="Yêu cầu render phải đến từ giao diện ứng dụng cùng nguồn.")
    from urllib.parse import urlparse
    host_name = urlparse("//" + host).hostname
    if host_name not in {"localhost", "127.0.0.1", "::1"}:
        raise HTTPException(status_code=403, detail="Studio vật liệu chỉ hoạt động trên địa chỉ localhost; truy cập qua tunnel bị chặn.")
    if origin:
        parsed_origin = urlparse(origin)
        same_origin = parsed_origin.netloc.lower() == host.lower() and parsed_origin.scheme.lower() == request.url.scheme.lower()
    else:
        referer = request.headers.get("referer", "")
        fetch_site = request.headers.get("sec-fetch-site", "").lower()
        same_origin = fetch_site == "same-origin" or bool(referer and urlparse(referer).netloc.lower() == host.lower())
    if not same_origin:
        raise HTTPException(status_code=403, detail="Yêu cầu render chỉ được phép từ giao diện ứng dụng cùng nguồn.")


@app.middleware("http")
async def keep_material_studio_local(request: Request, call_next):
    if request.url.path.startswith("/api/material/") or request.url.path.startswith("/files/outputs/material_renders"):
        try:
            _require_local_same_origin(request)
        except HTTPException as exc:
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    return await call_next(request)


def _render_material_snapshot(snapshot: Dict[str, Any], progress_callback, cancel_event):
    if cancel_event.is_set():
        raise RenderJobCancelled("Render đã được hủy trước khi chạy.")
    engine = snapshot.get("engine", "cycles")
    if engine not in {"cycles", "corona_max"}:
        raise MaterialRenderError("Render engine không hợp lệ.", 422)
    if engine == "corona_max":
        if snapshot.get("kind") == "preview":
            raise MaterialRenderError("Preview tự động hiện chỉ dùng Cycles; hãy chọn Corona cho render ảnh final.", 422)
        release_upscaler_model()
        release_inpainter_model()
        if cancel_event.is_set():
            raise RenderJobCancelled("Render Corona đã bị hủy trong lúc chuẩn bị.")
        try:
            if snapshot.get("kind") == "batch":
                return render_corona_batch(snapshot, progress_callback, cancel_event)
            return render_corona(snapshot, progress_callback, cancel_event)
        except CoronaRenderCancelled as exc:
            raise RenderJobCancelled(str(exc)) from exc
    try:
        with gpu_scheduler.acquire("material", cancel_event=cancel_event):
            release_upscaler_model()
            release_inpainter_model()
            if cancel_event.is_set():
                raise RenderJobCancelled("Render đã được hủy trong lúc chuẩn bị GPU.")
            if snapshot.get("kind") == "batch":
                materials = snapshot.get("materials")
                if not isinstance(materials, list):
                    raise MaterialRenderError("SceneSnapshot thiếu danh sách vật liệu.", 400)
                return render_material_batch_cycles(
                    materials=materials,
                    width=snapshot.get("width", 2048),
                    height=snapshot.get("height", 2048),
                    samples=snapshot.get("samples", 256),
                    denoise=snapshot.get("denoise", True),
                    camera_state=snapshot.get("camera_state"),
                    light_angle=snapshot.get("light_angle", 75),
                    environment_preset=snapshot.get("environment_preset", "window_sun"),
                    scene_preset=snapshot.get("scene_preset", "wood_product_v1"),
                    preview_model=snapshot.get("preview_model", "sphere"),
                    output_depth=snapshot.get("output_depth", 8),
                    render_settings=snapshot.get("render_settings"),
                    progress_callback=progress_callback,
                    cancel_event=cancel_event,
                )
            material = snapshot.get("material")
            if not isinstance(material, dict):
                raise MaterialRenderError("SceneSnapshot thiếu dữ liệu vật liệu.", 400)
            material = dict(material)
            material["preview_model"] = snapshot.get("preview_model", "sphere")
            if snapshot.get("kind") == "preview":
                _cleanup_old_material_previews()
                preview_session_id = snapshot.get("preview_session_id")
                preview_revision = snapshot.get("preview_revision")
                output_path = material_preview_output_path(preview_session_id, preview_revision)
                width = min(4096, max(256, int(snapshot.get("width", 960))))
                height = min(4096, max(256, int(snapshot.get("height", 720))))
                preview_quality_profile = snapshot.get("preview_quality_profile", "balanced")
                preview_args = {
                    "material": material,
                    "width": width,
                    "height": height,
                    "samples": snapshot.get("samples", 256),
                    "denoise": True,
                    "camera_state": snapshot.get("camera_state"),
                    "light_angle": snapshot.get("light_angle", 75),
                    "environment_preset": snapshot.get("environment_preset", "window_sun"),
                    "scene_preset": snapshot.get("scene_preset", "wood_product_v1"),
                    "render_settings": snapshot.get("render_settings"),
                    "progress_callback": progress_callback,
                    "cancel_event": cancel_event,
                    "output_path": output_path,
                    "quality_profile": "preview",
                    "preview_quality_profile": preview_quality_profile,
                    "preview_session_id": preview_session_id,
                    "preview_revision": preview_revision,
                }
                try:
                    return render_material_cycles(**preview_args)
                except MaterialRenderError as exc:
                    message = str(exc).lower()
                    is_memory_failure = any(marker in message for marker in ("out of memory", "memory allocation", "cuda_error_out_of_memory"))
                    if not is_memory_failure or preview_quality_profile == "fast":
                        raise
                    if progress_callback:
                        progress_callback({
                            "stage": "preparing",
                            "message": "GPU thiếu bộ nhớ; đang giảm một bậc chất lượng preview và thử lại một lần.",
                            "progress": {"percent": 0},
                        })
                    preview_args["preview_quality_profile"] = "fast"
                    return render_material_cycles(**preview_args)
            return render_material_cycles(
                material=material,
                width=snapshot.get("width", 2048),
                height=snapshot.get("height", 2048),
                samples=snapshot.get("samples", 256),
                denoise=snapshot.get("denoise", True),
                camera_state=snapshot.get("camera_state"),
                    light_angle=snapshot.get("light_angle", 75),
                environment_preset=snapshot.get("environment_preset", "window_sun"),
                scene_preset=snapshot.get("scene_preset", "wood_product_v1"),
                output_depth=snapshot.get("output_depth", 8),
                render_settings=snapshot.get("render_settings"),
                progress_callback=progress_callback,
                cancel_event=cancel_event,
            )
    except GPUWaitCancelled as exc:
        raise RenderJobCancelled("Render đã được hủy khi đang chờ GPU.") from exc
    except MaterialRenderCancelled as exc:
        raise RenderJobCancelled(str(exc)) from exc


def _cleanup_old_material_previews(max_age_seconds: int = 24 * 60 * 60) -> None:
    cutoff = time.time() - max_age_seconds
    try:
        MATERIAL_PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
        for session_dir in MATERIAL_PREVIEW_DIR.iterdir():
            if session_dir.is_symlink() or not session_dir.is_dir():
                continue
            if session_dir.stat().st_mtime < cutoff:
                shutil.rmtree(session_dir, ignore_errors=True)
    except OSError:
        logger.warning("Không thể dọn cache preview Cycles cũ.", exc_info=True)


def get_material_render_job_manager() -> MaterialRenderJobManager:
    global _material_render_job_manager
    if _material_render_job_manager is None:
        _material_render_job_manager = MaterialRenderJobManager(renderer=_render_material_snapshot)
    return _material_render_job_manager


@app.on_event("shutdown")
def shutdown_material_render_job_manager():
    if _material_render_job_manager is not None:
        _material_render_job_manager.shutdown(timeout=10.0)


def _public_render_job(job: Dict[str, Any]) -> Dict[str, Any]:
    public = dict(job)
    def strip_local_paths(value):
        if isinstance(value, dict):
            cleaned = {
                key: strip_local_paths(item)
                for key, item in value.items()
                if key not in {"image_path", "metadata_path", "output_dir"}
            }
            return cleaned
        if isinstance(value, list):
            return [strip_local_paths(item) for item in value]
        return value

    if public.get("result"):
        public["result"] = strip_local_paths(public["result"])
        if public.get("status") == "completed" and "items" not in public["result"]:
            public["result_url"] = f"/api/material/render-jobs/{public['id']}/result"
    if public.get("progress"):
        public["progress"] = strip_local_paths(public["progress"])
    return public


def _normalized_render_settings_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and freeze scene controls before storing a render job."""
    result = dict(payload)
    engine = result.get("engine", "cycles")
    if engine not in {"cycles", "corona_max"}:
        raise HTTPException(status_code=422, detail="Render engine không hợp lệ.")
    result["engine"] = engine
    if engine == "corona_max":
        reference_scene_id = result.get("reference_scene_id", "studio-generated-v1")
        if reference_scene_id != "studio-generated-v1":
            raise HTTPException(status_code=422, detail="Scene Corona chưa được đăng ký.")
        result["reference_scene_id"] = reference_scene_id
    else:
        result.pop("reference_scene_id", None)
    raw = result.get("render_settings")
    if raw is None:
        return result
    preset_id = str(result.get("scene_preset") or "wood_product_v1")
    try:
        result["render_settings"] = normalize_render_settings(raw, preset_id)
    except RenderSettingsError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return result


@app.get("/api/material/render-engines")
def api_material_render_engines(request: Request):
    """Report local engine availability without exposing installation paths."""
    _require_local_same_origin(request)
    corona = probe_corona_runtime()
    cycles_available = find_blender_executable() is not None
    return {
        "engines": {
            "cycles": {
                "available": cycles_available,
                "status": "ready" if cycles_available else "missing_blender",
                "reason": "Blender Cycles portable" if cycles_available else "Không tìm thấy Blender portable.",
            },
            "corona_max": {
                key: corona.get(key)
                for key in ("engine", "available", "status", "reason", "max_version", "corona_version", "license")
            },
        }
    }


@app.post("/api/material/render-jobs")
def api_submit_material_render_job(request: Request, payload: Dict[str, Any] = Body(...)):
    _require_local_same_origin(request)
    if not isinstance(payload.get("material"), dict):
        raise HTTPException(status_code=400, detail="Thiếu dữ liệu vật liệu đang xem.")
    idempotency_key = request.headers.get("idempotency-key") or payload.get("idempotency_key")
    try:
        job = get_material_render_job_manager().submit(
            _normalized_render_settings_payload(payload), idempotency_key=idempotency_key
        )
    except IdempotencyConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RenderJobError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return JSONResponse(content=_public_render_job(job), status_code=202)


@app.post("/api/material/render-batches")
def api_submit_material_render_batch(request: Request, payload: Dict[str, Any] = Body(...)):
    _require_local_same_origin(request)
    materials = payload.get("materials")
    if not isinstance(materials, list) or not materials:
        raise HTTPException(status_code=422, detail="Chọn ít nhất một vật liệu để render hàng loạt.")
    if len(materials) > MAX_BATCH_RENDER_ITEMS:
        raise HTTPException(status_code=422, detail=f"Một lượt render hỗ trợ tối đa {MAX_BATCH_RENDER_ITEMS} vật liệu.")
    if any(not isinstance(material, dict) for material in materials):
        raise HTTPException(status_code=422, detail="Danh sách có vật liệu không hợp lệ.")
    snapshot = dict(payload)
    snapshot["kind"] = "batch"
    snapshot["materials"] = materials
    snapshot.pop("material", None)
    idempotency_key = request.headers.get("idempotency-key") or payload.get("idempotency_key")
    try:
        job = get_material_render_job_manager().submit(
            _normalized_render_settings_payload(snapshot), idempotency_key=idempotency_key
        )
    except IdempotencyConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RenderJobError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return JSONResponse(content=_public_render_job(job), status_code=202)


@app.get("/api/material/render-jobs/{job_id}")
def api_get_material_render_job(request: Request, job_id: str):
    _require_local_same_origin(request)
    job = get_material_render_job_manager().get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy render job.")
    return _public_render_job(job)


@app.get("/api/material/previews/{session_id}/{filename}")
def api_get_material_preview(request: Request, session_id: str, filename: str):
    """Serve only a recent preview image addressed by a random local session token."""
    _require_local_same_origin(request)
    if (
        len(session_id) != 32
        or any(character not in "0123456789abcdef" for character in session_id)
        or not filename.endswith(".png")
    ):
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh preview.")
    revision_text = filename[:-4]
    if not revision_text.isdigit() or len(revision_text) > 16:
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh preview.")
    try:
        image_path = material_preview_output_path(session_id, int(revision_text)).resolve(strict=True)
        image_path.relative_to(MATERIAL_PREVIEW_DIR.resolve())
        if not image_path.is_file() or time.time() - image_path.stat().st_mtime > 24 * 60 * 60:
            raise FileNotFoundError("preview expired")
    except (FileNotFoundError, OSError, RuntimeError, ValueError, MaterialRenderError) as exc:
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh preview.") from exc
    return FileResponse(image_path, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/api/material/render-jobs/{job_id}/events")
async def api_material_render_job_events(request: Request, job_id: str):
    _require_local_same_origin(request)
    manager = get_material_render_job_manager()
    if manager.get(job_id) is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy render job.")

    async def event_stream():
        version = -1
        while not await request.is_disconnected():
            job = await asyncio.to_thread(manager.wait_for_change, job_id, version, 15.0)
            if job is None:
                return
            public_job = _public_render_job(job)
            version = job["version"]
            yield f"id: {version}\nevent: status\ndata: {json.dumps(public_job, ensure_ascii=False)}\n\n"
            if job["status"] in {"completed", "failed", "cancelled"}:
                return

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/material/render-jobs/{job_id}/cancel")
def api_cancel_material_render_job(request: Request, job_id: str):
    _require_local_same_origin(request)
    manager = get_material_render_job_manager()
    if manager.get(job_id) is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy render job.")
    accepted = manager.cancel(job_id)
    return {"accepted": accepted, "job": _public_render_job(manager.get(job_id))}


@app.get("/api/material/render-jobs/{job_id}/result")
def api_download_material_render_result(request: Request, job_id: str):
    _require_local_same_origin(request)
    job = get_material_render_job_manager().get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy render job.")
    if job["status"] != "completed" or not isinstance(job.get("result"), dict):
        raise HTTPException(status_code=409, detail="Render chưa hoàn tất nên chưa thể tải ảnh.")
    raw_path = job["result"].get("image_path")
    try:
        result_path = Path(raw_path).resolve(strict=True)
        result_path.relative_to(RENDER_OUTPUT_DIR.resolve())
    except (TypeError, OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh render hoàn chỉnh.") from exc
    if not result_path.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh render hoàn chỉnh.")
    return FileResponse(result_path, media_type="image/png", filename=result_path.name)

@app.post("/api/material/render-cycles")
async def api_material_render_cycles(request: Request, payload: Dict[str, Any] = Body(...)):
    """Render ảnh studio bằng Blender Cycles; đây là render path tracing ngoại tuyến."""
    _require_local_same_origin(request)
    material = payload.get("material")
    if not isinstance(material, dict):
        raise HTTPException(status_code=400, detail="Thiếu dữ liệu vật liệu đang xem.")
    material = dict(material)
    material["preview_model"] = payload.get("preview_model", "sphere")
    try:
        def render_legacy_job():
            with gpu_scheduler.acquire("material"):
                release_upscaler_model()
                release_inpainter_model()
                return render_material_cycles(
                    material=material,
                    width=payload.get("width", 2048),
                    height=payload.get("height", 2048),
                    samples=payload.get("samples", 256),
                    camera_state=payload.get("camera_state"),
                    light_angle=payload.get("light_angle", 75),
                    environment_preset=payload.get("environment_preset", "window_sun"),
                    scene_preset=payload.get("scene_preset", "wood_product_v1"),
                    output_depth=payload.get("output_depth", 8),
                    render_settings=payload.get("render_settings"),
                )
        result = await asyncio.to_thread(render_legacy_job)
        return result
    except MaterialRenderError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Cycles material render failed")
        raise HTTPException(status_code=500, detail="Không thể hoàn tất render vật liệu.") from exc

@app.post("/api/material/upload-replacement")
async def api_material_upload_replacement(file: UploadFile = File(...)):
    """Stream a bounded image replacement into app storage without buffering it all in RAM."""
    original_filename = file.filename or "texture"
    extension = Path(original_filename).suffix.lower()
    if extension not in SUPPORTED_IMAGE_EXTS:
        raise HTTPException(status_code=415, detail="Định dạng map ảnh không được hỗ trợ.")

    rep_dir = BASE_DIR / "temp" / "material_replacements"
    rep_dir.mkdir(parents=True, exist_ok=True)
    clean_fn = "".join(c if (c.isalnum() or c in (".", "_", "-")) else "_" for c in original_filename)
    out_path = rep_dir / f"{uuid.uuid4().hex}_{clean_fn}"
    partial_path = out_path.with_name(out_path.name + ".partial")
    total_bytes = 0
    try:
        with partial_path.open("xb") as destination:
            while True:
                chunk = await file.read(MATERIAL_MAP_UPLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_MATERIAL_MAP_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Map vượt quá giới hạn upload {MAX_MATERIAL_MAP_UPLOAD_BYTES // (1024 * 1024)} MiB.",
                    )
                destination.write(chunk)

        if total_bytes == 0:
            raise HTTPException(status_code=400, detail="File tải lên đang rỗng.")
        try:
            with Image.open(partial_path) as uploaded_image:
                uploaded_image.verify()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="File tải lên không phải ảnh hợp lệ hoặc đã hỏng.") from exc

        os.replace(partial_path, out_path)
        return {
            "success": True,
            "filename": original_filename,
            "path": str(out_path.resolve()),
            "size_mb": round(total_bytes / (1024 * 1024), 2),
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Material replacement upload failed")
        raise HTTPException(status_code=500, detail="Không thể lưu map ảnh tải lên.") from e
    finally:
        partial_path.unlink(missing_ok=True)
        await file.close()

@app.post("/api/material/scan-folder")
async def api_material_scan_folder(folder_path: str = Form(...)):
    """Quét thông minh thư mục ảnh mẫu, gom nhóm theo mã 5 số đầu và ghép Base Color, Bump, Noise"""
    res = await asyncio.to_thread(scan_folder_with_material_grouping, folder_path)
    if isinstance(res, dict) and isinstance(res.get("materials"), list):
        repository = get_material_document_repository()
        saved_documents = []
        materials = res["materials"]
        display_counts: Dict[str, int] = {}
        for material in materials:
            if isinstance(material, dict):
                display_code = str(material.get("display_code") or material.get("id") or "")
                display_counts[display_code] = display_counts.get(display_code, 0) + 1
        for material in materials:
            if not isinstance(material, dict) or not material.get("id"):
                continue
            saved = repository.get(str(material["id"]))
            display_code = str(material.get("display_code") or material.get("id"))
            if saved is None and display_counts.get(display_code) == 1:
                legacy = repository.get(display_code)
                if legacy is not None and not isinstance(legacy.get("source"), dict):
                    migrated = dict(legacy)
                    legacy_revision = int(legacy.get("revision", 0))
                    migrated["id"] = str(material["id"])
                    migrated["display_code"] = display_code
                    source = dict(material.get("source") or {})
                    source["legacy_document_id"] = display_code
                    source["legacy_revision"] = max(1, legacy_revision)
                    migrated["source"] = source
                    migrated["revision"] = 0
                    try:
                        saved = repository.save(migrated, expected_revision=0)
                    except MaterialRevisionConflict:
                        saved = repository.get(str(material["id"]))
            if saved is not None:
                saved_documents.append(saved)
        res["saved_documents"] = saved_documents
    return res


def _safe_material_folder_component(value: str, *, file_name: bool = False) -> str:
    """Keep browser supplied relative paths inside a managed upload directory."""
    raw = str(value or "")
    if not raw or raw in {".", ".."} or len(raw) > 240 or any(ord(char) < 32 for char in raw):
        raise HTTPException(status_code=400, detail="Tên thư mục hoặc file trong lựa chọn không hợp lệ.")
    suffix = PurePosixPath(raw).suffix.lower() if file_name else ""
    stem = raw[:-len(suffix)] if suffix else raw
    cleaned_stem = "".join(char if (char.isalnum() or char in " _.-") else "_" for char in stem).strip(" .")
    if not cleaned_stem or (file_name and not suffix):
        raise HTTPException(status_code=400, detail="Tên thư mục hoặc file trong lựa chọn không hợp lệ.")
    if cleaned_stem.upper().split(".", 1)[0] in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        cleaned_stem = "_" + cleaned_stem
    return cleaned_stem[:180] + suffix


@app.post("/api/material/scan-browser-folder")
async def api_material_scan_browser_folder(
    request: Request,
    folder_name: str = Form(...),
    relative_paths_json: str = Form(...),
    files: List[UploadFile] = File(...),
):
    """Persist and scan files selected through the browser directory picker."""
    _require_local_same_origin(request)
    if not files or len(files) > MAX_MATERIAL_FOLDER_UPLOAD_FILES:
        raise HTTPException(
            status_code=413 if files else 400,
            detail=f"Thư mục phải có 1–{MAX_MATERIAL_FOLDER_UPLOAD_FILES} ảnh được hỗ trợ.",
        )
    if len(relative_paths_json) > MAX_MATERIAL_FOLDER_UPLOAD_FILES * 1024:
        raise HTTPException(status_code=413, detail="Danh sách đường dẫn trong thư mục quá lớn.")
    try:
        relative_paths = json.loads(relative_paths_json)
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Danh sách đường dẫn trong thư mục không hợp lệ.") from exc
    if not isinstance(relative_paths, list) or len(relative_paths) != len(files):
        raise HTTPException(status_code=400, detail="Số đường dẫn không khớp với số ảnh được chọn.")

    requested_root = str(folder_name or "").strip()
    safe_root = _safe_material_folder_component(requested_root)
    normalized_entries = []
    seen_relative_paths = set()
    for upload, raw_relative_path in zip(files, relative_paths):
        if not isinstance(raw_relative_path, str) or len(raw_relative_path) > 1024:
            raise HTTPException(status_code=400, detail="Đường dẫn ảnh trong thư mục không hợp lệ.")
        normalized = raw_relative_path.replace("\\", "/")
        parts = normalized.split("/")
        if (
            normalized.startswith("/")
            or re.match(r"^[A-Za-z]:", normalized)
            or any(part in {"", ".", ".."} for part in parts)
            or len(parts) < 2
            or parts[0].casefold() != requested_root.casefold()
        ):
            raise HTTPException(status_code=400, detail="Đường dẫn ảnh phải nằm trong đúng thư mục vừa chọn.")
        extension = PurePosixPath(parts[-1]).suffix.lower()
        uploaded_name = Path(upload.filename or "").name
        if extension not in SUPPORTED_IMAGE_EXTS or Path(uploaded_name).suffix.lower() != extension:
            raise HTTPException(status_code=415, detail="Thư mục chứa file không phải định dạng ảnh được hỗ trợ.")
        safe_parts = [_safe_material_folder_component(part) for part in parts[1:-1]]
        safe_parts.append(_safe_material_folder_component(parts[-1], file_name=True))
        safe_relative_path = PurePosixPath(*safe_parts)
        collision_key = safe_relative_path.as_posix().casefold()
        if collision_key in seen_relative_paths:
            raise HTTPException(status_code=400, detail="Thư mục có hai ảnh trùng đường dẫn sau khi chuẩn hóa tên file.")
        seen_relative_paths.add(collision_key)
        normalized_entries.append((upload, safe_relative_path, normalized))

    storage_root = Path(DATA_DIR) / "material_folder_uploads"
    storage_root.mkdir(parents=True, exist_ok=True)
    staging_collection = storage_root / f".upload-{uuid.uuid4().hex}.partial"
    staging_collection.mkdir()
    staging_root = staging_collection / safe_root
    staging_root.mkdir()
    file_records = []
    total_bytes = 0
    final_collection = None
    created_collection = False
    try:
        for upload, relative_path, original_relative_path in normalized_entries:
            destination = staging_root.joinpath(*relative_path.parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            file_bytes = 0
            file_hash = hashlib.sha256()
            with destination.open("xb") as output:
                while True:
                    chunk = await upload.read(MATERIAL_MAP_UPLOAD_CHUNK_BYTES)
                    if not chunk:
                        break
                    file_bytes += len(chunk)
                    total_bytes += len(chunk)
                    if file_bytes > MAX_MATERIAL_MAP_UPLOAD_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail=f"Mỗi map không được vượt quá {MAX_MATERIAL_MAP_UPLOAD_BYTES // (1024 * 1024)} MiB.",
                        )
                    if total_bytes > MAX_MATERIAL_FOLDER_UPLOAD_TOTAL_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail=f"Tổng dung lượng thư mục vượt quá {MAX_MATERIAL_FOLDER_UPLOAD_TOTAL_BYTES // (1024 * 1024)} MiB.",
                        )
                    output.write(chunk)
                    file_hash.update(chunk)
            if file_bytes == 0:
                raise HTTPException(status_code=400, detail="Thư mục có ảnh rỗng.")
            try:
                with Image.open(destination) as uploaded_image:
                    uploaded_image.verify()
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Ảnh {destination.name} không hợp lệ hoặc đã hỏng.") from exc
            file_records.append((original_relative_path.casefold(), file_hash.hexdigest()))

        collection_hash = hashlib.sha256()
        collection_hash.update(safe_root.casefold().encode("utf-8"))
        for relative_path, file_hash in sorted(file_records):
            collection_hash.update(b"\0")
            collection_hash.update(relative_path.encode("utf-8"))
            collection_hash.update(b"\0")
            collection_hash.update(file_hash.encode("ascii"))
        final_collection = storage_root / f"{safe_root}-{collection_hash.hexdigest()[:20]}"
        if final_collection.exists():
            shutil.rmtree(staging_collection)
        else:
            try:
                os.replace(staging_collection, final_collection)
                created_collection = True
            except OSError:
                if not final_collection.is_dir():
                    raise
                shutil.rmtree(staging_collection, ignore_errors=True)

        result = await api_material_scan_folder(str(final_collection / safe_root))
        result["upload_folder_name"] = safe_root
        result["uploaded_file_count"] = len(files)
        if not result.get("success") or not result.get("materials"):
            if created_collection:
                shutil.rmtree(final_collection, ignore_errors=True)
        return result
    except HTTPException:
        if created_collection and final_collection and final_collection.exists():
            shutil.rmtree(final_collection, ignore_errors=True)
        raise
    except Exception as exc:
        logger.exception("Browser material folder upload failed")
        if created_collection and final_collection and final_collection.exists():
            shutil.rmtree(final_collection, ignore_errors=True)
        raise HTTPException(status_code=500, detail="Không thể lưu hoặc quét thư mục ảnh đã chọn.") from exc
    finally:
        if staging_collection.exists():
            shutil.rmtree(staging_collection, ignore_errors=True)
        for upload in files:
            await upload.close()

@app.post("/api/material/export-master-batch")
async def api_material_export_master_batch(
    payload: Dict[str, Any] = Body(...)
):
    """
    Xuất trọn bộ thư viện vật liệu cho 3ds Max Corona, V-Ray, SketchUp, D5 Render
    với kịch bản kéo thả 1-Click tạo thư viện .mat và dàn node trực quan
    """
    materials = payload.get("materials", [])
    if not materials:
        raise HTTPException(status_code=400, detail="Danh sách vật liệu xuất rỗng")

    target_renderers = payload.get("target_renderers", {
        "corona": True,
        "vray_3dsmax": False,
        "sketchup": False,
        "d5": False
    })
    custom_output_dir = payload.get("custom_output_dir", "")
    target_out_dir = resolve_app_path(custom_output_dir) if custom_output_dir and custom_output_dir.strip() else get_output_dir()
    target_out_dir.mkdir(parents=True, exist_ok=True)

    try:
        pkg_info = await asyncio.to_thread(
            build_master_batch_package_on_disk,
            materials_data=materials,
            target_renderers=target_renderers,
            target_dir=target_out_dir
        )
        download_token = _register_material_export_download(Path(pkg_info["zip_path"]))
        download_url = f"/api/material/export-download/{download_token}"
        return {
            "success": True,
            "package_name": pkg_info["package_name"],
            "package_dir": pkg_info["package_dir"],
            "zip_name": pkg_info["zip_name"],
            "zip_url": download_url,
            "download_url": download_url,
            "output_dir": str(target_out_dir.resolve()),
            "scripts": pkg_info["scripts"],
            "total_materials": pkg_info["total_materials"],
            "conversion_summary": pkg_info.get("conversion_summary", {}),
            "conversion_report": pkg_info.get("conversion_report"),
        }
    except Exception as e:
        logger.error(f"Lỗi khi xuất thư viện vật liệu master: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Lỗi xuất thư viện vật liệu: {str(e)}")


@app.get("/api/material/export-download/{token}")
def api_material_export_download(token: str):
    """Serve only a ZIP registered by the material export flow, including custom folders."""
    zip_path = _get_material_export_download(token)
    if zip_path is None or not zip_path.is_file():
        raise HTTPException(status_code=404, detail="Liên kết tải ZIP đã hết hạn hoặc không tồn tại.")
    return FileResponse(
        path=str(zip_path),
        filename=zip_path.name,
        media_type="application/zip",
        content_disposition_type="attachment",
    )

@app.get("/", response_class=HTMLResponse)
def index_page():
    """Phục vụ trang chủ Web UI Studio"""
    html_file = STATIC_DIR / "index.html"
    if html_file.exists():
        return HTMLResponse(content=html_file.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>RenderPrep AI Studio is running</h1>")


@app.post("/api/open-guide")
def api_open_guide(request: Request, lang: str = "en"):
    """Open the bundled illustrated User Guide in the system's default web browser."""
    import webbrowser

    safe_lang = "vi" if str(lang).lower() == "vi" else "en"
    base = str(request.base_url).rstrip("/")
    guide_url = f"{base}/static/guide/index.html?lang={safe_lang}"
    try:
        webbrowser.open(guide_url)
    except Exception as exc:
        logger.warning("Failed to launch default browser for guide: %s", exc)
    return {"success": True, "url": guide_url}
