import os
import io
import re
import json
import uuid
import shutil
import hashlib
import zipfile
import logging
import copy
import math
from pathlib import Path
from typing import Dict, Any, List, Optional
from PIL import Image

from app.config import BASE_DIR
from app.material_source import make_source_info
from app.material_baking import bake_material_maps
from app.material_conversion import convert_material
from app.material_surface import resolve_map_uv, resolve_surface

# Keep Pillow's decompression-bomb and truncated-image safeguards enabled process-wide.

logger = logging.getLogger("Upgrade4K.MaterialExporter")

SUPPORTED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}

# Thư mục cache đệm thumbnail để giải phóng tài nguyên CPU & RAM
CACHE_THUMB_DIR = BASE_DIR / "temp" / "material_thumbnails"
CACHE_PREVIEW_DIR = BASE_DIR / "temp" / "material_previews"
CACHE_THUMB_DIR.mkdir(parents=True, exist_ok=True)
CACHE_PREVIEW_DIR.mkdir(parents=True, exist_ok=True)

def sanitize_material_name(name: str) -> str:
    """Chuẩn hóa tên vật liệu an toàn cho MAXScript, Ruby và tên file"""
    clean = "".join(c if (c.isalnum() or c in ("_", "-")) else "_" for c in name)
    clean = clean.strip("_")
    return clean or "Material_3D"


def _ruby_string_literal(value: Any) -> str:
    """Encode an arbitrary value as a Ruby UTF-8 string without interpolation."""
    utf8_bytes = ",".join(str(byte) for byte in str(value).encode("utf-8"))
    return f"[{utf8_bytes}].pack('C*').force_encoding('UTF-8')"

def extract_material_id(filename: str) -> str:
    """
    Trích xuất 5 chữ số đầu tiên từ tên file ảnh theo quy tắc
    Ví dụ: '21386-bitmap-van-go...' -> '21386'
           '21134_melamine...' -> '21134'
    """
    stem = Path(filename).stem
    # 1. Tìm 5 chữ số liên tiếp ở đầu hoặc trong tên
    m = re.match(r"^(\d{5})", stem)
    if m:
        return m.group(1)
    m = re.search(r"\b(\d{5})\b", stem)
    if m:
        return m.group(1)
    m = re.search(r"(\d{3,6})", stem)
    if m:
        return m.group(1)
    # Fallback nếu không có số: lấy 5 ký tự an toàn đầu tiên
    safe = sanitize_material_name(stem)
    return safe[:5] if len(safe) >= 5 else safe

def get_standard_material_names(mat_id: str) -> Dict[str, str]:
    """Sinh bộ tên chuẩn theo yêu cầu đầu ra cho 4 bộ render"""
    clean_id = sanitize_material_name(mat_id)
    return {
        "corona": f"{clean_id}-render-3dsmax",
        "vray_3dsmax": f"{clean_id}-bitmap-vray",
        "sketchup": f"{clean_id}-render-sketchup",
        "d5": f"{clean_id}-render-d5"
    }

def analyze_image_map_type(image_path: Path) -> str:
    """
    Phân tích thị giác máy tính tự động nhận diện loại map ngay cả khi tên file bị đặt sai:
    - 'normal': Tangent-space vector map (sắc xanh tím đặc trưng, Blue dominant #8080ff).
    - 'bump': Height / Bump map (thang độ xám Monochromatic R ≈ G ≈ B, không có sắc màu).
    - 'base_color': Ảnh vân vật liệu gốc (màu sắc tự nhiên, saturation cao).
    """
    try:
        from PIL import ImageStat
        with Image.open(image_path) as img:
            thumb = img.convert("RGB")
            thumb.thumbnail((64, 64), Image.Resampling.NEAREST)
            stat = ImageStat.Stat(thumb)
            r, g, b = stat.mean[:3]
            color_diff = abs(r - g) + abs(g - b) + abs(b - r)
            blue_dominance = b - ((r + g) / 2)

            # 1. Normal Map: Kênh Blue vượt trội hẳn (sắc tím tiếp tuyến Tangent Space)
            if blue_dominance > 25 and b > 140:
                return "normal"

            # 2. Bump Map: Thang độ xám (R, G, B xấp xỉ nhau, không có màu sắc)
            if color_diff < 15:
                return "bump"

            # 3. Mặc định là Base Color (ảnh màu vân vật liệu thực tế)
            return "base_color"
    except Exception as e:
        logger.warning(f"Không thể phân tích ảnh {image_path.name}: {e}")
        return "base_color"

def get_or_create_thumbnail_bytes(image_path: Path, max_size: int = 240) -> bytes:
    """Tạo và đọc thumbnail đệm trên đĩa siêu nhanh, chống giật lag khi tải hàng trăm ảnh"""
    if not image_path.exists():
        raise FileNotFoundError(f"Không tìm thấy file: {image_path}")
    
    stat = image_path.stat()
    cache_key = hashlib.md5(f"{image_path.resolve()}_{stat.st_mtime}_{stat.st_size}_{max_size}".encode("utf-8")).hexdigest()
    cache_file = CACHE_THUMB_DIR / f"{cache_key}.jpg"
    
    if cache_file.exists() and cache_file.stat().st_size > 0:
        return cache_file.read_bytes()
    
    try:
        with Image.open(image_path) as img:
            if getattr(img, "format", "") == "JPEG":
                try:
                    img.draft("RGB", (max_size * 2, max_size * 2))
                except Exception:
                    pass
            img.thumbnail((max_size, max_size), Image.Resampling.BILINEAR)
            thumb_img = img.convert("RGB")
            thumb_img.save(cache_file, format="JPEG", quality=80, optimize=True)
            return cache_file.read_bytes()
    except Exception as e:
        logger.error(f"Lỗi tạo thumbnail cho {image_path.name}: {e}")
        # Trả về ảnh rỗng fallback
        fallback = Image.new("RGB", (max_size, max_size), color=(30, 35, 45))
        thumb_io = io.BytesIO()
        fallback.save(thumb_io, format="JPEG")
        return thumb_io.getvalue()

def get_or_create_preview_texture_bytes(
    image_path: Path,
    max_size: int = 1024,
    data_map: bool = False,
    lossless: bool = False,
) -> bytes:
    """Create a bounded texture preview, optionally lossless for GPU material shading."""
    if not image_path.exists():
        raise FileNotFoundError(f"Không tìm thấy file: {image_path}")
    
    stat = image_path.stat()
    cache_key = hashlib.md5(f"preview_{int(data_map)}_{int(lossless)}_{image_path.resolve()}_{stat.st_mtime}_{stat.st_size}_{max_size}".encode("utf-8")).hexdigest()
    use_png = data_map or lossless
    cache_file = CACHE_PREVIEW_DIR / (f"{cache_key}.png" if use_png else f"{cache_key}.jpg")
    
    if cache_file.exists() and cache_file.stat().st_size > 0:
        return cache_file.read_bytes()
    
    try:
        with Image.open(image_path) as img:
            img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
            if data_map:
                has_alpha = "A" in img.getbands() or "transparency" in img.info
                preview_img = img.convert("RGBA" if has_alpha else ("L" if img.mode in ("1", "L", "I;16", "I") else "RGB"))
                preview_img.save(cache_file, format="PNG", compress_level=1)
            elif lossless:
                preview_img = img.convert("RGB")
                preview_img.save(cache_file, format="PNG", compress_level=1)
            else:
                preview_img = img.convert("RGB")
                preview_img.save(cache_file, format="JPEG", quality=85, optimize=True)
            return cache_file.read_bytes()
    except Exception as e:
        logger.error(f"Lỗi tạo preview texture cho {image_path.name}: {e}")
        fallback = Image.new("RGB", (max_size, max_size), color=(128, 128, 128))
        output = io.BytesIO()
        if use_png:
            fallback.save(output, format="PNG", compress_level=1)
        else:
            fallback.save(output, format="JPEG", quality=85, optimize=True)
        return output.getvalue()

