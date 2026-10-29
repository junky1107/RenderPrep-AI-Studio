import os
import io
import re
import time
import shutil
import zipfile
import logging
from pathlib import Path
from typing import Dict, Any, Tuple, Optional, List
from PIL import Image, ImageOps
from app.config import BASE_DIR

logger = logging.getLogger("Upgrade4K.Processor")

# Photoshop Quantization Tables for exact match with industry standards & sample files
PHOTOSHOP_QUANT_TABLES = {
    # Sample matching: Photoshop Quality 8 (High) - ~40% file size reduction, 100% resolution & color preservation
    "sample_q8": {
        0: [
            6, 4, 7, 11, 14, 17, 22, 17,
            4, 5, 6, 10, 14, 19, 12, 12,
            7, 6, 8, 14, 19, 12, 12, 12,
            11, 10, 14, 19, 12, 12, 12, 12,
            14, 14, 19, 12, 12, 12, 12, 12,
            17, 19, 12, 12, 12, 12, 12, 12,
            22, 12, 12, 12, 12, 12, 12, 12,
            17, 12, 12, 12, 12, 12, 12, 12
        ],
        1: [
            7, 9, 19, 34, 20, 20, 17, 17,
            9, 12, 19, 14, 14, 12, 12, 12,
            19, 19, 14, 14, 12, 12, 12, 12,
            34, 14, 14, 12, 12, 12, 12, 12,
            20, 14, 12, 12, 12, 12, 12, 12,
            20, 12, 12, 12, 12, 12, 12, 12,
            17, 12, 12, 12, 12, 12, 12, 12,
            17, 12, 12, 12, 12, 12, 12, 12
        ]
    },
    # Photoshop Quality 10 (Maximum) - Used for crop and maximum quality outputs
    "ultra_q10": {
        0: [
            2, 2, 3, 4, 5, 6, 8, 11,
            2, 2, 2, 4, 5, 7, 9, 11,
            3, 2, 3, 5, 7, 9, 11, 12,
            4, 4, 5, 7, 9, 11, 12, 12,
            5, 5, 7, 9, 11, 12, 12, 12,
            6, 7, 9, 11, 12, 12, 12, 12,
            8, 9, 11, 12, 12, 12, 12, 12,
            11, 11, 12, 12, 12, 12, 12, 12
        ],
        1: [
            3, 3, 7, 13, 15, 15, 15, 15,
            3, 4, 7, 13, 14, 12, 12, 12,
            7, 7, 13, 14, 12, 12, 12, 12,
            13, 13, 14, 12, 12, 12, 12, 12,
            15, 14, 12, 12, 12, 12, 12, 12,
            15, 12, 12, 12, 12, 12, 12, 12,
            15, 12, 12, 12, 12, 12, 12, 12,
            15, 12, 12, 12, 12, 12, 12, 12
        ]
    },
    # Photoshop Quality 7 (Medium) - ~60% size reduction
    "compact_q7": {
        0: [
            10, 7, 10, 15, 20, 24, 31, 24,
            7, 8, 9, 14, 20, 27, 24, 24,
            10, 9, 11, 20, 27, 24, 24, 24,
            15, 14, 20, 27, 24, 24, 24, 24,
            20, 20, 27, 24, 24, 24, 24, 24,
            24, 27, 24, 24, 24, 24, 24, 24,
            31, 24, 24, 24, 24, 24, 24, 24,
            24, 24, 24, 24, 24, 24, 24, 24
        ],
        1: [
            10, 12, 27, 48, 28, 28, 24, 24,
            12, 17, 27, 20, 20, 17, 17, 17,
            27, 27, 20, 20, 17, 17, 17, 17,
            48, 20, 20, 17, 17, 17, 17, 17,
            28, 20, 17, 17, 17, 17, 17, 17,
            28, 17, 17, 17, 17, 17, 17, 17,
            24, 17, 17, 17, 17, 17, 17, 17,
            24, 17, 17, 17, 17, 17, 17, 17
        ]
    }
}

