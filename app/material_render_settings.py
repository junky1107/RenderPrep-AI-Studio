"""Versioned, bounded render settings for the material studio."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from app.config import BASE_DIR


SCENE_PRESETS_PATH = BASE_DIR / "app" / "static" / "studio" / "scene-presets.json"
SETTING_GROUPS = {"lighting", "color_management", "room_uv"}
LIGHTING_RANGES = {
    "key_power": (0.0, 3000.0), "key_size": (0.2, 12.0),
    "fill_power": (0.0, 1000.0), "fill_size": (0.2, 12.0),
    "rim_power": (0.0, 1000.0), "rim_size": (0.2, 12.0),
    "world_strength": (0.0, 1.5), "angle_degrees": (0.0, 360.0),
}
COLOR_MANAGEMENT_OPTIONS = {
    "view_transform": {"AgX", "Standard"},
    "look": {"AgX - Medium High Contrast", "AgX - Base Contrast", "None"},
}
COLOR_KEYS = {"key_color", "fill_color", "rim_color", "world_color"}
LIGHTING_KEYS = set(LIGHTING_RANGES) | COLOR_KEYS


class RenderSettingsError(ValueError):
    """Raised when render settings do not match the supported schema."""


def _preset(preset_id: str) -> dict[str, Any]:
    try:
        manifest = json.loads(SCENE_PRESETS_PATH.read_text(encoding="utf-8"))
        presets = manifest["presets"]
        selected = presets[preset_id]
        parent_id = selected.get("extends")
        if parent_id:
            parent = presets[parent_id]
            result = json.loads(json.dumps(parent))
            for key, value in selected.items():
                if key == "extends":
                    continue
                if isinstance(value, dict) and isinstance(result.get(key), dict):
                    result[key].update(value)
                else:
                    result[key] = value
            return result
        return selected
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise RenderSettingsError("Preset cảnh render không hợp lệ.") from exc


def _legacy_light_colors(preset_id: str) -> dict[str, list[float]]:
    # Keep the existing window_sun palette for old scene presets. The product
    # preset supplies explicit neutral colors in its own manifest entry.
    return {
        "key_color": [1.0, 0.83, 0.68],
        "fill_color": [0.78, 0.86, 1.0],
        "rim_color": [1.0, 0.9, 0.78],
    }


def _defaults(preset_id: str) -> dict[str, Any]:
    preset = _preset(preset_id)
    lights = preset.get("lights") or {}
    room = preset.get("room") or {}
    return {
        "schema_version": 1,
        "lighting": {
            "key_power": lights.get("key_power", 1100.0),
            "key_size": lights.get("key_size", 3.0),
            "key_color": lights.get("key_color", _legacy_light_colors(preset_id)["key_color"]),
            "fill_power": lights.get("fill_power", 450.0),
            "fill_size": lights.get("fill_size", 2.8),
            "fill_color": lights.get("fill_color", _legacy_light_colors(preset_id)["fill_color"]),
            "rim_power": lights.get("rim_power", 700.0),
            "rim_size": lights.get("rim_size", 2.0),
            "rim_color": lights.get("rim_color", _legacy_light_colors(preset_id)["rim_color"]),
            "world_color": lights.get("world_color", [0.32, 0.34, 0.38]),
            "world_strength": lights.get("world_strength", 0.28),
            "angle_degrees": lights.get("reference_angle_degrees", 75.0),
        },
        "color_management": dict(preset.get("color_management") or {
            "view_transform": "AgX", "look": "AgX - Medium High Contrast", "exposure": 0.0,
        }),
        "room_uv": {
            "repeat_u": room.get("room_repeat_u", 5.0),
            "repeat_v": room.get("room_repeat_v", 3.0),
        },
    }


def _number(value: Any, label: str, minimum: float, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RenderSettingsError(f"{label} phải là một số.")
    result = float(value)
    if not math.isfinite(result) or not minimum <= result <= maximum:
        raise RenderSettingsError(f"{label} phải nằm trong khoảng {minimum:g}–{maximum:g}.")
    return result


def _color(value: Any, label: str) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise RenderSettingsError(f"{label} cần đúng ba kênh màu.")
    return [_number(channel, label, 0.0, 1.0) for channel in value]


def normalize_render_settings(raw: dict[str, Any] | None, preset_id: str) -> dict[str, Any]:
    """Merge partial values with one known scene preset and validate every field."""
    result = _defaults(str(preset_id or ""))
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise RenderSettingsError("Thiết lập render phải là một đối tượng.")
    if set(raw) - (SETTING_GROUPS | {"schema_version"}):
        raise RenderSettingsError("Thiết lập render chứa trường không được hỗ trợ.")
    version = raw.get("schema_version", 1)
    if isinstance(version, bool) or version != 1:
        raise RenderSettingsError("Phiên bản thiết lập render không được hỗ trợ.")

    for group_name, values in raw.items():
        if group_name == "schema_version":
            continue
        if not isinstance(values, dict):
            raise RenderSettingsError(f"Nhóm {group_name} phải là một đối tượng.")
        defaults = result[group_name]
        if set(values) - set(defaults):
            raise RenderSettingsError(f"Nhóm {group_name} chứa trường không được hỗ trợ.")
        defaults.update(values)

    lighting = result["lighting"]
    for key, (minimum, maximum) in LIGHTING_RANGES.items():
        lighting[key] = _number(lighting[key], key, minimum, maximum)
    for key in COLOR_KEYS:
        lighting[key] = _color(lighting[key], key)

    color_management = result["color_management"]
    for key, allowed in COLOR_MANAGEMENT_OPTIONS.items():
        value = color_management.get(key)
        if value not in allowed:
            raise RenderSettingsError(f"{key} không nằm trong danh sách được hỗ trợ.")
    if color_management["view_transform"] == "Standard" and color_management["look"] != "None":
        raise RenderSettingsError("Tone mapping Standard chỉ hỗ trợ look None.")
    color_management["exposure"] = _number(color_management.get("exposure", 0.0), "exposure", -3.0, 3.0)

    room_uv = result["room_uv"]
    for key in ("repeat_u", "repeat_v"):
        room_uv[key] = _number(room_uv.get(key), key, 0.1, 12.0)
    return result