def scan_folder_with_material_grouping(folder_path_str: str) -> Dict[str, Any]:
    """
    Quét thông minh thư mục:
    1. Nhận diện các file mẫu Base Color, Bump, Normal/Noise.
    2. Gom nhóm theo mã 5 số đầu (ví dụ: 21386).
    3. Nhận diện map bump dùng chung (ví dụ: 'Bump EV.jpg' trong thư mục).
    4. Trả về cấu trúc sẵn sàng cho bảng chỉnh sửa 1 dòng / 1 vật liệu.
    """
    raw_str = (folder_path_str or "").strip('"\' \t\r\n')
    
    # 1. Xác định thư mục đích
    # Nếu không nhập gì, mặc định nạp sample để giao diện ban đầu đỡ trống
    is_sample_dir = False
    if not raw_str or raw_str.lower() in ("sample", "sample/", "sample\\") or Path(raw_str).name.lower() == "sample":
        is_sample_dir = True
        if not raw_str:
            raw_str = "sample"

    p_direct = Path(raw_str).expanduser()
    if not p_direct.is_absolute():
        p_direct = BASE_DIR / p_direct
    target_dir: Optional[Path] = None
    if p_direct.exists() and p_direct.is_dir():
        target_dir = p_direct.resolve()

    # Chỉ khi người dùng thực sự muốn quét sample thì mới tìm kiếm trong các thư mục sample
    if not target_dir and is_sample_dir:
        candidate_paths: List[Path] = [
            BASE_DIR / "sample",
        ]
        for cand in candidate_paths:
            try:
                resolved = cand.resolve()
                if resolved.exists() and resolved.is_dir():
                    target_dir = resolved
                    break
            except Exception:
                continue

    if not target_dir:
        return {
            "success": False,
            "error": f"Thư mục không tồn tại: {raw_str}",
            "materials": [],
            "shared_maps": []
        }

    p = target_dir

    # 2. Quét đệ quy (Recursive) toàn bộ file ảnh trong thư mục và TẤT CẢ các thư mục con
    all_files: List[Path] = []
    for root_dir, dirs, files in os.walk(p):
        for fn in files:
            fp = Path(root_dir) / fn
            # Nếu đang quét thư mục sample, bỏ qua folder test crop cũ 'MELAMINE S6' để không lẫn vật liệu 21334
            if is_sample_dir and "melamine s6" in str(fp).lower():
                continue
            if fp.suffix.lower() in SUPPORTED_IMAGE_EXTS:
                all_files.append(fp)

    # 3. Tìm map Bump dùng chung (ví dụ: 'Bump EV.jpg' ở thư mục gốc hoặc có tên Bump EV)
    shared_bump_file: Optional[Path] = None
    shared_maps: List[Dict[str, Any]] = []

    for f in all_files:
        fn_lower = f.name.lower()
        # Ưu tiên file bump nằm trực tiếp ở thư mục gốc p
        if "bump" in fn_lower and not re.match(r"^\d{4,6}", f.name):
            if f.parent.resolve() == p.resolve():
                shared_bump_file = f
                break
    if not shared_bump_file:
        for f in all_files:
            if "bump ev" in f.name.lower():
                shared_bump_file = f
                break

    if shared_bump_file:
        shared_maps.append({
            "type": "shared_bump",
            "name": shared_bump_file.name,
            "path": str(shared_bump_file.resolve()),
            "size_mb": round(shared_bump_file.stat().st_size / (1024 * 1024), 2)
        })

    # 4. Gom nhóm thông minh theo từng Vật Liệu:
    # Hỗ trợ cả 3 cấu trúc:
    #   - Mỗi vật liệu là 1 thư mục con (ví dụ: sample/21386, sample/21387)
    #   - Tất cả các file nằm chung 1 thư mục lớn với tiền tố mã số (ví dụ: 21386-..., 21387-...)
    #   - Quét thẳng vào 1 thư mục vật liệu đơn chỉ có 2-5 file (ví dụ: 1 folder 3 file đặt tên bất kỳ)
    groups: Dict[tuple[str, str], List[Path]] = {}

    # Kiểm tra xem có phải là 1 thư mục vật liệu đơn không
    has_subdirs = any((p / d).is_dir() for d in os.listdir(p)) if p.exists() else False
    if not has_subdirs and 2 <= len(all_files) <= 5:
        single_mat_id = ""
        for f in all_files:
            m = re.search(r"(\d{4,6})", f.name)
            if m:
                single_mat_id = m.group(1)
                break
        if not single_mat_id:
            m_p = re.search(r"(\d{4,6})", p.name)
            single_mat_id = m_p.group(1) if m_p else sanitize_material_name(p.name)

        groups[(".", single_mat_id)] = all_files
    else:
        for f in all_files:
            # Nếu là file bump dùng chung ở ngay thư mục gốc p, không gom thành 1 vật liệu riêng
            if shared_bump_file and f.resolve() == shared_bump_file.resolve() and f.parent.resolve() == p.resolve():
                continue

            mat_id = ""
            # 4a. Kiểm tra mã 5 số trong tên file
            m_file = re.search(r"(\d{4,6})", f.name)
            if m_file:
                mat_id = m_file.group(1)
            elif f.parent.resolve() != p.resolve():
                # 4b. Nếu file không có mã số nhưng nằm trong thư mục con (ví dụ 21386/Bump EV.jpg)
                m_folder = re.search(r"(\d{4,6})", f.parent.name)
                if m_folder:
                    mat_id = m_folder.group(1)
                else:
                    mat_id = sanitize_material_name(f.parent.name)
            else:
                # 4c. File ở thư mục gốc không có số
                mat_id = sanitize_material_name(f.stem)

            if not mat_id:
                mat_id = "Material"

            material_dir = f.parent
            for parent in f.parents:
                if parent == p.parent:
                    break
                parent_code = re.search(r"(\d{4,6})", parent.name)
                if parent.name.casefold() == mat_id.casefold() or (parent_code and parent_code.group(1) == mat_id):
                    material_dir = parent
                    break
            relative_material_dir = material_dir.relative_to(p).as_posix() or "."
            group_key = (relative_material_dir, mat_id)
            groups.setdefault(group_key, []).append(f)

    # 5. Phân định từng vai trò map trong từng nhóm
    materials: List[Dict[str, Any]] = []
    for (relative_material_dir, mat_id), file_list in groups.items():
        base_color_file: Optional[Path] = None
        normal_file: Optional[Path] = None
        noise_file: Optional[Path] = None
        bump_file: Optional[Path] = None

        # Bước 5a: Ưu tiên nhận diện theo từ khóa tên file
        for f in file_list:
            fn_lower = f.name.lower()
            if "normal" in fn_lower:
                if not normal_file:
                    normal_file = f
            elif "noise" in fn_lower or "roughness" in fn_lower or "refract" in fn_lower:
                if not noise_file:
                    noise_file = f
            elif "bump" in fn_lower:
                if not bump_file:
                    bump_file = f
            elif "fullresolution" in fn_lower or "diffuse" in fn_lower or "albedo" in fn_lower or "base" in fn_lower or "crop" in fn_lower:
                if not base_color_file:
                    base_color_file = f

        # Bước 5b: THỊ GIÁC MÁY TÍNH (Computer Vision AI Fallback)
        # Nếu tên file đặt lung tung (ví dụ: img1.jpg, 02.png, abc.jpg), tự động phân tích phổ màu và vector bề mặt của ảnh!
        unassigned_files = [f for f in file_list if f not in (base_color_file, normal_file, noise_file, bump_file)]
        if (not base_color_file or not normal_file or not noise_file or not bump_file) and unassigned_files:
            for f in unassigned_files:
                detected_type = analyze_image_map_type(f)
                if detected_type == "normal" and not normal_file:
                    normal_file = f
                elif detected_type == "bump" and not bump_file:
                    bump_file = f
                elif detected_type == "base_color" and not base_color_file:
                    base_color_file = f

        # Nếu sau cả 2 bước vẫn chưa có base_color thì lấy file đầu tiên còn lại
        if not base_color_file:
            for f in file_list:
                if f not in (normal_file, noise_file, bump_file):
                    base_color_file = f
                    break
            if not base_color_file and file_list:
                base_color_file = file_list[0]

        # Nếu không có bump riêng, gán sang map bump dùng chung (ví dụ Bump EV.jpg)
        if not bump_file and shared_bump_file:
            bump_file = shared_bump_file

        std_names = get_standard_material_names(mat_id)
        source_info = make_source_info(p, p / relative_material_dir if relative_material_dir != "." else p, mat_id)

        # Mặc định kết nối noise map vào refraction_amount như ảnh 1 của user, kèm tùy chọn base_rough
        mat_item = {
            "id": source_info["material_key"],
            "display_code": mat_id,
            "source": source_info,
            "custom_name": std_names["corona"],  # Mặc định theo 3ds Max Corona
            "std_names": std_names,
            "base_color": {
                "name": base_color_file.name if base_color_file else "",
                "path": str(base_color_file.resolve()) if base_color_file else "",
                "size_mb": round(base_color_file.stat().st_size / (1024 * 1024), 2) if base_color_file else 0
            },
            "bump": {
                "name": bump_file.name if bump_file else (shared_bump_file.name if shared_bump_file else ""),
                "path": str(bump_file.resolve()) if bump_file else (str(shared_bump_file.resolve()) if shared_bump_file else ""),
                "map_kind": "normal" if (bump_file or shared_bump_file) and analyze_image_map_type(bump_file or shared_bump_file) == "normal" else "height",
                "is_shared": (bump_file == shared_bump_file and shared_bump_file is not None),
                "size_mb": round(bump_file.stat().st_size / (1024 * 1024), 2) if bump_file else 0
            },
            "normal": {
                "name": normal_file.name if normal_file else "",
                "path": str(normal_file.resolve()) if normal_file else "",
                "map_kind": "normal",
                "size_mb": round(normal_file.stat().st_size / (1024 * 1024), 2) if normal_file else 0
            },
            "noise": {
                "name": noise_file.name if noise_file else "",
                "path": str(noise_file.resolve()) if noise_file else "",
                "map_kind": "scalar",
                "size_mb": round(noise_file.stat().st_size / (1024 * 1024), 2) if noise_file else 0
            },
            # Các thông số vật liệu (khớp 100% với các thông số khoanh đỏ trong 3ds Max CoronaPhysicalMtl)
            "params": {
                "corona_model": "physical",
                "texture_scale": 1.0,
                "level": 1.0,           # Cường độ của map gốc (Base Layer Level)
                "roughness": 0.30,      # Độ bóng / nhám chuẩn archviz melamine satin (thay vì 0.75 làm mất bóng)
                "bump": 0.35,           # Độ sần sùi vân gỗ vi mô
                "ior": 1.52,            # Đơn vị phản xạ / khúc xạ chuẩn sơn bóng/melamine
                "noise_target": "refraction",  # Mặc định nối vào refraction amount
                # Thông số nâng cao (mặc định ẩn trong mũi tên xổ xuống):
                "preset": "default",
                "metalness": 0.0,
                "thin_shell": False,
                "anisotropy": 0.0,
                "aniso_rot": 0.0,
                "translucency": 0.0,
                "refract_amount": 0.0,
                "caustics": False,
                "dispersion": 40.0,
                "clearcoat": 0.0,       # Chỉ thêm clearcoat khi người dùng chọn vật liệu có lớp phủ
                "clearcoat_rough": 0.18,
                "clearcoat_ior": 1.52,
                "opacity": 1.0
            },
            "selected": True
        }
        materials.append(mat_item)

    materials.sort(key=lambda x: x["id"])
    return {
        "success": True,
        "folder_path": str(p),
        "total_materials": len(materials),
        "materials": materials,
        "shared_bump": {
            "name": shared_bump_file.name if shared_bump_file else "",
            "path": str(shared_bump_file.resolve()) if shared_bump_file else ""
            , "map_kind": "normal" if shared_bump_file and analyze_image_map_type(shared_bump_file) == "normal" else "height"
        } if shared_bump_file else None,
        "shared_maps": shared_maps
    }

