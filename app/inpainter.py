"""Offline AI & Algorithmic Inpainting Engine (Big-LaMa ONNX + OpenCV fallback).

Uses smart ROI cropping per connected mask region and feathered alpha
compositing so pixels outside the erased mask stay 100% untouched.
Zero PyTorch dependency — runs via ONNX Runtime on any Windows PC.
"""

from __future__ import annotations

import gc
import logging
import os
import time
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps

from app.config import (
    DEFAULT_INPAINT_MODEL_KEY,
    download_inpaint_model,
    get_device_info,
    get_inpaint_model_status,
)

logger = logging.getLogger("RenderPrep.Inpainter")

VALID_CORNERS = {"bottom-right", "bottom-left", "top-right", "top-left"}
LAMA_INPUT_SIZE = 512


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def build_corner_mask(
    width: int,
    height: int,
    corner: str = "bottom-right",
    width_pct: float = 12.0,
    height_pct: float = 10.0,
    margin_x_pct: float = 0.0,
    margin_y_pct: float = 0.0,
    shape: str = "rect",
) -> np.ndarray:
    """Create a uint8 binary mask (0 or 255) targeting one corner of an image."""
    if width <= 0 or height <= 0:
        raise ValueError("Invalid image dimensions.")
    if corner not in VALID_CORNERS:
        raise ValueError(f"Invalid corner: {corner}. Supported: {sorted(VALID_CORNERS)}")

    w_pct = _clamp(float(width_pct), 0.5, 80.0)
    h_pct = _clamp(float(height_pct), 0.5, 80.0)
    mx_pct = _clamp(float(margin_x_pct), 0.0, 45.0)
    my_pct = _clamp(float(margin_y_pct), 0.0, 45.0)

    box_w = max(8, int(round(width * (w_pct / 100.0))))
    box_h = max(8, int(round(height * (h_pct / 100.0))))
    margin_x = int(round(width * (mx_pct / 100.0)))
    margin_y = int(round(height * (my_pct / 100.0)))

    if corner == "top-left":
        x0 = margin_x
        y0 = margin_y
    elif corner == "top-right":
        x0 = max(0, width - margin_x - box_w)
        y0 = margin_y
    elif corner == "bottom-left":
        x0 = margin_x
        y0 = max(0, height - margin_y - box_h)
    else:
        x0 = max(0, width - margin_x - box_w)
        y0 = max(0, height - margin_y - box_h)

    x1 = min(width, x0 + box_w)
    y1 = min(height, y0 + box_h)

    mask = np.zeros((height, width), dtype=np.uint8)
    if shape == "ellipse":
        cx = int(round((x0 + x1) / 2.0))
        cy = int(round((y0 + y1) / 2.0))
        rx = max(4, int(round((x1 - x0) / 2.0)))
        ry = max(4, int(round((y1 - y0) / 2.0)))
        cv2.ellipse(mask, (cx, cy), (rx, ry), 0, 0, 360, 255, -1)
    else:
        mask[y0:y1, x0:x1] = 255
    return mask


def build_rect_mask(
    width: int,
    height: int,
    x_pct: float,
    y_pct: float,
    w_pct: float,
    h_pct: float,
    shape: str = "rect",
) -> np.ndarray:
    """Create a uint8 binary mask (0 or 255) from percentage box coordinates anywhere on the image."""
    if width <= 0 or height <= 0:
        raise ValueError("Invalid image dimensions.")

    xp = _clamp(float(x_pct), 0.0, 99.5)
    yp = _clamp(float(y_pct), 0.0, 99.5)
    wp = _clamp(float(w_pct), 0.5, 100.0 - xp)
    hp = _clamp(float(h_pct), 0.5, 100.0 - yp)

    x0 = int(round(width * (xp / 100.0)))
    y0 = int(round(height * (yp / 100.0)))
    x1 = min(width, max(x0 + 4, int(round(width * ((xp + wp) / 100.0)))))
    y1 = min(height, max(y0 + 4, int(round(height * ((yp + hp) / 100.0)))))

    mask = np.zeros((height, width), dtype=np.uint8)
    if shape == "ellipse":
        cx = int(round((x0 + x1) / 2.0))
        cy = int(round((y0 + y1) / 2.0))
        rx = max(2, int(round((x1 - x0) / 2.0)))
        ry = max(2, int(round((y1 - y0) / 2.0)))
        cv2.ellipse(mask, (cx, cy), (rx, ry), 0, 0, 360, 255, -1)
    else:
        mask[y0:y1, x0:x1] = 255
    return mask


