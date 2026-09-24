import cv2
import numpy as np
from PIL import Image

def resize_like(source_img: np.ndarray, target_shape: tuple) -> np.ndarray:
    """
    Nội suy ảnh source_img theo kích thước (height, width) của target_shape
    sử dụng thuật toán Lanczos4 để chất lượng màu mượt mà nhất.
    """
    target_h, target_w = target_shape[:2]
    if source_img.shape[:2] == (target_h, target_w):
        return source_img
    return cv2.resize(source_img, (target_w, target_h), interpolation=cv2.INTER_LANCZOS4)

def enhance_glass_clarity(img_rgb: np.ndarray, strength: float = 0.35) -> np.ndarray:
    """
    Bộ lọc Tăng Cường Chi Tiết Thủy Tinh & Khúc Xạ (Glass & Crystal Clarity):
    - Tách lớp chi tiết khúc xạ bằng bộ lọc Bilateral bảo toàn viền (edge-preserving).
    - Tăng độ tương phản viền thủy tinh (Fresnel rims, đáy lọ hoa dày, vạch mực nước).
    - Làm sắc bén các vệt caustics phản chiếu bên trong lòng thủy tinh, tạo độ sâu và trong suốt thực tế.
    """
    lab = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    l_chan = lab[:, :, 0]

    # Bilateral filter để tìm viền khúc xạ không sinh hạt nhiễu
    smooth_l = cv2.bilateralFilter(l_chan.astype(np.uint8), d=7, sigmaColor=30, sigmaSpace=7).astype(np.float32)
    refraction_edges = l_chan - smooth_l

    # Tăng cường độ sắc nét khúc xạ
    enhanced_l = l_chan + (refraction_edges * strength)

    # Tăng độ chói lóa của specular highlights (vệt phản chiếu của thủy tinh)
    specular_mask = np.clip((l_chan - 210.0) / 45.0, 0.0, 1.0)
    enhanced_l = enhanced_l * (1.0 - specular_mask * 0.12) + np.clip(l_chan * 1.12, 0, 255) * (specular_mask * 0.12)

    lab[:, :, 0] = np.clip(enhanced_l, 0, 255)
    return cv2.cvtColor(lab.astype(np.uint8), cv2.COLOR_LAB2RGB)

def preserve_color_ycbcr(orig_rgb: np.ndarray, upscaled_rgb: np.ndarray, purify_specular: bool = True) -> np.ndarray:
    """
    Kỹ thuật YCbCr Chroma-Lock (Bảo toàn màu tuyệt đối):
    - Kênh Y (Độ sáng & Chi tiết cấu trúc sắc nét): Lấy từ ảnh AI Upscale 4K.
    - Kênh Cb & Cr (Toàn bộ sắc thái màu & độ bão hòa): Lấy 100% từ ảnh gốc.
    - Khi purify_specular=True: Các điểm phản quang specular cực sáng (Y > 215)
      được làm trong suốt tinh khiết (neutral white) để tạo ánh lóa kim cương thủy tinh,
      tránh bị ám màu vàng/đục như chất liệu nhựa.
    """
    # Đồng bộ kích thước ảnh gốc lên bằng ảnh 4K
    orig_resized = resize_like(orig_rgb, upscaled_rgb.shape)

    # Chuyển đổi sang không gian màu YCrCb
    orig_ycrcb = cv2.cvtColor(orig_resized, cv2.COLOR_RGB2YCrCb).astype(np.float32)
    upscaled_ycrcb = cv2.cvtColor(upscaled_rgb, cv2.COLOR_RGB2YCrCb).astype(np.float32)

    # Ghép kênh Y từ AI (độ nét cực đại) với Cr, Cb nguyên bản từ ảnh gốc
    y_channel = upscaled_ycrcb[:, :, 0]
    cr_channel = orig_ycrcb[:, :, 1]
    cb_channel = orig_ycrcb[:, :, 2]

    if purify_specular:
        # Mặt phản xạ thủy tinh có ánh lóa specular cực gắt và thuần khiết.
        # Ở các điểm Y > 215, làm sạch sắc độ về 128 (trắng trung tính kim cương)
        specular_weight = np.clip((y_channel - 215.0) / 40.0, 0.0, 0.85)
        cr_channel = cr_channel * (1.0 - specular_weight) + 128.0 * specular_weight
        cb_channel = cb_channel * (1.0 - specular_weight) + 128.0 * specular_weight

    merged_ycrcb = cv2.merge([
        np.clip(y_channel, 0, 255).astype(np.uint8),
        np.clip(cr_channel, 0, 255).astype(np.uint8),
        np.clip(cb_channel, 0, 255).astype(np.uint8)
    ])
    restored_rgb = cv2.cvtColor(merged_ycrcb, cv2.COLOR_YCrCb2RGB)

    return restored_rgb