# ==============================================================================
# BỘ SINH MAXSCRIPT NATIVE MASTER (KÉO 1 FILE TẠO TOÀN BỘ THƯ VIỆN)
# ==============================================================================

def _maxscript_literal(value: Any) -> str:
    """Quote file names for MAXScript source without permitting code injection."""
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\r", "").replace("\n", "")


def _material_number(params: Dict[str, Any], key: str, default: float, minimum: float, maximum: float) -> float:
    try:
        value = float(params.get(key, default))
    except (TypeError, ValueError):
        value = default
    if value != value or abs(value) == float("inf"):
        value = default
    return max(minimum, min(maximum, value))


def _corona_uv_setup(map_variable: str, role: str, uv: Dict[str, Any]) -> str:
    repeat_u = float(uv["repeat_u"]) * float(uv["crop_size_u"])
    repeat_v = float(uv["repeat_v"]) * float(uv["crop_size_v"])
    angle = float(uv["rotation_degrees"])
    cosine = math.cos(math.radians(angle))
    sine = math.sin(math.radians(angle))
    offset_u = float(uv["crop_center_u"]) - (cosine * repeat_u * 0.5 - sine * repeat_v * 0.5)
    offset_v = float(uv["crop_center_v"]) - (sine * repeat_u * 0.5 + cosine * repeat_v * 0.5)
    return f"""
                try (
                    {map_variable}.coords.mapChannel = {int(uv['uv_channel'])}
                    {map_variable}.coords.U_Tiling = {repeat_u:.6f}
                    {map_variable}.coords.V_Tiling = {repeat_v:.6f}
                    {map_variable}.coords.W_Angle = {angle:.6f}
                    {map_variable}.coords.U_Offset = {offset_u:.6f}
                    {map_variable}.coords.V_Offset = {offset_v:.6f}
                    if (abs({map_variable}.coords.U_Tiling - {repeat_u:.6f}) > 0.00001) or
                       (abs({map_variable}.coords.V_Tiling - {repeat_v:.6f}) > 0.00001) or
                       (abs({map_variable}.coords.W_Angle - {angle:.6f}) > 0.00001) or
                       (abs({map_variable}.coords.U_Offset - {offset_u:.6f}) > 0.00001) or
                       (abs({map_variable}.coords.V_Offset - {offset_v:.6f}) > 0.00001) or
                       ({map_variable}.coords.mapChannel != {int(uv['uv_channel'])}) do
                        format "[!] UV readback mismatch for {role} map on material {map_variable}.\\n"
                ) catch (format "[!] UV transform for {role} map could not be applied/read back: %\\n" (getCurrentException()))
    """


def _corona_preflight_helpers() -> str:
    return r"""
    fn ai4kSetVerifiedProperty target propertyName value context =
    (
        if not (isProperty target propertyName) then
        (
            format "[!] Unsupported property % on %; value was not applied.\n" propertyName context
            false
        )
        else
        (
            local setSucceeded = try (setProperty target propertyName value; true) catch (false)
            local readValue = try (getProperty target propertyName) catch (undefined)
            if (not setSucceeded) or (readValue == undefined) or (readValue != value) then
            (
                format "[!] Property readback failed for %.% (requested %, got %).\n" context propertyName value readValue
                false
            )
            else true
        )
    )
    fn ai4kSetFirstVerifiedProperty target candidates value context =
    (
        for propertyName in candidates do
        (
            if isProperty target propertyName then
                if ai4kSetVerifiedProperty target propertyName value context do return true
        )
        format "[!] No writable property matched % on %; requested value % was not applied.\n" candidates context value
        false
    )
    fn ai4kSetBitmapInputGamma target imagePath gammaValue context =
    (
        if isProperty target #bitmap then
        (
            local sourceBitmap = try (openBitmap imagePath gamma:gammaValue) catch (undefined)
            if sourceBitmap == undefined then
            (
                format "[!] Could not load bitmap with gamma % for % (%).\n" gammaValue context imagePath
                false
            )
            else
            (
                local assigned = try (target.bitmap = sourceBitmap; true) catch (false)
                local actualGamma = try (target.bitmap.inputGammaValue) catch (try (target.bitmap.gamma) catch (undefined))
                if (not assigned) or (actualGamma == undefined) or (abs(actualGamma - gammaValue) > 0.0001) then
                (
                    format "[!] Bitmap gamma verification failed for % (requested %, got %).\n" context gammaValue actualGamma
                    false
                )
                else true
            )
        )
        else ai4kSetFirstVerifiedProperty target #(#inputGamma, #gamma, #gammaOverride) gammaValue context
    )
    """


