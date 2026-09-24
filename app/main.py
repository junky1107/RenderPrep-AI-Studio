import os
import io
import time
import uuid
import zipfile
import logging
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, File, UploadFile, Form, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image

from app.config import (
    BASE_DIR,
    MODELS_DIR,
    INPUTS_DIR,
    OUTPUTS_DIR,
    MODEL_REGISTRY,
    DEFAULT_MODEL_KEY,
    get_device_info
)
from app.upscaler import upscaler_engine

logger = logging.getLogger("Upgrade4K.API")

app = FastAPI(
    title="AI 4K Image Upscaler Studio",
    description="Hệ thống nâng cấp ảnh 4K bằng trí tuệ nhân tạo với khả năng bảo toàn màu sắc tuyệt đối",
    version="1.0.0"
)

# Kích hoạt CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount các thư mục tĩnh và thư mục chứa ảnh
STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/files/inputs", StaticFiles(directory=str(INPUTS_DIR)), name="inputs")
app.mount("/files/outputs", StaticFiles(directory=str(OUTPUTS_DIR)), name="outputs")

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
        "hardware": dev_info,
        "models": models_list,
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
    client_session_id: Optional[str] = Form(None)
):
    """Xử lý nâng cấp 1 ảnh đơn lẻ lên 4K"""
    if not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Vui lòng tải lên tệp định dạng hình ảnh hợp lệ (PNG, JPG, WEBP,...)")

    contents = await file.read()
    try:
        pil_image = Image.open(io.BytesIO(contents))
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Không thể đọc file ảnh: {e}")

    # Tạo mã định danh duy nhất cho phiên xử lý
    session_id = client_session_id or uuid.uuid4().hex[:10]
    original_stem = Path(file.filename).stem or "image"
    
    # Lưu ảnh gốc vào thư mục inputs
    input_filename = f"{session_id}_orig_{original_stem}.png"
    input_path = INPUTS_DIR / input_filename
    pil_image.save(input_path, format="PNG")

    progress_store[session_id] = {"current": 0, "total": 1, "pct": 0, "status": "initializing"}

    def on_progress(cur, tot):
        pct = round((cur / tot) * 100) if tot > 0 else 0
        progress_store[session_id] = {"current": cur, "total": tot, "pct": pct, "status": "processing"}

    try:
        # Chạy quy trình AI Upscale trên thread riêng để không block API
        result = await asyncio.to_thread(
            upscaler_engine.upscale,
            input_image=pil_image,
            model_key=model_key,
            target_mode=target_mode,
            color_mode=color_mode,
            custom_scale=custom_scale,
            tile_size=tile_size,
            progress_callback=on_progress,
            glass_enhancement=glass_mode
        )

        progress_store[session_id] = {"current": 1, "total": 1, "pct": 100, "status": "completed"}

        # Lưu ảnh đầu ra 4K vào thư mục outputs
        ext = output_format.lower()
        if ext not in ["png", "jpg", "jpeg", "webp"]:
            ext = "png"
        
        save_format = "JPEG" if ext in ["jpg", "jpeg"] else ext.upper()
        output_filename = f"{session_id}_4k_{original_stem}.{ext}"
        output_path = OUTPUTS_DIR / output_filename
        
        save_kwargs = {}
        if save_format == "JPEG":
            save_kwargs = {"quality": 98, "subsampling": 0}
        elif save_format == "WEBP":
            save_kwargs = {"quality": 98, "lossless": False}
        elif save_format == "PNG":
            save_kwargs = {"compress_level": 3}

        result["image"].save(output_path, format=save_format, **save_kwargs)

        out_w, out_h = result["output_size"]
        file_size_mb = round(output_path.stat().st_size / (1024 * 1024), 2)

        return {
            "success": True,
            "session_id": session_id,
            "original_filename": file.filename,
            "output_filename": output_filename,
            "original_url": f"/files/inputs/{input_filename}",
            "output_url": f"/files/outputs/{output_filename}",
            "download_url": f"/api/download/{output_filename}",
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

            res = upscaler_engine.upscale(
                input_image=pil_image,
                model_key=model_key,
                target_mode=target_mode,
                color_mode=color_mode,
                custom_scale=custom_scale
            )

            output_filename = f"{session_id}_4k_{original_stem}.png"
            output_path = OUTPUTS_DIR / output_filename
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

@app.get("/api/history")
def get_recent_history():
    """Lấy danh sách các ảnh 4K vừa tạo gần đây"""
    files = list(OUTPUTS_DIR.glob("*.*"))
    # Sắp xếp theo thời gian mới nhất
    files.sort(key=lambda x: x.stat().st_mtime, reverse=True)
    history = []
    for f in files[:24]:
        history.append({
            "filename": f.name,
            "url": f"/files/outputs/{f.name}",
            "download_url": f"/api/download/{f.name}",
            "size_mb": round(f.stat().st_size / (1024 * 1024), 2),
            "created_at": time.strftime("%H:%M:%S %d/%m/%Y", time.localtime(f.stat().st_mtime))
        })
    return {"history": history}

@app.api_route("/api/download/{filename}", methods=["GET", "HEAD"])
def download_file(filename: str):
    """Tải tệp ảnh về máy, hỗ trợ cả GET và HEAD cho trình duyệt Chrome/Edge"""
    file_path = OUTPUTS_DIR / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp yêu cầu.")
    
    ext = file_path.suffix.lower()
    media_types = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp"
    }
    media_type = media_types.get(ext, "image/png")

    return FileResponse(
        path=str(file_path),
        filename=filename,
        media_type=media_type,
        content_disposition_type="attachment"
    )

@app.get("/", response_class=HTMLResponse)
def index_page():
    """Phục vụ trang chủ Web UI Studio"""
    html_file = STATIC_DIR / "index.html"
    if html_file.exists():
        return HTMLResponse(content=html_file.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>AI 4K Image Upscaler is running</h1>")