def clean_base_stem(filename: str) -> str:
    """
    Trích xuất tên gốc của file, loại bỏ các đuôi phụ phái sinh như:
    -fullresolution, -fullsize, -origin, -original, _fullresolution,...
    -crop, _crop, -downsize, _downsize,...
    Để khi ghép các hậu tố sẽ không bị trùng lặp (ví dụ -crop-crop).
    """
    stem = Path(filename).stem
    suffixes_to_strip = [
        "-fullresolution", "-fullsize", "-origin", "-original",
        "_fullresolution", "_fullsize", "_origin", "_original",
        "-downsize", "_downsize",
        "-crop", "_crop",
        "-full", "_full"
    ]
    changed = True
    while changed:
        changed = False
        lower_stem = stem.lower()
        for s in suffixes_to_strip:
            if lower_stem.endswith(s):
                stem = stem[:-len(s)]
                changed = True
                break
    return stem.strip("-_") or "image"

def get_output_stems(filename: str, naming_mode: str = "five_digits") -> Dict[str, str]:
    """
    Tạo tên cho 3 file đầu ra theo quy tắc:
    1. five_digits (Mặc định):
       - Lấy đúng 5 chữ số đầu tiên trong tên file (Ví dụ: 21334-bitmap-van-go-mdf-phu-melamine-s6-crop -> 21334)
       - Đầu ra:
         fullres: 21334-bitmap-fullresolution
         crop: 21334-bitmap-crop
         downsize: 21334-bitmap-downsize
       - Nếu không tìm thấy cụm 5 số, lấy chuỗi số đầu tiên hoặc fallback về [cleaned_stem]-bitmap
    2. keep_original (Tùy chọn):
       - Giữ nguyên vẹn tên file gốc (loại bỏ đuôi phái sinh cũ nếu có)
       - Đầu ra:
         fullres: [cleaned_stem]-fullresolution
         crop: [cleaned_stem]-crop
         downsize: [cleaned_stem]-downsize
    """
    stem = Path(filename).stem
    cleaned_stem = clean_base_stem(filename)

    if naming_mode == "five_digits":
        # Tìm 5 chữ số đầu tiên trong tên file
        match = re.search(r'(\d{5})', stem)
        if match:
            base_code = match.group(1)
            base = f"{base_code}-bitmap"
        else:
            # Fallback nếu tên file không có 5 chữ số liền nhau
            all_digits = "".join(re.findall(r'\d', stem))
            if len(all_digits) >= 5:
                base = f"{all_digits[:5]}-bitmap"
            elif len(all_digits) > 0:
                base = f"{all_digits}-bitmap"
            else:
                base = f"{cleaned_stem}-bitmap" if not cleaned_stem.endswith("-bitmap") else cleaned_stem
    else:
        # keep_original
        base = cleaned_stem

    return {
        "base": base,
        "fullres": f"{base}-fullresolution",
        "crop": f"{base}-crop",
        "downsize": f"{base}-downsize"
    }