def generate_corona_master_maxscript(materials_data: List[Dict[str, Any]], relative_tex_dir: str = "textures") -> str:
    """Build Corona materials with explicit map modes and independent UV transforms."""
    relative_tex_dir = _maxscript_literal(relative_tex_dir.replace("/", "\\"))
    mat_blocks = []

    for idx, mat in enumerate(materials_data):
        name = sanitize_material_name(mat.get("custom_name") or f"{mat.get('id', 'Material')}-render-3dsmax")
        name_lit = _maxscript_literal(name)
        params = mat.get("params") if isinstance(mat.get("params"), dict) else {}
        export_material = copy.deepcopy(mat)
        # The library exporter resolves textures beside the generated .mat file,
        # so records that only carry a filename still have a valid export asset.
        for role in ("base_color", "bump", "normal", "noise"):
            asset = export_material.get(role)
            if isinstance(asset, dict) and not asset.get("path") and asset.get("name"):
                asset["path"] = str(asset["name"])
        surface = resolve_surface(export_material)
        maps = surface["maps"]
        assets = {role: maps[role]["asset"] or {} for role in maps}
        uv = {role: resolve_map_uv(surface, role, "material") for role in maps}
        model = "legacy" if params.get("corona_model") == "legacy" else "physical"
        level = _material_number(params, "level", 1.0, 0.0, 1.0)
        roughness = _material_number(params, "roughness", 0.30, 0.0, 1.0)
        bump_amount = _material_number(params, "bump", 0.35, 0.0, 1.0)
        normal_strength = surface["normal_strength"]
        height_amount = surface["height_amount"]
        ior = _material_number(params, "ior", 1.52, 0.0, 3.0)
        refract = _material_number(params, "refract_amount", 0.0, 0.0, 1.0)
        opacity = _material_number(params, "opacity", 1.0, 0.0, 1.0)
        noise_target = str(params.get("noise_target", "refraction"))
        if noise_target not in {"refraction", "roughness", "ior", "displacement", "opacity", "none"}:
            noise_target = "refraction"

        if model == "physical":
            material_init = f"""
            local m_{idx} = CoronaPhysicalMtl name:\"{name_lit}\"
            m_{idx}.baseColor = color 255 255 255
            try ( m_{idx}.baseLevel = {level:.5f} ) catch ()
            try ( m_{idx}.baseRoughness = {roughness:.5f} ) catch ()
            try ( m_{idx}.baseIor = {ior:.5f}; m_{idx}.iorMode = 0 ) catch ()
            try ( m_{idx}.metalness = {_material_number(params, 'metalness', 0, 0, 1):.5f} ) catch ()
            try ( m_{idx}.thinShell = {'true' if params.get('thin_shell') else 'false'} ) catch ()
            try ( m_{idx}.baseAnisotropy = {_material_number(params, 'anisotropy', 0, 0, 1):.5f} ) catch ()
            try ( m_{idx}.baseAnisotropyRotation = {_material_number(params, 'aniso_rot', 0, 0, 360):.5f} ) catch ()
            try ( m_{idx}.translucencyFraction = {_material_number(params, 'translucency', 0, 0, 1):.5f} ) catch ()
            try ( m_{idx}.refractionAmount = {refract:.5f} ) catch ()
            try ( m_{idx}.refractionCaustics = {'true' if params.get('caustics') else 'false'} ) catch ()
            try ( m_{idx}.refractionDispersion = {_material_number(params, 'dispersion', 40, 10, 100):.5f} ) catch ()
            try ( m_{idx}.clearcoatAmount = {_material_number(params, 'clearcoat', 0, 0, 1):.5f} ) catch ()
            try ( m_{idx}.clearcoatRoughness = {_material_number(params, 'clearcoat_rough', 0.2, 0, 1):.5f} ) catch ()
            try ( m_{idx}.clearcoatIor = {_material_number(params, 'clearcoat_ior', 1.52, 1, 3):.5f} ) catch ()
            try ( m_{idx}.opacityLevel = {opacity:.5f} ) catch ()
            """
            base_attach = f"m_{idx}.baseTexmap = bmapBase_{idx}; m_{idx}.baseMapAmount = 100.0; m_{idx}.baseTexmapOn = true"
            bump_attach = f"m_{idx}.baseBumpTexmap = bumpNode_{idx}; m_{idx}.baseBumpMapAmount = {bump_amount:.5f}; m_{idx}.baseBumpTexmapOn = true"
        else:
            material_init = f"""
            local m_{idx} = CoronaLegacyMtl name:\"{name_lit}\"
            m_{idx}.colorDiffuse = color 255 255 255
            try ( m_{idx}.levelDiffuse = {level:.5f} ) catch ()
            try ( m_{idx}.reflectGlossiness = {1.0 - roughness:.5f} ) catch ()
            try ( m_{idx}.fresnelIor = {ior:.5f}; m_{idx}.ior = {ior:.5f} ) catch ()
            try ( m_{idx}.levelRefract = {refract:.5f}; m_{idx}.levelOpacity = {opacity:.5f} ) catch ()
            """
            base_attach = f"m_{idx}.texmapDiffuse = bmapBase_{idx}; m_{idx}.mapamountDiffuse = 100.0; m_{idx}.texmapOnDiffuse = true"
            bump_attach = f"m_{idx}.texmapBump = bumpNode_{idx}; m_{idx}.mapamountBump = {bump_amount:.5f}; m_{idx}.texmapOnBump = true"

        def map_block(role: str, variable: str, label: str, attach: str, is_base: bool = False) -> str:
            if not maps[role]["enabled"]:
                return ""
            filename_source = assets[role].get("name") or assets[role].get("path") or ""
            filename = _maxscript_literal(str(filename_source).replace("\\", "/").split("/")[-1])
            file_var = f"texFile_{role}_{idx}"
            ctor = "CoronaBitmap()" if is_base else "Bitmaptexture()"
            gamma = ""
            if maps[role]["color_space"] != "srgb" or role in {"height", "normal", "noise"}:
                gamma_value = 2.2 if maps[role]["color_space"] == "srgb" else 1.0
                gamma = f"ai4kSetBitmapInputGamma {variable} {file_var} {gamma_value:.1f} \"{name_lit} {role} gamma\""
            return f"""
            local {file_var} = scriptDir + \"{relative_tex_dir}\\\\{filename}\"
            if doesFileExist {file_var} do (
                local {variable} = {ctor}
                {variable}.filename = {file_var}
                {variable}.name = \"{name_lit}_{label}\"
                {_corona_uv_setup(variable, role, uv[role])}
                {gamma}
                {attach}
            )
            """

        base_block = map_block("base_color", f"bmapBase_{idx}", "BaseColor", base_attach, True)
        height_attach = f"bumpNode_{idx} = bmapBump_{idx}"
        height_block = map_block("height", f"bmapBump_{idx}", "Height", height_attach)
        normal_convention = maps["normal"].get("normal_convention") or "unknown"
        if normal_convention == "directx":
            flip_green = f"ai4kSetFirstVerifiedProperty coronaNormal_{idx} #(#flipGreen, #flipgreen, #flip_green) true \"{name_lit} normal convention\""
        elif normal_convention == "opengl":
            flip_green = f"ai4kSetFirstVerifiedProperty coronaNormal_{idx} #(#flipGreen, #flipgreen, #flip_green) false \"{name_lit} normal convention\""
        else:
            flip_green = f"format \"[i] Normal convention unknown for {name_lit}; Corona default retained.\\n\""
        if maps["normal"]["enabled"]:
            normal_attach = f"""
                local coronaNormal_{idx} = CoronaNormal()
                coronaNormal_{idx}.normalMap = bmapNormal_{idx}
                ai4kSetFirstVerifiedProperty coronaNormal_{idx} #(#strengthMult, #strength, #normalStrength, #normal_strength) {normal_strength:.6f} \"{name_lit} normal strength\"
                ai4kSetFirstVerifiedProperty coronaNormal_{idx} #(#addGammaToInput, #addGamma, #add_gamma) false \"{name_lit} normal input gamma\"
                {flip_green}
                if bmapBump_{idx} != undefined do (
                    coronaNormal_{idx}.additionalBump = bmapBump_{idx}
                    ai4kSetFirstVerifiedProperty coronaNormal_{idx} #(#additionalBumpAmount, #additionalBumpStrength, #bumpAmount, #bumpStrength) {height_amount:.6f} \"{name_lit} additional bump strength\"
                )
                bumpNode_{idx} = coronaNormal_{idx}
            """
        else:
            normal_attach = ""
        normal_block = map_block("normal", f"bmapNormal_{idx}", "Normal", normal_attach)

        noise_kind = str(assets["noise"].get("map_kind") or "scalar").lower()
        noise_map = f"bmapNoise_{idx}"
        noise_setup = ""
        if noise_kind == "normal" and noise_target in {"refraction", "roughness", "ior", "displacement", "opacity"}:
            noise_map = f"scalarNoise_{idx}"
            noise_setup = f"""
                local scalarNoise_{idx} = bmapNoise_{idx}
                try (
                    local monoNoise_{idx} = CoronaColorCorrect()
                    monoNoise_{idx}.inputTexmap = bmapNoise_{idx}
                    monoNoise_{idx}.saturation = -1.0
                    scalarNoise_{idx} = monoNoise_{idx}
                ) catch (format \"[!] Noise luminance conversion failed for {name_lit}.\\n\")
            """
        if model == "physical":
            slots = {
                "refraction": ("refractionAmountTexmap", "refractionAmountTexmapOn"),
                "roughness": ("baseRoughnessTexmap", "baseRoughnessTexmapOn"),
                "ior": ("baseIorTexmap", "baseIorTexmapOn"),
                "displacement": ("displacementTexmap", "displacementTexmapOn"),
                "opacity": ("opacityTexmap", "opacityTexmapOn"),
            }
            slot, enabled = slots.get(noise_target, ("", ""))
            noise_attach = f"try ( m_{idx}.{slot} = {noise_map}; m_{idx}.{enabled} = true ) catch (format \"[!] Noise target {noise_target} unsupported: %\\n\" (getCurrentException()))" if slot else ""
        elif noise_target == "roughness":
            invert = f"try ( bmapNoise_{idx}.output.invert = true ) catch ()" if noise_kind == "scalar" else ""
            noise_attach = f"{invert}; try ( m_{idx}.texmapReflectGlossiness = {noise_map}; m_{idx}.mapamountReflectGlossiness = 100.0; m_{idx}.texmapOnReflectGlossiness = true ) catch ()"
        elif noise_target == "refraction":
            noise_attach = f"""
                local noiseConnected_{idx} = false
                if isProperty m_{idx} #texmapRefractLevel do try ( m_{idx}.texmapRefractLevel = {noise_map}; m_{idx}.mapamountRefractLevel = 100.0; m_{idx}.texmapOnRefractLevel = true; noiseConnected_{idx} = true ) catch ()
                if (not noiseConnected_{idx}) and isProperty m_{idx} #refractionLevelTexmap do try ( m_{idx}.refractionLevelTexmap = {noise_map}; m_{idx}.refractionLevelMapAmount = 100.0; m_{idx}.refractionLevelTexmapOn = true; noiseConnected_{idx} = true ) catch ()
                if not noiseConnected_{idx} do format \"[!] No Legacy refraction-level map slot on {name_lit}.\\n\"
            """
        elif noise_target == "ior":
            noise_attach = f"try ( m_{idx}.texmapFresnelIor = {noise_map}; m_{idx}.texmapOnFresnelIor = true ) catch ()"
        elif noise_target == "opacity":
            noise_attach = f"try ( m_{idx}.texmapOpacity = {noise_map}; m_{idx}.texmapOnOpacity = true ) catch ()"
        else:
            noise_attach = f"format \"[i] Noise target {noise_target} not connected for {name_lit}.\\n\""
        noise_block = map_block("noise", f"bmapNoise_{idx}", "Noise", noise_setup + noise_attach)

        mat_blocks.append(f"""
        -- Material {idx + 1}/{len(materials_data)}: {name_lit} ({model})
        try (
            {material_init}
            local bmapBump_{idx} = undefined
            local bumpNode_{idx} = undefined
            {base_block}
            {height_block}
            {normal_block}
            if bumpNode_{idx} != undefined do ({bump_attach})
            {noise_block}
            append matLib m_{idx}
            append createdMats m_{idx}
        ) catch (format \"[!] Material creation failed for {name_lit}: %\\n\" (getCurrentException()))
        """)

    physical_count = sum(1 for item in materials_data if (item.get("params") or {}).get("corona_model") != "legacy")
    legacy_count = len(materials_data) - physical_count
    code = "\n".join(mat_blocks)
    return f"""-- Corona material library generated by AI 4K Studio
(
    clearListener()
    local scriptFile = getSourceFileName()
    local scriptDir = if scriptFile != undefined and scriptFile != \"\" then (getFilenamePath scriptFile) else maxFilePath
    if scriptDir == \"\" do scriptDir = (sysInfo.tempdir + \"\\\\\")
    {_corona_preflight_helpers()}
    if ((CoronaPhysicalMtl == undefined) and (CoronaLegacyMtl == undefined)) then (
        messageBox \"Corona materials are unavailable.\" title:\"Corona Exporter\" beep:true
    ) else (
        local matLib = materialLibrary()
        local createdMats = #()
        {code}
        local matLibFile = scriptDir + \"Thu_Vien_Corona_AI4K.mat\"
        try ( saveTempMaterialLibrary matLib matLibFile ) catch (format \"[!] Could not save Corona library: %\\n\" (getCurrentException()))
        try (
            sme.Open()
            local viewIndex = sme.GetViewByName \"AI4K_Corona_Library\"
            if viewIndex == 0 then viewIndex = sme.CreateView \"AI4K_Corona_Library\"
            local smeView = sme.GetView viewIndex
            for i = 1 to createdMats.count do try (smeView.CreateNode createdMats[i] [mod (i - 1) 6 * 420, floor ((i - 1) / 6.0) * 380]) catch ()
        ) catch (format \"[!] Could not arrange SME nodes: %\\n\" (getCurrentException()))
        messageBox ((createdMats.count as string) + \" Corona materials created.\") title:\"AI 4K Studio — Corona Library\" beep:false
    )
)
"""