def preserve_color_lab(orig_rgb: np.ndarray, upscaled_rgb: np.ndarray) -> np.ndarray:
    """
    Kỹ thuật LAB Mean-Variance Transfer (Reinhard Color Transfer):
    - Chuẩn hóa sắc độ và độ lệch chuẩn của các kênh màu a*, b* theo ảnh gốc.
    - Giữ lại kênh L* (độ tương phản, chi tiết 4K) từ AI.
    """
    orig_resized = resize_like(orig_rgb, upscaled_rgb.shape)

    orig_lab = cv2.cvtColor(orig_resized, cv2.COLOR_RGB2LAB).astype(np.float32)
    upscaled_lab = cv2.cvtColor(upscaled_rgb, cv2.COLOR_RGB2LAB).astype(np.float32)

    l_ai, a_ai, b_ai = cv2.split(upscaled_lab)
    _, a_orig, b_orig = cv2.split(orig_lab)

    def transfer_channel(src, ref):
        src_mean, src_std = np.mean(src), np.std(src) + 1e-6
        ref_mean, ref_std = np.mean(ref), np.std(ref) + 1e-6
        return (src - src_mean) * (ref_std / src_std) + ref_mean

    a_fixed = transfer_channel(a_ai, a_orig)
    b_fixed = transfer_channel(b_ai, b_orig)

    merged_lab = cv2.merge([l_ai, a_fixed, b_fixed])
    merged_lab = np.clip(merged_lab, 0, 255).astype(np.uint8)
    restored_rgb = cv2.cvtColor(merged_lab, cv2.COLOR_LAB2RGB)

    return restored_rgb

def apply_color_mode(orig_rgb: np.ndarray, upscaled_rgb: np.ndarray, mode: str = "ycbcr", glass_enhancement: bool = False) -> np.ndarray:
    """
    Áp dụng chế độ bảo toàn màu và tăng cường chất liệu thủy tinh:
    - 'ycbcr': Khóa màu CbCr tuyệt đối + thanh lọc specular tinh khiết.
    - 'lab': Cân bằng sắc thái LAB Reinhard.
    - 'native': Giữ nguyên màu gốc do AI suy diễn.
    - glass_enhancement: Bật bộ lọc làm nổi bật độ trong suốt và khúc xạ ánh sáng thủy tinh.
    """
    mode = (mode or "ycbcr").lower().strip()
    if mode == "ycbcr":
        res = preserve_color_ycbcr(orig_rgb, upscaled_rgb, purify_specular=True)
    elif mode == "lab":
        res = preserve_color_lab(orig_rgb, upscaled_rgb)
    elif mode == "native":
        res = upscaled_rgb
    else:
        res = preserve_color_ycbcr(orig_rgb, upscaled_rgb, purify_specular=True)

    if glass_enhancement:
        res = enhance_glass_clarity(res, strength=0.35)

    return res

def compute_color_fidelity(orig_rgb: np.ndarray, result_rgb: np.ndarray) -> dict:
    """
    Tính toán chỉ số bảo toàn màu sắc giữa ảnh gốc và ảnh sau nâng cấp.
    """
    orig_resized = resize_like(orig_rgb, result_rgb.shape).astype(np.float32)
    result_float = result_rgb.astype(np.float32)

    # Đo độ lệch màu trong không gian LAB
    orig_lab = cv2.cvtColor(orig_resized.astype(np.uint8), cv2.COLOR_RGB2LAB).astype(np.float32)
    result_lab = cv2.cvtColor(result_float.astype(np.uint8), cv2.COLOR_RGB2LAB).astype(np.float32)

    # Delta E sắc độ (chỉ đo kênh A và B bỏ qua sự tăng độ nét của L)
    delta_chroma = np.sqrt(
        (orig_lab[:, :, 1] - result_lab[:, :, 1]) ** 2 +
        (orig_lab[:, :, 2] - result_lab[:, :, 2]) ** 2
    )
    mean_chroma_err = float(np.mean(delta_chroma))
    
    # Tính phần trăm tương đồng màu sắc (Chroma Fidelity Score)
    fidelity_pct = max(0.0, min(100.0, 100.0 - (mean_chroma_err * 2.0)))
    
    return {
        "mean_chroma_error": round(mean_chroma_err, 3),
        "fidelity_percentage": round(fidelity_pct, 2)
    }
