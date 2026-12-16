"""ONNX Runtime DirectML 4K/8K AI Super-Resolution Engine.

Runs on NVIDIA, AMD, and Intel DirectX 12 GPUs via DmlExecutionProvider
with automatic CPUExecutionProvider fallback and zero PyTorch dependency.
"""

from __future__ import annotations

import gc
import logging
import os
import time
from typing import Any, Dict, Optional

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image

from app.color_fix import apply_color_mode, compute_color_fidelity
from app.config import (
    DEFAULT_MODEL_KEY,
    MODEL_REGISTRY,
    download_model,
    get_device_info,
)

logger = logging.getLogger("RenderPrep.Upscaler")


class AIUpscaler4K:
    def __init__(self):
        self.current_model_key: Optional[str] = None
        self.session: Optional[ort.InferenceSession] = None
        self.input_name: str = "input"
        self.model_scale: int = 4
        self.device_info = get_device_info()
        self.active_provider: str = "CPUExecutionProvider"
        logger.info(f"Initialized ONNX Upscaler on: {self.device_info['status']}")

    def load_model(self, model_key: str = DEFAULT_MODEL_KEY) -> ort.InferenceSession:
        """Load ONNX super-resolution model on DirectML GPU (fallback CPU)."""
        if model_key not in MODEL_REGISTRY:
            model_key = DEFAULT_MODEL_KEY

        if self.current_model_key == model_key and self.session is not None:
            return self.session

        # Release previous model before loading a new one to keep GPU memory tight
        if self.session is not None:
            self.session = None
            self.current_model_key = None
            gc.collect()

        model_path = download_model(model_key)
        logger.info(f"Loading ONNX model: {model_path.name}...")

        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        so.enable_mem_pattern = False  # Recommended for DirectML dynamic shapes
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL

        available = ort.get_available_providers()
        preferred = (
            ["DmlExecutionProvider", "CPUExecutionProvider"]
            if "DmlExecutionProvider" in available
            else ["CPUExecutionProvider"]
        )

        try:
            sess = ort.InferenceSession(str(model_path), sess_options=so, providers=preferred)
        except Exception as exc:
            logger.warning("DirectML session init failed (%s); falling back to CPU.", exc)
            so_cpu = ort.SessionOptions()
            so_cpu.intra_op_num_threads = max(1, os.cpu_count() or 4)
            sess = ort.InferenceSession(
                str(model_path), sess_options=so_cpu, providers=["CPUExecutionProvider"]
            )

        self.session = sess
        self.input_name = sess.get_inputs()[0].name
        self.model_scale = int(MODEL_REGISTRY[model_key].get("scale", 4))
        self.current_model_key = model_key
        active_list = sess.get_providers()
        self.active_provider = active_list[0] if active_list else "CPUExecutionProvider"
        logger.info(
            f"Loaded ONNX model {model_key} (Scale: {self.model_scale}x, Provider: {self.active_provider})"
        )
        return self.session

    def _run_tile(self, tile_nchw: np.ndarray) -> np.ndarray:
        assert self.session is not None
        out = self.session.run(None, {self.input_name: np.ascontiguousarray(tile_nchw, dtype=np.float32)})[0]
        return out

    def _tiled_inference(
        self,
        img_nchw: np.ndarray,
        tile_size: int = 256,
        tile_pad: int = 16,
        progress_callback=None,
    ) -> np.ndarray:
        """Tile-based inference with overlap padding to eliminate seams and cap GPU VRAM."""
        batch, channel, height, width = img_nchw.shape
        scale = self.model_scale

        if height <= tile_size and width <= tile_size:
            if progress_callback:
                progress_callback(1, 1)
            return self._run_tile(img_nchw)

        output_h = height * scale
        output_w = width * scale
        output = np.zeros((batch, channel, output_h, output_w), dtype=np.float32)

        tiles_x = (width + tile_size - 1) // tile_size
        tiles_y = (height + tile_size - 1) // tile_size
        total_tiles = tiles_x * tiles_y

        tile_idx = 0
        for y in range(tiles_y):
            for x in range(tiles_x):
                tile_idx += 1

                in_start_x = x * tile_size
                in_end_x = min(in_start_x + tile_size, width)
                in_start_y = y * tile_size
                in_end_y = min(in_start_y + tile_size, height)

                tile_w = in_end_x - in_start_x
                tile_h = in_end_y - in_start_y

                pad_x0 = max(in_start_x - tile_pad, 0)
                pad_x1 = min(in_end_x + tile_pad, width)
                pad_y0 = max(in_start_y - tile_pad, 0)
                pad_y1 = min(in_end_y + tile_pad, height)

                offset_x = in_start_x - pad_x0
                offset_y = in_start_y - pad_y0

                tile_in = img_nchw[:, :, pad_y0:pad_y1, pad_x0:pad_x1]
                tile_out = self._run_tile(tile_in)

                out_crop_x0 = offset_x * scale
                out_crop_x1 = (offset_x + tile_w) * scale
                out_crop_y0 = offset_y * scale
                out_crop_y1 = (offset_y + tile_h) * scale

                out_start_x = in_start_x * scale
                out_end_x = in_end_x * scale
                out_start_y = in_start_y * scale
                out_end_y = in_end_y * scale

                output[:, :, out_start_y:out_end_y, out_start_x:out_end_x] = tile_out[
                    :, :, out_crop_y0:out_crop_y1, out_crop_x0:out_crop_x1
                ]

                if progress_callback:
                    progress_callback(tile_idx, total_tiles)

        return output

    def _enhance_glass_and_crystal(self, img_rgb: np.ndarray) -> np.ndarray:
        """Crisp specular highlights & optical glass micro-contrast without color drift."""
        ycrcb = cv2.cvtColor(img_rgb, cv2.COLOR_RGB2YCrCb)
        y, cr, cb = cv2.split(ycrcb)
        y_float = y.astype(np.float32)

        blur_micro = cv2.GaussianBlur(y_float, (0, 0), 1.0)
        detail_micro = y_float - blur_micro

        blur_edge = cv2.GaussianBlur(y_float, (0, 0), 2.5)
        detail_edge = y_float - blur_edge

        highlight_mask = np.clip((y_float - 175.0) / 80.0, 0.0, 1.0)
        specular_boost = 1.0 + highlight_mask * 0.45

        y_enhanced = y_float + (detail_micro * 0.42 + detail_edge * 0.18) * specular_boost
        y_enhanced = np.clip(y_enhanced, 0, 255).astype(np.uint8)

        merged = cv2.merge([y_enhanced, cr, cb])
        return cv2.cvtColor(merged, cv2.COLOR_YCrCb2RGB)

    def _compute_target_dimensions(
        self, orig_w: int, orig_h: int, target_mode: str, custom_scale: float = 4.0
    ):
        max_dim = max(orig_w, orig_h)
        if target_mode == "8k":
            target_max = 7680
            scale_factor = target_max / max_dim
            return int(round(orig_w * scale_factor)), int(round(orig_h * scale_factor))
        if target_mode == "4k":
            target_max = 3840
            scale_factor = target_max / max_dim
            return int(round(orig_w * scale_factor)), int(round(orig_h * scale_factor))
        if target_mode == "2k":
            target_max = 2560
            scale_factor = target_max / max_dim
            return int(round(orig_w * scale_factor)), int(round(orig_h * scale_factor))
        if target_mode == "4x":
            return orig_w * 4, orig_h * 4
        if target_mode == "2x":
            return orig_w * 2, orig_h * 2
        if target_mode == "custom":
            s = max(1.0, min(custom_scale, 8.0))
            return int(round(orig_w * s)), int(round(orig_h * s))
        return orig_w * 4, orig_h * 4

    def upscale(
        self,
        input_image: Image.Image,
        model_key: str = DEFAULT_MODEL_KEY,
        target_mode: str = "4k",
        color_mode: str = "ycbcr",
        custom_scale: float = 4.0,
        tile_size: int = 256,
        progress_callback=None,
        glass_enhancement: bool = True,
    ) -> Dict[str, Any]:
        """Run full AI super-resolution + Zero Color Drift pipeline."""
        start_time = time.time()

        if input_image.mode != "RGB":
            input_image = input_image.convert("RGB")

        orig_np = np.array(input_image)
        orig_h, orig_w = orig_np.shape[:2]

        target_w, target_h = self._compute_target_dimensions(orig_w, orig_h, target_mode, custom_scale)
        logger.info(
            f"Starting ONNX upscale: {orig_w}x{orig_h} -> {target_w}x{target_h} "
            f"(Model: {model_key}, Target: {target_mode}, Glass: {glass_enhancement})"
        )

        self.load_model(model_key)

        work_np = orig_np
        work_h, work_w = orig_h, orig_w
        if max(work_w, work_h) > 2500 and target_mode == "4k":
            pre_scale = 2000.0 / max(work_w, work_h)
            work_w = int(work_w * pre_scale)
            work_h = int(work_h * pre_scale)
            work_np = cv2.resize(orig_np, (work_w, work_h), interpolation=cv2.INTER_AREA)

        img_float = work_np.astype(np.float32) / 255.0
        img_nchw = np.transpose(img_float, (2, 0, 1))[None, :, :, :]

        effective_tile = tile_size
        if target_mode == "8k":
            effective_tile = min(tile_size, 192)

        out_nchw = self._tiled_inference(
            img_nchw,
            tile_size=effective_tile,
            tile_pad=16,
            progress_callback=progress_callback,
        )

        sr_float = np.transpose(out_nchw[0], (1, 2, 0))
        sr_rgb = np.clip(sr_float * 255.0, 0, 255).astype(np.uint8)

        sr_h, sr_w = sr_rgb.shape[:2]
        if sr_w != target_w or sr_h != target_h:
            interp = cv2.INTER_AREA if (sr_w > target_w or sr_h > target_h) else cv2.INTER_LANCZOS4
            sr_rgb = cv2.resize(sr_rgb, (target_w, target_h), interpolation=interp)

        final_rgb = apply_color_mode(orig_np, sr_rgb, mode=color_mode)

        if glass_enhancement:
            final_rgb = self._enhance_glass_and_crystal(final_rgb)

        color_stats = compute_color_fidelity(orig_np, final_rgb)
        elapsed = time.time() - start_time
        logger.info(
            f"Completed ONNX upscale in {elapsed:.2f}s | Color fidelity: {color_stats['fidelity_percentage']}%"
        )

        final_pil = Image.fromarray(final_rgb)
        return {
            "image": final_pil,
            "orig_size": [orig_w, orig_h],
            "output_size": [target_w, target_h],
            "elapsed_seconds": round(elapsed, 2),
            "color_stats": color_stats,
            "model_used": model_key,
            "color_mode": color_mode,
        }


_upscaler_instance: Optional[AIUpscaler4K] = None


def get_upscaler() -> AIUpscaler4K:
    global _upscaler_instance
    if _upscaler_instance is None:
        _upscaler_instance = AIUpscaler4K()
    return _upscaler_instance


def release_upscaler_model() -> bool:
    """Release the loaded ONNX upscaler session so Blender Cycles has full GPU memory."""
    instance = _upscaler_instance
    if instance is None or instance.session is None:
        return False

    instance.session = None
    instance.current_model_key = None
    gc.collect()
    logger.info("Released ONNX upscaler session from GPU memory.")
    return True


class _LazyUpscalerProxy:
    def __getattr__(self, name: str):
        return getattr(get_upscaler(), name)


upscaler_engine = _LazyUpscalerProxy()