def crop_image_region(img: Image.Image, crop_mode: str = "center_square") -> Image.Image:
    """
    Cắt ảnh theo chế độ chỉ định.
    Hỗ trợ:
    - 'center_square': Cắt vuông 1:1 chính giữa tâm theo cạnh nhỏ nhất (Mặc định chuẩn sample).
    - 'original_ratio' / 'none' / 'keep': Giữ nguyên 100% tỉ lệ khung hình gốc (W:H) không cắt xén.
    - 'top_square': Cắt vuông 1:1 căn đỉnh trên.
    - 'bottom_square': Cắt vuông 1:1 căn đáy dưới.
    - 'aspect_16_9': Cắt theo tỉ lệ khung hình 16:9.
    - 'aspect_4_3': Cắt theo tỉ lệ khung hình 4:3.
    - 'aspect_3_2': Cắt theo tỉ lệ khung hình 3:2.
    """
    if crop_mode in ("original_ratio", "original", "keep_ratio", "none", "keep"):
        # Giữ trọn vẹn 100% tỉ lệ và kích thước gốc của ảnh
        return img.copy()

    w, h = img.size
    min_dim = min(w, h)

    if crop_mode == "center_square":
        left = (w - min_dim) // 2
        top = (h - min_dim) // 2
        return img.crop((left, top, left + min_dim, top + min_dim))
    elif crop_mode == "top_square":
        left = (w - min_dim) // 2
        return img.crop((left, 0, left + min_dim, min_dim))
    elif crop_mode == "bottom_square":
        left = (w - min_dim) // 2
        top = h - min_dim
        return img.crop((left, top, left + min_dim, h))
    elif crop_mode == "aspect_16_9":
        # Tỷ lệ 16:9 ngang
        target_ratio = 16.0 / 9.0
        if w / h > target_ratio:
            new_w = int(h * target_ratio)
            left = (w - new_w) // 2
            return img.crop((left, 0, left + new_w, h))
        else:
            new_h = int(w / target_ratio)
            top = (h - new_h) // 2
            return img.crop((0, top, w, top + new_h))
    elif crop_mode == "aspect_4_3":
        # Tỷ lệ 4:3
        target_ratio = 4.0 / 3.0
        if w / h > target_ratio:
            new_w = int(h * target_ratio)
            left = (w - new_w) // 2
            return img.crop((left, 0, left + new_w, h))
        else:
            new_h = int(w / target_ratio)
            top = (h - new_h) // 2
            return img.crop((0, top, w, top + new_h))
    elif crop_mode == "aspect_3_2":
        # Tỷ lệ 3:2
        target_ratio = 3.0 / 2.0
        if w / h > target_ratio:
            new_w = int(h * target_ratio)
            left = (w - new_w) // 2
            return img.crop((left, 0, left + new_w, h))
        else:
            new_h = int(w / target_ratio)
            top = (h - new_h) // 2
            return img.crop((0, top, w, top + new_h))
    else:
        # Nếu không khớp thì giữ nguyên ảnh gốc
        return img.copy()

