import os
from pathlib import Path
import logging
import requests
import torch

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("Upgrade4K.Config")

# Base paths (tự động phát hiện khi chạy trong Docker hoặc chạy cục bộ)
BASE_DIR = Path(__file__).resolve().parent.parent
_data_dir_setting = Path(os.environ.get("UPGRADE4K_DATA_DIR", "data")).expanduser()
DATA_DIR = (_data_dir_setting if _data_dir_setting.is_absolute() else BASE_DIR / _data_dir_setting).resolve()
MODELS_DIR = BASE_DIR / "models"
INPUTS_DIR = BASE_DIR / "inputs"
OUTPUTS_DIR = BASE_DIR / "outputs"
TEMP_DIR = BASE_DIR / "temp"

# Đảm bảo các thư mục tồn tại
for d in [DATA_DIR, MODELS_DIR, INPUTS_DIR, OUTPUTS_DIR, TEMP_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# Quản lý thư mục xuất động (người dùng có thể thay đổi tùy ý)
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
            p = BASE_DIR / p
        p = p.resolve()
        p.mkdir(parents=True, exist_ok=True)
        current_output_dir = p
    return current_output_dir

# Danh mục các mô hình AI Super-Resolution hỗ trợ
MODEL_REGISTRY = {
    "4x-ultrasharp": {
        "name": "4x-UltraSharp (Chuyên Thủy Tinh, Pha Lê & Chi Tiết Sắc Nét)",
        "description": "Tái tạo hoàn hảo chất liệu thủy tinh, khúc xạ pha lê, caustics và ánh lóa phản quang, không bị bết dính như nhựa.",
        "filename": "4x-UltraSharp.pth",
        "scale": 4,
        "url": "https://huggingface.co/lokCX/4x-Ultrasharp/resolve/main/4x-UltraSharp.pth",
        "size_mb": 63.8
    },
    "realesrgan-x4plus": {
        "name": "Real-ESRGAN x4 Plus",
        "description": "Tối ưu cho ảnh thực tế, phong cảnh, texture chi tiết cao, chân dung.",
        "filename": "RealESRGAN_x4plus.pth",
        "scale": 4,
        "url": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth",
        "size_mb": 67.0
    },
    "realesrgan-x4plus-anime": {
        "name": "Real-ESRGAN Anime 6B",
        "description": "Tối ưu cho tranh vẽ 2D, anime, minh họa, nét vẽ sắc nhọn.",
        "filename": "RealESRGAN_x4plus_anime_6B.pth",
        "scale": 4,
        "url": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.2.4/RealESRGAN_x4plus_anime_6B.pth",
        "size_mb": 17.9
    },
    "realesr-general-x4v3": {
        "name": "Real-ESRGAN General v3 Fast",
        "description": "Mô hình gọn nhẹ, tốc độ siêu nhanh (3s), khử nhiễu nén JPEG.",
        "filename": "realesr-general-x4v3.pth",
        "scale": 4,
        "url": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-general-x4v3.pth",
        "size_mb": 4.1
    }
}

DEFAULT_MODEL_KEY = "4x-ultrasharp"

# Phát hiện thiết bị phần cứng
def get_device_info():
    if torch.cuda.is_available():
        device_name = torch.cuda.get_device_name(0)
        vram_total = torch.cuda.get_device_properties(0).total_memory / (1024 ** 3)
        return {
            "device": "cuda",
            "device_name": device_name,
            "vram_gb": round(vram_total, 2),
            "status": f"NVIDIA GPU: {device_name} ({vram_gb_formatted(vram_total)})"
        }
    return {
        "device": "cpu",
        "device_name": "CPU",
        "vram_gb": 0,
        "status": "CPU Mode (Đang chạy bằng vi xử lý)"
    }

def vram_gb_formatted(gb: float) -> str:
    return f"{gb:.1f} GB VRAM"

def download_model(model_key: str) -> Path:
    """Tải trọng số model từ internet nếu chưa có sẵn trong thư mục models/"""
    if model_key not in MODEL_REGISTRY:
        raise ValueError(f"Mô hình không hợp lệ: {model_key}")
    
    info = MODEL_REGISTRY[model_key]
    model_path = MODELS_DIR / info["filename"]
    
    if model_path.exists() and model_path.stat().st_size > 1024 * 1024:
        return model_path

    logger.info(f"Đang tải mô hình {info['name']} từ {info['url']}...")
    try:
        response = requests.get(info["url"], stream=True, timeout=60)
        response.raise_for_status()
        
        tmp_path = model_path.with_suffix(".tmp")
        total_size = int(response.headers.get("content-length", 0))
        downloaded = 0
        
        with open(tmp_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    f.write(chunk)
                    downloaded += len(chunk)
                    if total_size > 0:
                        pct = (downloaded / total_size) * 100
                        logger.info(f"Tiến độ tải: {pct:.1f}% ({downloaded / 1024 / 1024:.1f}MB/{total_size / 1024 / 1024:.1f}MB)")

        tmp_path.rename(model_path)
        logger.info(f"Tải thành công: {model_path.name}")
        return model_path
    except Exception as e:
        if tmp_path.exists():
            tmp_path.unlink()
        logger.error(f"Lỗi khi tải mô hình {model_key}: {e}")
        raise RuntimeError(f"Không thể tải mô hình {model_key}: {e}")