def generate_vray_master_maxscript(materials_data: List[Dict[str, Any]], relative_tex_dir: str = "textures") -> str:
    """Sinh mã MAXScript Master tạo thư viện native VRayMtl cho 3ds Max"""
    mat_code_blocks = []
    node_draw_blocks = []

    for idx, mat in enumerate(materials_data):
        m_name = sanitize_material_name(mat.get("custom_name") or f"{mat['id']}-bitmap-vray")
        params = mat.get("params") if isinstance(mat.get("params"), dict) else {}
        level = _material_number(params, "level", 1.0, 0.0, 1.0)
        roughness = _material_number(params, "roughness", 0.30, 0.0, 1.0)
        bump_val = _material_number(params, "bump", 0.35, 0.0, 1.0)
        ior = _material_number(params, "ior", 1.52, 0.0, 3.0)
        metalness = _material_number(params, "metalness", 0.0, 0.0, 1.0)
        refract_amount = _material_number(params, "refract_amount", 0.0, 0.0, 1.0)
        opacity_val = _material_number(params, "opacity", 1.0, 0.0, 1.0)
        texture_scale = _material_number(params, "texture_scale", 1.0, 1.0, 3.0)
        map_repeat = 1.0 / texture_scale
        noise_target = str(params.get("noise_target", "refraction"))
        if noise_target not in {"refraction", "roughness", "ior", "displacement", "opacity", "none"}:
            noise_target = "refraction"

        base_tex = mat.get("base_color", {}).get("name", "")
        bump_tex = mat.get("bump", {}).get("name", "")
        normal_tex = mat.get("normal", {}).get("name", "")
        bump_kind = "normal" if mat.get("bump", {}).get("map_kind") == "normal" else "height"
        noise_tex = mat.get("noise", {}).get("name", "")

        vray_noise_routes = {
            "refraction": "#(#texmap_refract, #texmap_refract_on)",
            "roughness": "#(#texmap_reflect_glossiness, #texmap_reflect_glossiness_on)",
            "ior": "#(#texmap_fresnel_ior, #texmap_fresnel_ior_on)",
            "opacity": "#(#texmap_opacity, #texmap_opacity_on)",
        }
        if noise_target in vray_noise_routes:
            noise_preparation = (
                f"try ( bmapNoise_{idx}.output.invert = true ) catch (format \"[!] Không đảo được Noise thành glossiness cho {m_name}: %\\n\" (getCurrentException()))"
                if noise_target == "roughness" else ""
            )
            noise_attach = f"""
                {noise_preparation}
                local noiseRoute_{idx} = {vray_noise_routes[noise_target]}
                local noiseConnected_{idx} = false
                if isProperty m_{idx} noiseRoute_{idx}[1] do try (
                    setProperty m_{idx} noiseRoute_{idx}[1] bmapNoise_{idx}
                    if isProperty m_{idx} noiseRoute_{idx}[2] do setProperty m_{idx} noiseRoute_{idx}[2] true
                    noiseConnected_{idx} = true
                ) catch ()
                if noiseConnected_{idx} then
                    format "[i] Noise của {m_name} đã nối vào {noise_target}.\\n"
                else
                    format "[!] V-Ray hiện tại không hỗ trợ Noise → {noise_target} cho {m_name}; map được giữ trong thư mục textures.\\n"
            """
        elif noise_target == "none":
            noise_attach = f"format \"[i] Noise của {m_name} không được nối theo lựa chọn người dùng.\\n\""
        else:
            noise_attach = f"format \"[!] V-Ray không có cổng material tương đương đã xác nhận cho Noise → {noise_target} của {m_name}; map được giữ trong thư mục textures.\\n\""

        block = f"""
        -- --- [Vật liệu {idx+1}/{len(materials_data)}]: {m_name} ---
        try (
            local m_{idx} = VRayMtl name:"{m_name}"
            m_{idx}.diffuse = color (255.0 * {level:.6f}) (255.0 * {level:.6f}) (255.0 * {level:.6f})
            local reflectSet_{idx} = false
            for prop in #(#reflect, #reflection) while not reflectSet_{idx} do if isProperty m_{idx} prop do try (setProperty m_{idx} prop (color 255 255 255); reflectSet_{idx} = true) catch ()
            local fresnelSet_{idx} = false
            for prop in #(#fresnel, #reflection_fresnel) while not fresnelSet_{idx} do if isProperty m_{idx} prop do try (setProperty m_{idx} prop true; fresnelSet_{idx} = true) catch ()
            local iorSet_{idx} = false
            for prop in #(#fresnel_ior, #reflection_ior) while not iorSet_{idx} do if isProperty m_{idx} prop do try (setProperty m_{idx} prop {ior}; iorSet_{idx} = true) catch ()
            local glossSet_{idx} = false
            for prop in #(#reflect_glossiness, #reflection_glossiness) while not glossSet_{idx} do if isProperty m_{idx} prop do try (setProperty m_{idx} prop {1.0 - roughness:.6f}; glossSet_{idx} = true) catch ()
            local metalnessSet_{idx} = false
            for prop in #(#metalness) while not metalnessSet_{idx} do if isProperty m_{idx} prop do try (setProperty m_{idx} prop {metalness:.6f}; metalnessSet_{idx} = true) catch ()
            local refractSet_{idx} = false
            for prop in #(#refract, #refraction) while not refractSet_{idx} do if isProperty m_{idx} prop do try (setProperty m_{idx} prop (color (255.0 * {refract_amount:.6f}) (255.0 * {refract_amount:.6f}) (255.0 * {refract_amount:.6f})); refractSet_{idx} = true) catch ()
            local opacitySet_{idx} = false
            for prop in #(#opacity, #opacity_color) while not opacitySet_{idx} do if isProperty m_{idx} prop do try (setProperty m_{idx} prop (color (255.0 * {opacity_val:.6f}) (255.0 * {opacity_val:.6f}) (255.0 * {opacity_val:.6f})); opacitySet_{idx} = true) catch ()
            if not reflectSet_{idx} do format "[!] V-Ray {m_name}: không tìm thấy cổng Reflection color.\\n"
            if not fresnelSet_{idx} do format "[!] V-Ray {m_name}: không tìm thấy cổng Fresnel.\\n"
            if not iorSet_{idx} do format "[!] V-Ray {m_name}: không tìm thấy cổng Fresnel IOR.\\n"
            if not glossSet_{idx} do format "[!] V-Ray {m_name}: không tìm thấy cổng Reflection Glossiness.\\n"
            if not metalnessSet_{idx} do format "[!] V-Ray {m_name}: không tìm thấy cổng Metalness.\\n"
            if not refractSet_{idx} do format "[!] V-Ray {m_name}: không tìm thấy cổng Refraction amount.\\n"
            if not opacitySet_{idx} do format "[!] V-Ray {m_name}: không tìm thấy cổng Opacity.\\n"

            local texBaseFile_{idx} = scriptDir + "{relative_tex_dir}\\\\{base_tex}"
            if (doesFileExist texBaseFile_{idx}) do (
                local bmapBase_{idx} = Bitmaptexture fileName:texBaseFile_{idx}
                bmapBase_{idx}.name = "{m_name}_Diffuse"
                try ( bmapBase_{idx}.coords.U_Tiling = {map_repeat:.6f}; bmapBase_{idx}.coords.V_Tiling = {map_repeat:.6f} ) catch ()
                local diffuseMapSet_{idx} = false
                for prop in #(#texmap_diffuse, #diffuse_texmap) while not diffuseMapSet_{idx} do if isProperty m_{idx} prop do try (setProperty m_{idx} prop bmapBase_{idx}; diffuseMapSet_{idx} = true) catch ()
                if isProperty m_{idx} #texmap_diffuse_on do try (m_{idx}.texmap_diffuse_on = diffuseMapSet_{idx}) catch ()
                if not diffuseMapSet_{idx} do format "[!] V-Ray {m_name}: không nối được Diffuse map; giữ map trong textures.\\n"
            )

            local texBumpFile_{idx} = scriptDir + "{relative_tex_dir}\\\\{bump_tex}"
            local bmapBump_{idx} = undefined
            local bumpSlot_{idx} = undefined
            local bumpNode_{idx} = undefined
            if (doesFileExist texBumpFile_{idx}) do (
                bmapBump_{idx} = Bitmaptexture fileName:texBumpFile_{idx}
                bmapBump_{idx}.name = "{m_name}_Bump"
                try ( bmapBump_{idx}.coords.U_Tiling = {map_repeat:.6f}; bmapBump_{idx}.coords.V_Tiling = {map_repeat:.6f} ) catch ()
                bumpSlot_{idx} = bmapBump_{idx}
                if ("{bump_kind}" == "normal") do (
                    try (
                        local vrayNormal_{idx} = VRayNormalMap()
                        vrayNormal_{idx}.normal_map = bmapBump_{idx}
                        bumpSlot_{idx} = vrayNormal_{idx}
                    ) catch (format "[!] Không tạo được VRayNormalMap cho {m_name}; nối bitmap trực tiếp.\\n")
                )
            )

            local texNormalFile_{idx} = scriptDir + "{relative_tex_dir}\\\\{normal_tex}"
            if (doesFileExist texNormalFile_{idx}) do (
                local bmapNormal_{idx} = Bitmaptexture fileName:texNormalFile_{idx}
                bmapNormal_{idx}.name = "{m_name}_Normal"
                try ( bmapNormal_{idx}.coords.U_Tiling = {map_repeat:.6f}; bmapNormal_{idx}.coords.V_Tiling = {map_repeat:.6f} ) catch ()
                try (
                    local vrayNormal_{idx} = VRayNormalMap()
                    vrayNormal_{idx}.normal_map = bmapNormal_{idx}
                    if bmapBump_{idx} != undefined do try ( vrayNormal_{idx}.bump_map = bmapBump_{idx} ) catch ()
                    bumpSlot_{idx} = vrayNormal_{idx}
                ) catch (format "[!] Không tạo được VRayNormalMap cho {m_name}; giữ bump map hiện có.\\n")
            )
            if bumpSlot_{idx} != undefined do (
                local bumpMapSet_{idx} = false
                for prop in #(#bump_tex, #texmap_bump) while not bumpMapSet_{idx} do if isProperty m_{idx} prop do try (setProperty m_{idx} prop bumpSlot_{idx}; bumpMapSet_{idx} = true) catch ()
                local bumpAmountSet_{idx} = false
                for prop in #(#bump_amount, #texmap_bump_multiplier) while not bumpAmountSet_{idx} do if isProperty m_{idx} prop do try (setProperty m_{idx} prop {bump_val:.6f}; bumpAmountSet_{idx} = true) catch ()
                if isProperty m_{idx} #texmap_bump_on do try (m_{idx}.texmap_bump_on = bumpMapSet_{idx}) catch ()
                if not bumpMapSet_{idx} do format "[!] V-Ray {m_name}: không có Bump map slot.\\n"
                if not bumpAmountSet_{idx} do format "[!] V-Ray {m_name}: không có Bump amount slot.\\n"
            )

            local texNoiseFile_{idx} = scriptDir + "{relative_tex_dir}\\\\{noise_tex}"
            if (doesFileExist texNoiseFile_{idx}) do (
                local bmapNoise_{idx} = Bitmaptexture fileName:texNoiseFile_{idx}
                bmapNoise_{idx}.name = "{m_name}_NoiseMap"
                try ( bmapNoise_{idx}.coords.U_Tiling = {map_repeat:.6f}; bmapNoise_{idx}.coords.V_Tiling = {map_repeat:.6f} ) catch ()
                {noise_attach}
            )

            append matLib m_{idx}
            append createdMats m_{idx}
        ) catch (
            format "[!] Lỗi khởi tạo V-Ray {m_name}: %\\n" (getCurrentException())
        )
        """
        mat_code_blocks.append(block)

    node_draw_blocks.append("""
        for i = 1 to createdMats.count do (
            try (
                local column = mod (i - 1) 6
                local row = floor ((i - 1) / 6.0)
                smeView.CreateNode createdMats[i] [column * 420, row * 380]
            ) catch ()
        )
    """)

    all_mat_code = "\n".join(mat_code_blocks)
    all_nodes_code = "\n".join(node_draw_blocks)

    ms_content = f"""-- ==============================================================================
-- TỰ ĐỘNG TẠO TOÀN BỘ THƯ VIỆN VẬT LIỆU V-RAY (VRayMtl) CHO 3DS MAX
-- Được tạo bởi: AI 4K Studio — 3D Material Studio
-- Số lượng vật liệu: {len(materials_data)}
-- ==============================================================================

(
    clearListener()
    format "---------------------------------------------------------\\n"
    format ">>> ĐANG KHỞI TẠO THƯ VIỆN V-RAY VỚI {len(materials_data)} VẬT LIỆU...\\n"

    local scriptFile = getSourceFileName()
    local scriptDir = ""
    if scriptFile != undefined and scriptFile != "" then (
        scriptDir = getFilenamePath scriptFile
    ) else (
        scriptDir = maxFilePath
        if scriptDir == "" do scriptDir = (sysInfo.tempdir + "\\\\")
    )

    if (VRayMtl == undefined) then (
        messageBox ("LỖI: 3ds Max chưa cài đặt Chaos V-Ray!\\n\\n" + \\
                    "Vui lòng cài đặt plugin Chaos V-Ray rồi thử lại.") \\
                    title:"Lỗi V-Ray Exporter" beep:true
    ) else (
        local matLib = materialLibrary()
        local createdMats = #()

        {all_mat_code}

        local matLibFile = scriptDir + "Thu_Vien_VRay_AI4K.mat"
        try (
            saveTempMaterialLibrary matLib matLibFile
            format ">>> [THÀNH CÔNG] ĐÃ LƯU THƯ VIỆN V-RAY .MAT: %\\n" matLibFile
        ) catch ()

        if (meditMaterials != undefined) do (
            local maxSlots = amin createdMats.count meditMaterials.count
            for i = 1 to maxSlots do (
                meditMaterials[i] = createdMats[i]
            )
        )

        try (
            sme.Open()
            local viewName = "AI4K_VRay_Library"
            local viewIndex = sme.GetViewByName viewName
            if (viewIndex == 0) then (
                viewIndex = sme.CreateView viewName
            )
            local smeView = sme.GetView viewIndex
            {all_nodes_code}
        ) catch ()

        messageBox ("ĐÃ NẠP THÀNH CÔNG THƯ VIỆN " + (createdMats.count as string) + " VẬT LIỆU V-RAY!\\n\\n" + \\
                    "• Đã lưu file thư viện: " + matLibFile) title:"V-Ray Library Ready" beep:false
    )
)
"""
    return ms_content