def process_single_image(
    input_image: Image.Image,
    original_filename: str,
    output_dir: Path,
    rel_dir: str = "",
    naming_mode: str = "five_digits",
    crop_mode: str = "center_square",
    downsize_preset: str = "sample_q8",
    custom_downsize_quality: Optional[int] = None,
    source_file_path: Optional[Path] = None,
    raw_file_bytes: Optional[bytes] = None
) -> Dict[str, Any]:
    """
    Xử lý 1 ảnh gốc để xuất ra đủ 3 file theo chuẩn yêu cầu:
    1. <name>-fullresolution.jpg: Ảnh gốc nguyên vẹn 100%, không chỉnh sửa gì, chỉ đổi tên.
    2. <name>-crop.jpg: Ảnh cắt vuông 1:1 từ tâm (hoặc theo crop_mode), bảo toàn màu sắc và chất lượng cao nhất.
    3. <name>-downsize.jpg: Giữ nguyên 100% độ phân giải, giảm dung lượng ~40% bằng bảng lượng tử hóa Photoshop Q8.
    
    Tự động bảo toàn cấu trúc thư mục con thông qua tham số rel_dir.
    """
    start_time = time.time()
    
    # Xác định thư mục đích (bảo toàn cấu trúc thư mục con)
    clean_rel_dir = rel_dir.replace("\\", "/").strip("/") if rel_dir else ""
    target_dest_dir = (output_dir / clean_rel_dir).resolve() if clean_rel_dir else output_dir.resolve()
    target_dest_dir.mkdir(parents=True, exist_ok=True)

    # Đặt tên 3 file theo quy tắc
    stems = get_output_stems(original_filename, naming_mode=naming_mode)
    base_stem = stems["base"]
    
    orig_ext = Path(original_filename).suffix.lower()
    if orig_ext not in [".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"]:
        orig_ext = ".jpg"

    fullres_filename = f"{stems['fullres']}{orig_ext}"
    crop_filename = f"{stems['crop']}.jpg"
    downsize_filename = f"{stems['downsize']}.jpg"

    fullres_path = target_dest_dir / fullres_filename
    crop_path = target_dest_dir / crop_filename
    downsize_path = target_dest_dir / downsize_filename

    # ==========================
    # 1. FILE 1: FULLRESOLUTION (Ảnh gốc nguyên bản, không nén lại, chỉ đổi tên)
    # ==========================
    if source_file_path and Path(source_file_path).exists():
        # Sao chép trực tiếp byte-for-byte nhanh nhất và giữ 100% dữ liệu gốc
        shutil.copy2(source_file_path, fullres_path)
    elif raw_file_bytes:
        # Ghi trực tiếp raw bytes đã upload lên
        with open(fullres_path, "wb") as f:
            f.write(raw_file_bytes)
    else:
        # Fallback nếu chỉ truyền đối tượng PIL
        input_image.save(fullres_path)

    fullres_filesize_bytes = fullres_path.stat().st_size
    fullres_filesize_mb = round(fullres_filesize_bytes / (1024 * 1024), 2)

    # Đảm bảo ảnh PIL ở hệ màu RGB để xử lý crop & downsize
    if input_image.mode not in ("RGB", "RGBA"):
        proc_image = input_image.convert("RGB")
    elif input_image.mode == "RGBA":
        # Tạo nền trắng cho ảnh có kênh alpha khi lưu JPEG
        bg = Image.new("RGB", input_image.size, (255, 255, 255))
        bg.paste(input_image, mask=input_image.split()[3])
        proc_image = bg
    else:
        proc_image = input_image

    orig_w, orig_h = proc_image.size
    icc_profile = proc_image.info.get("icc_profile")
    dpi = proc_image.info.get("dpi", (72, 72))

    # ==========================
    # 2. FILE 2: CROP (Cắt vuông 1:1, Chroma 4:4:4)
    # ==========================
    img_crop = crop_image_region(proc_image, crop_mode=crop_mode)
    crop_w, crop_h = img_crop.size

    # Dùng bảng lượng tử hóa của ảnh gốc nếu có, hoặc bảng Photoshop Q10
    crop_qtables = proc_image.quantization if hasattr(proc_image, "quantization") and proc_image.quantization else PHOTOSHOP_QUANT_TABLES["ultra_q10"]

    crop_save_kwargs = {
        "format": "JPEG",
        "subsampling": 0,          # 4:4:4 Không suy giảm sắc độ màu (Zero Chroma Loss)
        "progressive": True,       # Nén progressive JPEG
        "optimize": True,          # Tối ưu hóa bảng mã Huffman
        "dpi": dpi
    }
    if icc_profile:
        crop_save_kwargs["icc_profile"] = icc_profile

    if crop_qtables:
        crop_save_kwargs["qtables"] = crop_qtables
    else:
        crop_save_kwargs["quality"] = 96

    img_crop.save(crop_path, **crop_save_kwargs)
    crop_filesize_bytes = crop_path.stat().st_size
    crop_filesize_mb = round(crop_filesize_bytes / (1024 * 1024), 2)

    # ==========================
    # 3. FILE 3: DOWNSIZE (Giảm dung lượng ~40%, Giữ 100% độ phân giải)
    # ==========================
    downsize_save_kwargs = {
        "format": "JPEG",
        "subsampling": 0,          # 4:4:4 Bảo toàn trọn vẹn sắc độ (Zero Color Drift)
        "progressive": True,
        "optimize": True,
        "dpi": dpi
    }
    if icc_profile:
        downsize_save_kwargs["icc_profile"] = icc_profile

    if custom_downsize_quality is not None and 30 <= custom_downsize_quality <= 100:
        downsize_save_kwargs["quality"] = custom_downsize_quality
    elif downsize_preset in PHOTOSHOP_QUANT_TABLES:
        downsize_save_kwargs["qtables"] = PHOTOSHOP_QUANT_TABLES[downsize_preset]
    else:
        downsize_save_kwargs["qtables"] = PHOTOSHOP_QUANT_TABLES["sample_q8"]

    proc_image.save(downsize_path, **downsize_save_kwargs)
    downsize_filesize_bytes = downsize_path.stat().st_size
    downsize_filesize_mb = round(downsize_filesize_bytes / (1024 * 1024), 2)

    # Đường dẫn tương đối phục vụ web URL
    fullres_rel_url = f"{clean_rel_dir}/{fullres_filename}" if clean_rel_dir else fullres_filename
    crop_rel_url = f"{clean_rel_dir}/{crop_filename}" if clean_rel_dir else crop_filename
    downsize_rel_url = f"{clean_rel_dir}/{downsize_filename}" if clean_rel_dir else downsize_filename

    zip_filename = f"{base_stem}-processed-bundle.zip"
    elapsed = round(time.time() - start_time, 2)

    return {
        "success": True,
        "stem": base_stem,
        "original_filename": original_filename,
        "original_resolution": [orig_w, orig_h],
        "naming_mode": naming_mode,
        "rel_dir": clean_rel_dir,
        "fullresolution": {
            "filename": fullres_filename,
            "rel_path": fullres_rel_url,
            "url": f"/files/outputs/{fullres_rel_url}",
            "download_url": f"/api/download/{fullres_rel_url}",
            "width": orig_w,
            "height": orig_h,
            "resolution_label": f"{orig_w} × {orig_h}",
            "filesize_mb": fullres_filesize_mb,
            "filesize_bytes": fullres_filesize_bytes
        },
        "crop": {
            "filename": crop_filename,
            "rel_path": crop_rel_url,
            "url": f"/files/outputs/{crop_rel_url}",
            "download_url": f"/api/download/{crop_rel_url}",
            "width": crop_w,
            "height": crop_h,
            "resolution_label": f"{crop_w} × {crop_h}",
            "filesize_mb": crop_filesize_mb,
            "filesize_bytes": crop_filesize_bytes,
            "mode": crop_mode
        },
        "downsize": {
            "filename": downsize_filename,
            "rel_path": downsize_rel_url,
            "url": f"/files/outputs/{downsize_rel_url}",
            "download_url": f"/api/download/{downsize_rel_url}",
            "width": orig_w,
            "height": orig_h,
            "resolution_label": f"{orig_w} × {orig_h}",
            "filesize_mb": downsize_filesize_mb,
            "filesize_bytes": downsize_filesize_bytes,
            "preset": downsize_preset
        },
        "zip": {
            "filename": zip_filename,
            "download_url": f"/api/download-bundle-zip?fullres={fullres_rel_url}&crop={crop_rel_url}&downsize={downsize_rel_url}&filename={zip_filename}"
        },
        "icc_profile_preserved": bool(icc_profile),
        "subsampling": "4:4:4 (No Chroma Reduction)",
        "elapsed_seconds": elapsed
    }