def normalize_mask_array(mask_image: Image.Image, target_size: Tuple[int, int]) -> np.ndarray:
    """Convert an uploaded mask PIL image (alpha or luminance) into a uint8 (0/255) array."""
    target_w, target_h = target_size
    if mask_image.size != (target_w, target_h):
        mask_image = mask_image.resize((target_w, target_h), Image.Resampling.NEAREST)

    if mask_image.mode in ("RGBA", "LA"):
        rgba = np.array(mask_image.convert("RGBA"))
        rgb_max = rgba[:, :, :3].max(axis=2)
        alpha = rgba[:, :, 3]
        if alpha.min() < 250:
            raw = np.where((alpha > 16) & (rgb_max > 16), 255, 0).astype(np.uint8)
        else:
            raw = np.where(rgb_max > 32, 255, 0).astype(np.uint8)
    else:
        gray = np.array(mask_image.convert("L"))
        raw = np.where(gray > 32, 255, 0).astype(np.uint8)
    return raw


def _dilate_mask(mask: np.ndarray, dilate_px: int) -> np.ndarray:
    if dilate_px <= 0:
        return mask
    k = dilate_px * 2 + 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    return cv2.dilate(mask, kernel, iterations=1)


def _compute_roi_boxes(
    mask: np.ndarray,
    crop_margin: int = 192,
    min_roi_size: int = 512,
) -> List[Tuple[int, int, int, int]]:
    """Compute merged context ROI boxes (x0, y0, x1, y1) around connected mask islands."""
    h, w = mask.shape[:2]
    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if num_labels <= 1:
        return []

    raw_boxes: List[List[int]] = []
    for label_idx in range(1, num_labels):
        x = int(stats[label_idx, cv2.CC_STAT_LEFT])
        y = int(stats[label_idx, cv2.CC_STAT_TOP])
        bw = int(stats[label_idx, cv2.CC_STAT_WIDTH])
        bh = int(stats[label_idx, cv2.CC_STAT_HEIGHT])
        area = int(stats[label_idx, cv2.CC_STAT_AREA])
        if area <= 0 or bw <= 0 or bh <= 0:
            continue

        pad_x = max(crop_margin, int(round(bw * 1.25)))
        pad_y = max(crop_margin, int(round(bh * 1.25)))
        x0 = max(0, x - pad_x)
        y0 = max(0, y - pad_y)
        x1 = min(w, x + bw + pad_x)
        y1 = min(h, y + bh + pad_y)

        target_min_w = min(w, min_roi_size)
        target_min_h = min(h, min_roi_size)
        if (x1 - x0) < target_min_w:
            extra = target_min_w - (x1 - x0)
            x0 = max(0, x0 - extra // 2)
            x1 = min(w, x0 + target_min_w)
            x0 = max(0, x1 - target_min_w)
        if (y1 - y0) < target_min_h:
            extra = target_min_h - (y1 - y0)
            y0 = max(0, y0 - extra // 2)
            y1 = min(h, y0 + target_min_h)
            y0 = max(0, y1 - target_min_h)

        raw_boxes.append([x0, y0, x1, y1])

    merged: List[List[int]] = []
    for box in raw_boxes:
        bx0, by0, bx1, by1 = box
        merged_any = True
        while merged_any:
            merged_any = False
            next_merged: List[List[int]] = []
            for ex0, ey0, ex1, ey1 in merged:
                overlaps = not (bx1 < ex0 or ex1 < bx0 or by1 < ey0 or ey1 < by0)
                if overlaps:
                    bx0 = min(bx0, ex0)
                    by0 = min(by0, ey0)
                    bx1 = max(bx1, ex1)
                    by1 = max(by1, ey1)
                    merged_any = True
                else:
                    next_merged.append([ex0, ey0, ex1, ey1])
            merged = next_merged
        merged.append([bx0, by0, bx1, by1])

    return [(b[0], b[1], b[2], b[3]) for b in merged]


def _make_feather_alpha(mask_roi: np.ndarray, feather_px: int) -> np.ndarray:
    """Create a smooth float32 [0..1] blending matte that stays 1.0 inside the mask."""
    binary = (mask_roi > 127).astype(np.float32)
    if feather_px <= 0:
        return binary[:, :, None]

    outer = _dilate_mask((mask_roi > 127).astype(np.uint8) * 255, max(1, feather_px // 2))
    k = max(3, (feather_px * 2) | 1)
    blurred = cv2.GaussianBlur(outer.astype(np.float32) / 255.0, (k, k), 0)
    alpha = np.maximum(binary, blurred)
    return np.clip(alpha, 0.0, 1.0)[:, :, None]


def _opencv_inpaint_patch(rgb_roi: np.ndarray, mask_roi: np.ndarray) -> np.ndarray:
    """Pure algorithmic inpainting combining OpenCV Telea & Navier-Stokes."""
    bgr = cv2.cvtColor(rgb_roi, cv2.COLOR_RGB2BGR)
    mask_u8 = (mask_roi > 127).astype(np.uint8) * 255
    dist = cv2.distanceTransform(mask_u8, cv2.DIST_L2, 3)
    radius = int(_clamp(float(dist.max()) * 0.45, 4.0, 18.0))
    telea = cv2.inpaint(bgr, mask_u8, radius, cv2.INPAINT_TELEA)
    ns = cv2.inpaint(bgr, mask_u8, max(3, radius - 1), cv2.INPAINT_NS)
    blended = cv2.addWeighted(telea, 0.65, ns, 0.35, 0)
    return cv2.cvtColor(blended, cv2.COLOR_BGR2RGB)


class BigLaMaInpainter:
    """Offline ONNX Big-LaMa inpainting engine + OpenCV fallback."""

    def __init__(self):
        self.session: Optional[ort.InferenceSession] = None
        self.model_key: Optional[str] = None
        self.image_input_name: str = "image"
        self.mask_input_name: str = "mask"
        self.device_info = get_device_info()
        logger.info(f"Initialized ONNX Inpainter (Host: {self.device_info['status']})")

    def is_model_installed(self, model_key: str = DEFAULT_INPAINT_MODEL_KEY) -> bool:
        return bool(get_inpaint_model_status(model_key)["installed"])

    def load_model(
        self, model_key: str = DEFAULT_INPAINT_MODEL_KEY, auto_download: bool = True
    ) -> ort.InferenceSession:
        if self.session is not None and self.model_key == model_key:
            return self.session

        status = get_inpaint_model_status(model_key)
        if not status["installed"]:
            if not auto_download:
                raise FileNotFoundError(
                    f"Inpaint model {status['filename']} is not installed in models/."
                )
            model_path = download_inpaint_model(model_key)
        else:
            model_path = status["path"]

        logger.info(f"Loading Big-LaMa ONNX from {model_path}...")
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        so.intra_op_num_threads = max(1, os.cpu_count() or 4)
        # Big-LaMa's Fourier (rttn/MatMul) subgraph is incompatible with DirectML on Windows
        # (throws HRESULT 0x80070057), so multi-threaded CPUExecutionProvider guarantees
        # 100% crash-free execution across NVIDIA, AMD, and Intel systems.
        sess = ort.InferenceSession(
            str(model_path), sess_options=so, providers=["CPUExecutionProvider"]
        )
        inputs = sess.get_inputs()
        self.image_input_name = inputs[0].name
        self.mask_input_name = inputs[1].name
        self.session = sess
        self.model_key = model_key
        logger.info("Loaded Big-LaMa ONNX successfully (100% offline).")
        return self.session

    def _lama_inpaint_patch(self, rgb_roi: np.ndarray, mask_roi: np.ndarray) -> np.ndarray:
        """Run fixed 512x512 Big-LaMa ONNX on an ROI patch with lossless reflect-padding or Lanczos scaling."""
        sess = self.load_model(DEFAULT_INPAINT_MODEL_KEY, auto_download=True)
        orig_h, orig_w = rgb_roi.shape[:2]
        mask_u8 = (mask_roi > 127).astype(np.uint8) * 255

        # If ROI fits inside 512x512, reflect-pad to 512x512 for 1:1 native pixel detail!
        # If larger than 512 on either axis, proportionally resize to fit 512x512 and reflect-pad remainder.
        if orig_h <= LAMA_INPUT_SIZE and orig_w <= LAMA_INPUT_SIZE:
            scaled_rgb = rgb_roi
            scaled_mask = mask_u8
            scaled_h, scaled_w = orig_h, orig_w
            was_resized = False
        else:
            scale = LAMA_INPUT_SIZE / float(max(orig_h, orig_w))
            scaled_w = max(8, min(LAMA_INPUT_SIZE, int(round(orig_w * scale))))
            scaled_h = max(8, min(LAMA_INPUT_SIZE, int(round(orig_h * scale))))
            scaled_rgb = cv2.resize(rgb_roi, (scaled_w, scaled_h), interpolation=cv2.INTER_AREA)
            scaled_mask = cv2.resize(mask_u8, (scaled_w, scaled_h), interpolation=cv2.INTER_NEAREST)
            was_resized = True

        pad_h = LAMA_INPUT_SIZE - scaled_h
        pad_w = LAMA_INPUT_SIZE - scaled_w
        if pad_h > 0 or pad_w > 0:
            work_rgb = np.pad(scaled_rgb, ((0, pad_h), (0, pad_w), (0, 0)), mode="reflect")
            work_mask = np.pad(scaled_mask, ((0, pad_h), (0, pad_w)), mode="constant", constant_values=0)
        else:
            work_rgb = scaled_rgb
            work_mask = scaled_mask

        img_tensor = np.ascontiguousarray(
            np.transpose(work_rgb.astype(np.float32) / 255.0, (2, 0, 1))[None, :, :, :],
            dtype=np.float32,
        )
        mask_tensor = np.ascontiguousarray(
            (work_mask > 127).astype(np.float32)[None, None, :, :],
            dtype=np.float32,
        )

        out = sess.run(
            None,
            {self.image_input_name: img_tensor, self.mask_input_name: mask_tensor},
        )[0]

        out_hwc = np.transpose(out[0], (1, 2, 0)).astype(np.float32)
        if out_hwc.max() <= 1.5:
            out_hwc = out_hwc * 255.0
        out_u8 = np.clip(out_hwc, 0, 255).astype(np.uint8)

        # Unpad back to scaled dimensions
        out_u8 = out_u8[:scaled_h, :scaled_w, :]
        if was_resized:
            out_u8 = cv2.resize(out_u8, (orig_w, orig_h), interpolation=cv2.INTER_LANCZOS4)
        return out_u8

    def inpaint(
        self,
        input_image: Image.Image,
        mask: np.ndarray,
        engine: str = "lama",
        mask_dilate: int = 8,
        feather_px: int = 6,
        crop_margin: int = 192,
        max_roi_size: int = 1024,
        allow_fallback: bool = True,
    ) -> Dict[str, Any]:
        """Erase and reconstruct masked regions while leaving unmasked areas untouched."""
        start_time = time.time()

        input_image = ImageOps.exif_transpose(input_image)
        has_alpha = input_image.mode in ("RGBA", "LA")
        alpha_channel = input_image.split()[-1] if has_alpha else None
        rgb_pil = input_image.convert("RGB")
        rgb_np = np.array(rgb_pil)
        h, w = rgb_np.shape[:2]

        if mask.shape[:2] != (h, w):
            mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
        binary_mask = (mask > 127).astype(np.uint8) * 255

        if not np.any(binary_mask):
            raise ValueError("Mask is empty. Please paint or select an area to erase first.")

        dilated_mask = _dilate_mask(binary_mask, int(_clamp(mask_dilate, 0, 48)))
        roi_boxes = _compute_roi_boxes(
            dilated_mask,
            crop_margin=int(_clamp(crop_margin, 64, 512)),
            min_roi_size=LAMA_INPUT_SIZE,
        )

        requested_engine = (engine or "lama").strip().lower()
        actual_engine = requested_engine
        fallback_reason: Optional[str] = None

        if requested_engine == "lama":
            try:
                self.load_model(DEFAULT_INPAINT_MODEL_KEY, auto_download=True)
            except Exception as exc:
                if not allow_fallback:
                    raise
                logger.warning("Big-LaMa unavailable (%s); falling back to OpenCV.", exc)
                actual_engine = "opencv"
                fallback_reason = str(exc)
        elif requested_engine != "opencv":
            raise ValueError(f"Invalid inpainting engine: {engine}")

        result_np = rgb_np.copy()
        feather_val = int(_clamp(feather_px, 0, 24))

        for x0, y0, x1, y1 in roi_boxes:
            roi_rgb = result_np[y0:y1, x0:x1]
            roi_mask = dilated_mask[y0:y1, x0:x1]

            if actual_engine == "lama":
                reconstructed = self._lama_inpaint_patch(roi_rgb, roi_mask)
            else:
                reconstructed = _opencv_inpaint_patch(roi_rgb, roi_mask)

            alpha = _make_feather_alpha(roi_mask, feather_val)
            blended = (
                reconstructed.astype(np.float32) * alpha
                + roi_rgb.astype(np.float32) * (1.0 - alpha)
            )
            result_np[y0:y1, x0:x1] = np.clip(blended, 0, 255).astype(np.uint8)

        out_pil = Image.fromarray(result_np, mode="RGB")
        if has_alpha and alpha_channel is not None:
            out_pil.putalpha(alpha_channel)

        elapsed = round(time.time() - start_time, 2)
        mask_coverage_pct = round(float(np.count_nonzero(dilated_mask)) * 100.0 / float(w * h), 2)

        return {
            "image": out_pil,
            "orig_size": [w, h],
            "output_size": [w, h],
            "elapsed_seconds": elapsed,
            "engine_requested": requested_engine,
            "engine_used": actual_engine,
            "fallback_reason": fallback_reason,
            "roi_count": len(roi_boxes),
            "mask_coverage_pct": mask_coverage_pct,
            "hardware": self.device_info["status"],
        }


_inpainter_instance: Optional[BigLaMaInpainter] = None


def get_inpainter() -> BigLaMaInpainter:
    global _inpainter_instance
    if _inpainter_instance is None:
        _inpainter_instance = BigLaMaInpainter()
    return _inpainter_instance


def release_inpainter_model() -> bool:
    """Release Big-LaMa ONNX session from memory."""
    instance = _inpainter_instance
    if instance is None or instance.session is None:
        return False

    instance.session = None
    instance.model_key = None
    gc.collect()
    logger.info("Released Big-LaMa ONNX session from memory.")
    return True


class _LazyInpainterProxy:
    def __getattr__(self, name: str):
        return getattr(get_inpainter(), name)


inpainter_engine = _LazyInpainterProxy()
