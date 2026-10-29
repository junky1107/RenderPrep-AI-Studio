"""Quality profiles for the settled Cycles material preview."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from app.config import BASE_DIR


QUALITY_CONFIG_PATH = BASE_DIR / "app" / "static" / "studio" / "scene-presets.json"
MAX_PREVIEW_PIXELS = 16_777_216


class QualityProfileError(ValueError):
    """Raised when a preview quality profile or size is invalid."""


def _profiles() -> dict[str, Any]:
    try:
        config = json.loads(QUALITY_CONFIG_PATH.read_text(encoding="utf-8"))
        profiles = config.get("quality_profiles")
    except (OSError, json.JSONDecodeError) as exc:
        raise QualityProfileError("Không đọc được cấu hình chất lượng preview.") from exc
    if not isinstance(profiles, dict):
        raise QualityProfileError("Thiếu cấu hình quality profile.")
    return profiles


def resolve_quality(
    profile: str,
    width: int,
    height: int,
    device_caps: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve a preview profile, preserving aspect while respecting memory caps."""
    profiles = _profiles()
    config = profiles.get(str(profile))
    if not isinstance(config, dict):
        raise QualityProfileError("Quality profile không hợp lệ.")
    try:
        requested_width = int(width)
        requested_height = int(height)
    except (TypeError, ValueError, OverflowError) as exc:
        raise QualityProfileError("Kích thước preview không hợp lệ.") from exc
    if requested_width < 1 or requested_height < 1:
        raise QualityProfileError("Kích thước preview phải lớn hơn 0.")

    max_edge = int(config["max_edge"])
    max_samples = int(config["max_samples"])
    min_samples = int(config["min_samples"])
    noise_threshold = float(config["noise_threshold"])
    vram_gb = None
    if isinstance(device_caps, dict):
        try:
            candidate = float(device_caps.get("vram_gb"))
        except (TypeError, ValueError, OverflowError):
            candidate = float("nan")
        if math.isfinite(candidate) and candidate > 0:
            vram_gb = candidate
    if vram_gb is not None and vram_gb < 6:
        max_edge = min(max_edge, int(profiles["fast"]["max_edge"]))
        max_samples = min(max_samples, int(profiles["fast"]["max_samples"]))
        min_samples = min(min_samples, int(profiles["fast"]["min_samples"]))
        noise_threshold = max(noise_threshold, float(profiles["fast"]["noise_threshold"]))

    pixel_scale = math.sqrt(MAX_PREVIEW_PIXELS / (requested_width * requested_height))
    scale = min(1.0, max_edge / max(requested_width, requested_height), pixel_scale)
    resolved_width = max(1, int(round(requested_width * scale)))
    resolved_height = max(1, int(round(requested_height * scale)))
    min_samples = min(min_samples, max_samples)
    return {
        "profile": str(profile),
        "width": resolved_width,
        "height": resolved_height,
        "max_samples": max_samples,
        "samples": max_samples,
        "min_samples": min_samples,
        "noise_threshold": noise_threshold,
        "denoise": True,
        "denoiser": "OPENIMAGEDENOISE",
        "denoising_prefilter": "ACCURATE",
        "denoising_quality": "HIGH",
        "vram_gb": vram_gb,
    }