def scan_local_folder(folder_path_str: str, skip_existing_derivatives: bool = False) -> Dict[str, Any]:
    """
    Quét đệ quy toàn bộ ảnh trong thư mục và TẤT CẢ thư mục con.
    Tự động nhận diện cấu trúc phân cấp thư mục và nhóm ảnh theo từng thư mục con một cách khoa học.
    """
    clean_path = folder_path_str.strip('"\' \t\r\n')
    folder = Path(clean_path).expanduser()
    if not folder.is_absolute():
        folder = BASE_DIR / folder
    folder = folder.resolve()
    if not folder.exists():
        return {"valid": False, "error": f"Không tìm thấy thư mục: {clean_path}"}
    if not folder.is_dir():
        return {"valid": False, "error": f"Đường dẫn không phải thư mục: {clean_path}"}

    supported_exts = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}

    valid_images = []
    skipped_count = 0
    folders_dict: Dict[str, Dict[str, Any]] = {}

    for root, dirs, files in os.walk(folder):
        dirs.sort()
        files.sort()

        rel_dir = os.path.relpath(root, folder)
        if rel_dir == ".":
            rel_dir = ""
        rel_dir_posix = Path(rel_dir).as_posix() if rel_dir else ""
        folder_label = rel_dir_posix if rel_dir_posix else "[Thư mục gốc]"

        for f_name in files:
            ext = Path(f_name).suffix.lower()
            if ext not in supported_exts:
                continue

            stem_lower = Path(f_name).stem.lower()
            if skip_existing_derivatives and (
                stem_lower.endswith("-crop") or stem_lower.endswith("-downsize") or 
                stem_lower.endswith("_crop") or stem_lower.endswith("_downsize")
            ):
                skipped_count += 1
                continue

            f_abs = Path(root) / f_name
            try:
                sz_bytes = f_abs.stat().st_size
                sz_mb = round(sz_bytes / (1024 * 1024), 2)
                item = {
                    "name": f_name,
                    "path": str(f_abs),
                    "rel_dir": rel_dir_posix,
                    "rel_path": (Path(rel_dir_posix) / f_name).as_posix() if rel_dir_posix else f_name,
                    "folder_display": folder_label,
                    "size_mb": sz_mb,
                    "size_bytes": sz_bytes,
                    "stem": clean_base_stem(f_name)
                }
                valid_images.append(item)

                if folder_label not in folders_dict:
                    folders_dict[folder_label] = {
                        "rel_dir": rel_dir_posix,
                        "display_name": folder_label,
                        "count": 0,
                        "files": []
                    }
                folders_dict[folder_label]["files"].append(item)
                folders_dict[folder_label]["count"] += 1
            except Exception:
                pass

    folder_groups = list(folders_dict.values())

    return {
        "valid": True,
        "folder_path": str(folder),
        "total_found": len(valid_images),
        "total_subfolders": len(folder_groups),
        "skipped_derivatives": skipped_count,
        "folder_groups": folder_groups,
        "files": valid_images
    }