# ==============================================================================
# BỘ XUẤT SKETCHUP FALLBACK; CHƯA SINH V-RAY VRMAT CHƯA CÓ SCHEMA ĐÃ XÁC MINH
# ==============================================================================

def generate_sketchup_ruby_script(materials_data: List[Dict[str, Any]], relative_tex_dir: str = "textures") -> str:
    """
    Sinh script Ruby cho SketchUp (chạy trong Ruby Console hoặc load extension):
    - Tự động nạp toàn bộ danh sách vật liệu vào bảng Materials trong SketchUp active model.
    - Gán texture chuẩn và gán tên '{id}-render-sketchup'.
    """
    rb_lines = [
        "# ==============================================================================",
        "# SCRIPT TỰ ĐỘNG TẠO VẬT LIỆU CHO SKETCHUP (HỖ TRỢ V-RAY FOR SKETCHUP)",
        "# Được tạo bởi: AI 4K Studio — 3D Material Studio",
        f"# Số lượng vật liệu: {len(materials_data)}",
        "# Cách dùng: Mở SketchUp -> Menu Extensions -> Developer -> Ruby Console",
        "#           Gõ: load 'đường_dẫn_file_này.rb' và Enter!",
        "# ==============================================================================",
        "model = Sketchup.active_model",
        "materials = model.materials",
        "current_dir = File.dirname(__FILE__)",
        "created_count = 0",
        ""
    ]

    for idx, mat in enumerate(materials_data):
        m_name = sanitize_material_name(str(mat.get("custom_name") or mat.get("display_code") or mat.get("id") or "Material"))
        params = mat.get("params", {})
        texture_scale = _material_number(params, "texture_scale", 1.0, 1.0, 3.0)
        texture_width_mm = 1200.0 * texture_scale
        texture_height_mm = 2400.0 * texture_scale
        base_color = mat.get("base_color") if isinstance(mat.get("base_color"), dict) else {}
        base_tex = str(base_color.get("name") or "")
        rb_lines.extend([
            f"# Material {idx+1}: {m_name}",
            f"begin",
            f"  mat = materials[{_ruby_string_literal(m_name)}] || materials.add({_ruby_string_literal(m_name)})",
            f"  tex_path = File.join(current_dir, {_ruby_string_literal(relative_tex_dir)}, {_ruby_string_literal(base_tex)})",
            f"  if File.exist?(tex_path)",
            f"    mat.texture = tex_path",
            f"    # Texture scale {texture_scale:.1f}x làm vân lớn tương ứng; kích thước map cơ sở là 1200mm x 2400mm.",
            f"    mat.texture.size = [{texture_width_mm:.0f}.mm, {texture_height_mm:.0f}.mm] if mat.texture",
            f"    created_count += 1",
            f"  end",
            f"rescue => e",
            f"  puts \"Loi nap material {m_name}: #{{e.message}}\"",
            f"end",
            ""
        ])

    rb_lines.append("""
UI.messagebox("ĐÃ NẠP THÀNH CÔNG " + created_count.to_s + " VẬT LIỆU VÀO SKETCHUP!\\n\\nKiểm tra trong bảng Vật Liệu (Materials / In Model).")
puts ">>> AI 4K Studio: Hoan tat nap " + created_count.to_s + " vat lieu vao SketchUp!"
""")
    return "\n".join(rb_lines)

# ==============================================================================
# BỘ XUẤT CHO D5 RENDER (.d5mat & Texture Naming PBR)
# ==============================================================================