def process_local_folder(
    folder_path_str: str,
    output_dir: Path,
    crop_mode: str = "center_square",
    downsize_preset: str = "sample_q8",
    custom_quality: Optional[int] = None,
    naming_mode: str = "five_digits",
    skip_existing_derivatives: bool = False,
    progress_callback = None
) -> Dict[str, Any]:
    """
    Xử lý hàng loạt toàn bộ ảnh trong thư mục và các thư mục con.
    Xuất ra thư mục output với cấu trúc thư mục tương tự (bảo toàn 100% tên và cấp thư mục con).
    """
    scan_res = scan_local_folder(folder_path_str, skip_existing_derivatives)
    if not scan_res.get("valid"):
        return {"success": False, "error": scan_res.get("error")}

    files = scan_res["files"]
    total = len(files)
    if total == 0:
        return {"success": False, "error": "Không tìm thấy ảnh hợp lệ nào trong thư mục này."}

    results = []
    errors = []
    t_start = time.time()

    for idx, item in enumerate(files):
        f_path = Path(item["path"])
        rel_dir = item.get("rel_dir", "")
        if progress_callback:
            progress_callback(idx, total, f_path.name, "processing")
        try:
            with Image.open(f_path) as img:
                res = process_single_image(
                    input_image=img,
                    original_filename=f_path.name,
                    output_dir=output_dir,
                    rel_dir=rel_dir,
                    naming_mode=naming_mode,
                    crop_mode=crop_mode,
                    downsize_preset=downsize_preset,
                    custom_downsize_quality=custom_quality,
                    source_file_path=f_path
                )
                results.append(res)
                if progress_callback:
                    progress_callback(idx + 1, total, f_path.name, "done")
        except Exception as e:
            logger.error(f"Lỗi khi xử lý file {f_path.name}: {e}")
            errors.append({"name": f_path.name, "error": str(e), "rel_dir": rel_dir})

    total_elapsed = round(time.time() - t_start, 2)
    return {
        "success": True,
        "folder_path": str(scan_res["folder_path"]),
        "total": total,
        "processed_count": len(results),
        "error_count": len(errors),
        "elapsed_seconds": total_elapsed,
        "output_dir": str(output_dir),
        "naming_mode": naming_mode,
        "results": results,
        "errors": errors
    }