def generate_d5_material_manifest(
    mat: Dict[str, Any],
    relative_tex_dir: str = "textures",
    baked_result: Optional[Dict[str, Any]] = None,
) -> str:
    """Describe a D5 PBR texture batch and the values that still need manual entry."""
    params = mat.get("params") if isinstance(mat.get("params"), dict) else {}
    material_id = sanitize_material_name(str(mat.get("display_code") or mat.get("id") or "Material"))
    material_name = sanitize_material_name(str(mat.get("custom_name") or material_id))
    target = str(params.get("noise_target", "refraction"))
    if target not in {"refraction", "roughness", "ior", "displacement", "opacity", "none"}:
        target = "refraction"
    scale = _material_number(params, "texture_scale", 1.0, 1.0, 3.0)
    texture_dir = relative_tex_dir.replace("\\", "/").rstrip("/")

    def map_path(slot: str) -> Optional[str]:
        slot_data = mat.get(slot)
        name = slot_data.get("name") if isinstance(slot_data, dict) else None
        if not name:
            return None
        return f"{texture_dir}/{name}"

    baked_names = {}
    if isinstance(baked_result, dict) and isinstance(baked_result.get("maps"), dict):
        for slot, raw_path in baked_result["maps"].items():
            try:
                name = Path(str(raw_path)).name
            except (TypeError, ValueError):
                continue
            if name:
                baked_names[slot] = f"{texture_dir}/{name}"

    noise_path = map_path("noise")
    noise_slot_by_target = {
        "roughness": "roughness",
        "opacity": "opacity",
        "displacement": "height",
    }
    noise_d5_slot = noise_slot_by_target.get(target)
    maps = {
        "base_color": baked_names.get("base_color") or map_path("base_color"),
        "normal": baked_names.get("normal") or map_path("normal"),
        "bump": baked_names.get("bump") or map_path("bump"),
        "alternate_normal": baked_names.get("alternate_normal"),
        "roughness": baked_names.get("roughness") or (noise_path if target == "roughness" else None),
        "opacity": baked_names.get("opacity") or (noise_path if target == "opacity" else None),
        "height": baked_names.get("height") or (noise_path if target == "displacement" else None),
        "unmapped_noise": (baked_names.get("noise_source") or noise_path) if noise_path and target != "none" and noise_d5_slot is None else None,
    }
    warnings = [
        "D5 uses a metallic/roughness PBR workflow; this manifest is guidance, not a native D5 material file.",
        "The D5 texture batch importer does not apply manifest scalar settings or UV stretch; set them in D5 after import.",
        "The Corona/V-Ray IOR and refraction controls are not transferred as D5 native settings.",
    ]
    if maps["normal"] and maps["bump"]:
        warnings.append("D5 exposes one normal channel in its PBR import workflow; normal and height bump are packaged separately and need manual combination or assignment.")
    if maps["alternate_normal"]:
        warnings.append("Two normal maps are present; the extra map is retained outside the automatic import naming convention and must be selected manually.")
    if maps["normal"]:
        warnings.append("D5 expects DirectX normal-map convention; the source convention is unknown, so the normal map is preserved without channel flipping.")
    if noise_path and target not in noise_slot_by_target and target != "none":
        warnings.append(f"Noise → {target} is preserved as an unassigned _noise texture because D5 batch import has no matching PBR slot.")
    if isinstance(baked_result, dict) and "combine_bump_and_normal" in baked_result.get("unresolved_parameters", []):
        warnings.append("Bump height and normal map remain separate; combine or assign them manually because this export does not synthesize a normal map.")

    manifest = {
        "format": "Upgrade4K.PBRMaterialManifest",
        "schema_version": 1,
        "target": "D5 Render",
        "material": {"id": material_id, "name": material_name},
        "import": {
            "method": "batch_import_pbr_textures",
            "native_material_file": False,
            "texture_directory": relative_tex_dir,
            "workflow": "metallic_roughness",
        },
        "maps": maps,
        "bake": {
            "source_maps_preserved": bool((baked_result or {}).get("source_maps_preserved", True)),
            "operations": list((baked_result or {}).get("baked_operations", [])),
            "unresolved_parameters": list((baked_result or {}).get("unresolved_parameters", [])),
        },
        "settings": {
            "level": 1.0 if baked_names.get("base_color") else _material_number(params, "level", 1.0, 0.0, 1.0),
            "source_level": _material_number(params, "level", 1.0, 0.0, 1.0),
            "roughness": 1.0 if baked_names.get("roughness") else _material_number(params, "roughness", 0.30, 0.0, 1.0),
            "source_roughness": _material_number(params, "roughness", 0.30, 0.0, 1.0),
            "metalness": _material_number(params, "metalness", 0.0, 0.0, 1.0),
            "bump_amount": _material_number(params, "bump", 0.35, 0.0, 1.0),
            "opacity": 1.0 if baked_names.get("opacity") else _material_number(params, "opacity", 1.0, 0.0, 1.0),
            "source_opacity": _material_number(params, "opacity", 1.0, 0.0, 1.0),
            "ior": _material_number(params, "ior", 1.52, 0.0, 3.0),
            "refraction_amount": _material_number(params, "refract_amount", 0.0, 0.0, 1.0),
            "texture_scale": scale,
            "uv_stretch": [round(1.0 / scale, 6), round(1.0 / scale, 6)],
            "noise_target": target,
        },
        "warnings": warnings,
    }
    return json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False)

# ==============================================================================
# HÀM ĐÓNG GÓI XUẤT HÀNG LOẠT (MASTER BATCH BUILDER)
# ==============================================================================

def build_master_batch_package_on_disk(
    materials_data: List[Dict[str, Any]],
    target_renderers: Dict[str, bool],  # {"corona": True, "vray_3dsmax": False, "sketchup": False, "d5": False}
    target_dir: Path,
    package_name_prefix: str = "Thu_Vien_Vat_Lieu"
) -> Dict[str, Any]:
    """
    Tạo gói thư mục Master trên ổ đĩa chứa toàn bộ vật liệu và scripts:
    Chỉ sinh các file theo đúng checkbox mà người dùng đã tích!
    """
    pkg_id = uuid.uuid4().hex[:6]
    pkg_dir = target_dir / f"{package_name_prefix}_{pkg_id}"
    pkg_dir.mkdir(parents=True, exist_ok=True)

    tex_dir = pkg_dir / "textures"
    tex_dir.mkdir(exist_ok=True)

    # Preserve every material/map assignment and avoid basename collisions across source folders.
    copied_tex_files = set()
    packaged_materials = []
    for index, source_material in enumerate(materials_data):
        packaged_material = copy.deepcopy(source_material)
        safe_id = sanitize_material_name(str(source_material.get("id") or f"material-{index + 1}"))
        safe_name = sanitize_material_name(str(source_material.get("custom_name") or safe_id))
        params = packaged_material.get("params") if isinstance(packaged_material.get("params"), dict) else {}
        noise_target = str(params.get("noise_target", "refraction"))
        noise_suffix = {
            "roughness": "roughness",
            "opacity": "opacity",
            "displacement": "height",
        }.get(noise_target, "noise")
        suffixes = {
            "base_color": "basecolor",
            "bump": "bump",
            "normal": "normal",
            "noise": noise_suffix,
        }
        for slot, suffix in suffixes.items():
            map_data = packaged_material.get(slot)
            if not isinstance(map_data, dict):
                packaged_material[slot] = {}
                continue
            raw_path = map_data.get("path")
            if not raw_path:
                continue
            try:
                source_path = Path(str(raw_path)).expanduser().resolve(strict=True)
            except (OSError, RuntimeError) as exc:
                raise ValueError(f"Không tìm thấy map {slot} của vật liệu {safe_id}.") from exc
            if not source_path.is_file() or source_path.suffix.lower() not in SUPPORTED_IMAGE_EXTS:
                raise ValueError(f"Map {slot} của vật liệu {safe_id} không phải file ảnh hỗ trợ.")
            map_is_normal_bump = slot == "bump" and str(map_data.get("map_kind") or "height") == "normal"
            has_explicit_normal = bool((packaged_material.get("normal") or {}).get("path"))
            output_suffix = "normal_alt" if map_is_normal_bump and has_explicit_normal else "normal" if map_is_normal_bump else suffix
            filename = f"{safe_id}-{index + 1:03d}_{safe_name}_{output_suffix}{source_path.suffix.lower()}"
            destination = tex_dir / filename
            shutil.copy2(source_path, destination)
            copied_tex_files.add(filename)
            map_data["name"] = filename
            map_data["path"] = str(destination.resolve())
        packaged_materials.append(packaged_material)

    materials_data = packaged_materials

    created_scripts = []
    baked_results_by_index: Dict[int, Dict[str, Any]] = {}

    # 2. Xuất cho 3ds Max Corona nếu được chọn
    if target_renderers.get("corona"):
        corona_ms = pkg_dir / "KEO_VAO_3DSMAX_CORONA.ms"
        corona_ms.write_text(generate_corona_master_maxscript(materials_data, "textures"), encoding="utf-8")
        created_scripts.append("KEO_VAO_3DSMAX_CORONA.ms")

    # 3. Xuất cho 3ds Max V-Ray nếu được chọn
    if target_renderers.get("vray_3dsmax"):
        vray_ms = pkg_dir / "KEO_VAO_3DSMAX_VRAY.ms"
        vray_ms.write_text(generate_vray_master_maxscript(materials_data, "textures"), encoding="utf-8")
        created_scripts.append("KEO_VAO_3DSMAX_VRAY.ms")

    # 4. Xuất cho SketchUp V-Ray nếu được chọn
    if target_renderers.get("sketchup"):
        su_rb = pkg_dir / "KEO_VAO_SKETCHUP.rb"
        su_rb.write_text(generate_sketchup_ruby_script(materials_data, "textures"), encoding="utf-8")
        created_scripts.append("KEO_VAO_SKETCHUP.rb")

    # 5. Xuất cho D5 Render nếu được chọn
    if target_renderers.get("d5"):
        d5_dir = pkg_dir / "d5_render_materials"
        d5_dir.mkdir(exist_ok=True)
        for index, mat in enumerate(materials_data):
            m_name = sanitize_material_name(str(mat.get("display_code") or mat.get("id") or "Material"))
            baked_result = bake_material_maps(mat, {"target": "d5_pbr", "max_edge": 8192, "asset_prefix": f"{index + 1:03d}"}, tex_dir)
            baked_results_by_index[index] = baked_result
            manifest_file = d5_dir / f"{m_name}-{index + 1:03d}-render-d5.material.json"
            manifest_file.write_text(generate_d5_material_manifest(mat, "../textures", baked_result), encoding="utf-8")
        created_scripts.append("d5_render_materials/*.material.json (guide only)")

    if target_renderers.get("corona") or target_renderers.get("vray_3dsmax"):
        validation_dir = pkg_dir / "host_validation"
        validation_dir.mkdir(exist_ok=True)
        roundtrip_harness = BASE_DIR / "tools" / "host_validation" / "material_roundtrip.ms"
        if roundtrip_harness.is_file():
            shutil.copy2(roundtrip_harness, validation_dir / roundtrip_harness.name)
            created_scripts.append("host_validation/material_roundtrip.ms")
    if target_renderers.get("sketchup"):
        validation_dir = pkg_dir / "host_validation"
        validation_dir.mkdir(exist_ok=True)
        sketchup_harness = BASE_DIR / "tools" / "host_validation" / "sketchup_import_check.rb"
        if sketchup_harness.is_file():
            shutil.copy2(sketchup_harness, validation_dir / sketchup_harness.name)
            created_scripts.append("host_validation/sketchup_import_check.rb")

    enabled_targets = [name for name, enabled in target_renderers.items() if enabled and name in {"corona", "vray_3dsmax", "sketchup", "d5"}]
    conversion_reports = []
    target_aliases = {"sketchup": "sketchup_vray"}
    for index, material in enumerate(materials_data):
        for target_name in enabled_targets:
            profile = ("legacy" if (material.get("params") or {}).get("corona_model") == "legacy" else "physical") if target_name == "corona" else None
            report = convert_material(material, target_aliases.get(target_name, target_name), profile)
            if target_name == "d5":
                bake_result = baked_results_by_index[index]
                report["baked_assets"] = {key: Path(value).name for key, value in bake_result["maps"].items()}
                report["baked_operations"] = bake_result["baked_operations"]
                report["unresolved_parameters"] = bake_result["unresolved_parameters"]
            report["material_index"] = index + 1
            conversion_reports.append(report)
    conversion_summary = {key: sum(report["counts"][key] for report in conversion_reports)
                          for key in ("direct", "approximate", "baked", "unsupported")}

    report_dir = pkg_dir / "conversion_reports"
    report_dir.mkdir(exist_ok=True)
    report_json = {
        "schema_version": 1,
        "verification_note": "Generated package mappings; target host import/render was not run by this exporter.",
        "reports": conversion_reports,
    }
    (report_dir / "conversion_report.json").write_text(
        json.dumps(report_json, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8"
    )
    summary_lines = [
        "BAO CAO QUY DOI THAM SO VAT LIEU",
        "Generated package mapping only; target host import/render has not been validated.",
        "",
    ]
    for report in conversion_reports:
        counts = report["counts"]
        summary_lines.append(
            f"{report['material']['name']} -> {report['target']} ({report['profile']}): "
            f"direct {counts['direct']}, approximate {counts['approximate']}, "
            f"baked {counts['baked']}, unsupported {counts['unsupported']}"
        )
        for warning in report["warnings"]:
            summary_lines.append(f"  - {warning}")
    (report_dir / "conversion_report.txt").write_text("\n".join(summary_lines) + "\n", encoding="utf-8")

    # 6. Ghi file README hướng dẫn sử dụng tiếng Việt
    readme_path = pkg_dir / "README_HUONG_DAN.txt"
    example_material_id = sanitize_material_name(str((materials_data[0].get("display_code") or materials_data[0].get("id") if materials_data else None) or "Material"))
    readme_text = f"""================================================================================
GÓI THƯ VIỆN VẬT LIỆU 3D ĐA PHẦN MỀM (3DS MAX / SKETCHUP / D5 RENDER)
Được tạo tự động bởi: AI 4K Studio — 3D Material Studio
Tổng số vật liệu: {len(materials_data)}
================================================================================

1. DÙNG CHO 3DS MAX (CORONA):
   - Mở 3ds Max.
   - Kéo và thả file "KEO_VAO_3DSMAX_CORONA.ms" vào khung nhìn 3ds Max.
   - Script được tạo để:
     + Tạo CoronaPhysicalMtl hoặc CoronaLegacyMtl theo lựa chọn lưu trên từng vật liệu
       (ví dụ {example_material_id}-render-3dsmax).
     + Tự động lưu thư viện native "Thu_Vien_Corona_AI4K.mat".
     + Tự động mở Slate Material Editor và dàn các node vật liệu hoàn chỉnh!
   - Cần kiểm tra trong đúng phiên bản 3ds Max/Corona của bạn. Gói này chưa được chạy
     trong host native; class/property plugin không tương thích sẽ làm script báo lỗi.

2. DÙNG CHO 3DS MAX (V-RAY):
   - Kéo và thả file "KEO_VAO_3DSMAX_VRAY.ms" vào khung nhìn 3ds Max có V-Ray.
   - Script thử tạo thư viện native "Thu_Vien_VRay_AI4K.mat" và đưa vào Material Editor.
   - Cần kiểm tra trong đúng phiên bản 3ds Max/V-Ray của bạn; gói này chưa được chạy
     trong host native. Cổng plugin không có sẽ được cảnh báo hoặc bỏ qua.

3. DÙNG CHO SKETCHUP (V-RAY):
   - Mở SketchUp -> Menu "Extensions" -> "Developer" -> "Ruby Console".
   - Kéo thả file "KEO_VAO_SKETCHUP.rb" vào hoặc gõ lệnh: load 'KEO_VAO_SKETCHUP.rb'.
   - Script Ruby tạo vật liệu SketchUp cơ bản và gán Base Color; scale vân bằng texture size.
   - Gói chưa tạo vật liệu V-Ray native cho SketchUp: schema .vrmat chưa được xác minh,
     nên chỉ tạo Ruby material fallback và ghi rõ các thông số cần chỉnh tay.

4. DÙNG CHO D5 RENDER (PBR TEXTURE BATCH):
   - Trong D5, chọn vật liệu trên bề mặt và dùng công cụ "Batch Import PBR Textures".
   - Trỏ vào thư mục "textures/". Tên file dùng hậu tố D5 nhận diện như _basecolor, _normal, _bump, _roughness, _opacity và _height.
   - File trong "d5_render_materials/" là manifest hướng dẫn, KHÔNG phải file vật liệu native .d5mat để import.
   - Base Color/Level và Roughness được bake thành map PBR; ảnh map nguồn vẫn được giữ nguyên trong gói. Nhập tay các giá trị còn lại và chỉnh UV theo manifest.
   - Xem "conversion_reports/" để biết cổng nào direct/approximate/baked/unsupported. IOR/refraction và các thuộc tính ngoài PBR được ghi rõ để nhập tay hoặc bỏ qua.

5. BÁO CÁO QUY ĐỔI:
   - Mở "conversion_reports/conversion_report.txt" để xem tổng quan hoặc JSON để xem từng tham số.
   - Adapter đa phần mềm hiện ở mức bản thử nghiệm cho đến khi được kiểm tra trong đúng host và phiên bản renderer.
   - Trạng thái "generated" chỉ chứng nhận script/manifest được sinh; import/render trong 3ds Max, SketchUp/V-Ray và D5 chưa được chạy tại máy tạo gói.
   - Nếu xuất Corona/V-Ray, chạy "host_validation/material_roundtrip.ms" trong 3ds Max sau khi tạo library. Với SketchUp, chạy "host_validation/sketchup_import_check.rb" sau khi nạp Ruby script.

================================================================================
Chúc bạn render thành công những dự án kiến trúc tuyệt đẹp!
================================================================================
"""
    readme_path.write_text(readme_text, encoding="utf-8")

    # Đóng gói file ZIP Master
    zip_name = f"{pkg_dir.name}.zip"
    zip_path = target_dir / zip_name
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(pkg_dir):
            for file in files:
                p = Path(root) / file
                arcname = p.relative_to(target_dir)
                zf.write(p, arcname=str(arcname))

    return {
        "success": True,
        "package_name": pkg_dir.name,
        "package_dir": str(pkg_dir.resolve()),
        "zip_name": zip_name,
        "zip_path": str(zip_path.resolve()),
        "scripts": created_scripts,
        "total_materials": len(materials_data),
        "copied_textures": len(copied_tex_files),
        "conversion_summary": conversion_summary,
        "conversion_report": str((report_dir / "conversion_report.json").resolve()),
    }
