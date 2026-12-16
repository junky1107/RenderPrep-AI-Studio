"""Resolve persisted surface-map choices into effective renderer inputs."""

from __future__ import annotations

import copy
import math
from typing import Any


SURFACE_SCHEMA_VERSION = 2
SURFACE_MODES = {"flat", "height", "normal", "combined"}
MAP_ROLES = ("base_color", "height", "normal", "noise")
MAP_UV_KEYS = {
    "repeat_u", "repeat_v", "rotation_degrees", "crop_center_u", "crop_center_v",
    "crop_size_u", "crop_size_v", "uv_channel",
}
COLOR_SPACES = {"srgb", "linear", "non_color"}
NORMAL_CONVENTIONS = {"unknown", "opengl", "directx"}


class MaterialSurfaceError(ValueError):
    """Raised when surface-map state cannot be interpreted safely."""


def _number(value: Any, label: str, default: float, minimum: float, maximum: float) -> float:
    if value is None:
        value = default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MaterialSurfaceError(f"{label} must be a number.")
    result = float(value)
    if not math.isfinite(result) or not minimum <= result <= maximum:
        raise MaterialSurfaceError(f"{label} must be between {minimum:g} and {maximum:g}.")
    return result


def _has_path(asset: Any) -> bool:
    return isinstance(asset, dict) and isinstance(asset.get("path"), str) and bool(asset["path"].strip())


def _map_interpretation(role: str, setting: dict) -> tuple[str, str | None]:
    default_color_space = "srgb" if role == "base_color" else "non_color"
    color_space = setting.get("color_space") or default_color_space
    if color_space not in COLOR_SPACES:
        raise MaterialSurfaceError(f"Color space for {role} is not supported.")
    convention = setting.get("normal_convention")
    if role == "normal":
        convention = convention or "unknown"
        if convention not in NORMAL_CONVENTIONS:
            raise MaterialSurfaceError("Normal map convention is not supported.")
    elif convention is not None:
        raise MaterialSurfaceError(f"Normal convention only applies to the normal map.")
    return color_space, convention


def _normalize_map_uv(uv: dict, role: str) -> dict:
    if set(uv) - MAP_UV_KEYS:
        raise MaterialSurfaceError(f"UV settings for {role} contain unsupported fields.")
    result = copy.deepcopy(uv)
    numeric_ranges = {
        "repeat_u": (0.1, 12.0), "repeat_v": (0.1, 12.0),
        "rotation_degrees": (-180.0, 180.0),
        "crop_center_u": (0.0, 1.0), "crop_center_v": (0.0, 1.0),
        "crop_size_u": (0.05, 1.0), "crop_size_v": (0.05, 1.0),
    }
    for key, (minimum, maximum) in numeric_ranges.items():
        if key in result:
            result[key] = _number(result[key], f"{role}.{key}", 1.0, minimum, maximum)
    if "uv_channel" in result:
        channel = result["uv_channel"]
        if isinstance(channel, bool) or not isinstance(channel, int) or not 1 <= channel <= 99:
            raise MaterialSurfaceError(f"UV channel for {role} must be an integer from 1 to 99.")
    return result


def _global_uv(params: dict) -> dict[str, float | int]:
    defaults = {
        "tiling_u": (params.get("tiling_u", params.get("tilingU")), 1.0, 0.1, 12.0),
        "tiling_v": (params.get("tiling_v", params.get("tilingV")), 1.0, 0.1, 12.0),
        "rotation_degrees": (params.get("rotation"), 0.0, -180.0, 180.0),
        "crop_center_u": (params.get("uv_crop_center_u", params.get("uvCropCenterU")), 0.5, 0.0, 1.0),
        "crop_center_v": (params.get("uv_crop_center_v", params.get("uvCropCenterV")), 0.5, 0.0, 1.0),
        "crop_size_u": (params.get("uv_crop_size_u", params.get("uvCropSizeU")), 1.0, 0.05, 1.0),
        "crop_size_v": (params.get("uv_crop_size_v", params.get("uvCropSizeV")), 1.0, 0.05, 1.0),
        "texture_scale": (params.get("texture_scale", params.get("textureScale")), 1.0, 1.0, 3.0),
    }
    result = {
        key: _number(value, key, fallback, minimum, maximum)
        for key, (value, fallback, minimum, maximum) in defaults.items()
    }
    raw_channel = params.get("uv_channel", 1)
    if isinstance(raw_channel, bool) or not isinstance(raw_channel, int) or not 1 <= raw_channel <= 99:
        raise MaterialSurfaceError("UV channel must be an integer from 1 to 99.")
    result["uv_channel"] = raw_channel
    return result


def _available_assets(material: dict, shared_bump: dict | None) -> dict[str, tuple[str | None, dict | None]]:
    bump = material.get("bump") if _has_path(material.get("bump")) else shared_bump
    bump_kind = str((bump or {}).get("map_kind") or "height").lower()
    normal = material.get("normal") if _has_path(material.get("normal")) else None
    height = bump if bump and bump_kind != "normal" else None
    normal_source = normal if normal else (bump if bump and bump_kind == "normal" else None)
    normal_role = "normal" if normal else ("shared_bump" if normal_source is shared_bump else "bump")
    bump_role = "shared_bump" if height is shared_bump else "bump"
    return {
        "base_color": ("base_color", material.get("base_color") if _has_path(material.get("base_color")) else None),
        "height": (bump_role if height else None, height),
        "normal": (normal_role if normal_source else None, normal_source),
        "noise": ("noise", material.get("noise") if _has_path(material.get("noise")) else None),
    }


def resolve_surface(material: dict, shared_bump: dict | None = None) -> dict:
    """Resolve legacy and v2 material records to explicit map connections.

    Legacy records retain their current behavior: height and normal are both
    enabled when both inputs exist. Once a v2 choice is saved, newly discovered
    assets do not silently change that choice.
    """
    if not isinstance(material, dict):
        raise MaterialSurfaceError("Material must be an object.")
    params = material.get("params") if isinstance(material.get("params"), dict) else {}
    global_uv = _global_uv(params)
    assets = _available_assets(material, shared_bump)
    supplied = material.get("surface")
    if supplied is None:
        has_height = assets["height"][1] is not None
        has_normal = assets["normal"][1] is not None
        mode = "combined" if has_height and has_normal else "height" if has_height else "normal" if has_normal else "flat"
        surface = {
            "schema_version": SURFACE_SCHEMA_VERSION,
            "mode": mode,
            "normal_strength": 1.0,
            "height_amount": 1.0,
            "height_distance_mm": _number(params.get("bump_distance_mm"), "height_distance_mm", 0.8, 0.0, 2.0),
            "maps": {
                "base_color": {"enabled": assets["base_color"][1] is not None, "uv": {}, "color_space": "srgb"},
                "height": {"enabled": has_height, "uv": {}, "color_space": "non_color"},
                "normal": {"enabled": has_normal, "uv": {}, "color_space": "non_color", "normal_convention": "unknown"},
                "noise": {"enabled": assets["noise"][1] is not None, "uv": {}, "color_space": "non_color"},
            },
        }
    else:
        if not isinstance(supplied, dict) or supplied.get("schema_version") != SURFACE_SCHEMA_VERSION:
            raise MaterialSurfaceError("Surface schema version is not supported.")
        mode = supplied.get("mode")
        if mode not in SURFACE_MODES:
            raise MaterialSurfaceError("Surface map mode is not supported.")
        raw_map_settings = supplied.get("maps", {})
        if not isinstance(raw_map_settings, dict) or set(raw_map_settings) - set(MAP_ROLES):
            raise MaterialSurfaceError("Surface map settings are invalid.")
        normalized_map_settings = {}
        for role in MAP_ROLES:
            setting = raw_map_settings.get(role, {})
            if not isinstance(setting, dict):
                raise MaterialSurfaceError(f"Surface settings for {role} are invalid.")
            enabled = setting.get("enabled")
            if enabled is not None and not isinstance(enabled, bool):
                raise MaterialSurfaceError(f"Surface enabled flag for {role} must be boolean.")
            uv = setting.get("uv", {})
            if not isinstance(uv, dict):
                raise MaterialSurfaceError(f"Surface UV settings for {role} are invalid.")
            uv = _normalize_map_uv(uv, role)
            color_space, normal_convention = _map_interpretation(role, setting)
            normalized_map_settings[role] = {
                "enabled": enabled,
                "uv": copy.deepcopy(uv),
                "color_space": color_space,
                "normal_convention": normal_convention,
            }
        surface = {
            "schema_version": SURFACE_SCHEMA_VERSION,
            "mode": mode,
            "normal_strength": _number(supplied.get("normal_strength"), "normal_strength", 0.35, 0.0, 1.0),
            "height_amount": _number(supplied.get("height_amount"), "height_amount", 0.35, 0.0, 1.0),
            "height_distance_mm": _number(supplied.get("height_distance_mm"), "height_distance_mm", 0.8, 0.0, 2.0),
            "maps": normalized_map_settings,
        }

    configured = surface["maps"]
    effective_maps = {}
    for role in MAP_ROLES:
        source_role, asset = assets[role]
        setting = configured[role]
        requested = setting["enabled"]
        if requested is None:
            requested = asset is not None
        if role == "height" and surface["mode"] not in {"height", "combined"}:
            requested = False
        elif role == "normal" and surface["mode"] not in {"normal", "combined"}:
            requested = False
        enabled = bool(requested and asset is not None)
        effective_maps[role] = {
            "enabled": enabled,
            "requested_enabled": bool(requested),
            "available": asset is not None,
            "source_role": source_role,
            "asset": asset if enabled else None,
            "uv": copy.deepcopy(setting["uv"]),
            "color_space": setting["color_space"],
            "normal_convention": setting.get("normal_convention"),
        }
    return {**surface, "maps": effective_maps, "default_uv": global_uv}


def resolve_map_uv(surface: dict, role: str, geometry_role: str) -> dict:
    """Resolve one map's UV transform, applying explicit map overrides only."""
    if role not in MAP_ROLES:
        raise MaterialSurfaceError(f"Map role {role} is not supported.")
    defaults = surface.get("default_uv") or _global_uv({})
    settings = surface.get("maps", {}).get(role) or {}
    override = settings.get("uv") or {}
    geometry = (surface.get("geometry_uv_defaults") or {}).get(geometry_role, {})
    if not isinstance(geometry, dict):
        raise MaterialSurfaceError(f"Geometry UV defaults for {geometry_role} are invalid.")
    repeat_u = _number(override.get("repeat_u", defaults["tiling_u"]), f"{role}.repeat_u", 1.0, 0.1, 12.0)
    repeat_v = _number(override.get("repeat_v", defaults["tiling_v"]), f"{role}.repeat_v", 1.0, 0.1, 12.0)
    geometry_repeat_u = _number(
        geometry.get(f"{role}_repeat_u", geometry.get("repeat_u")),
        f"{geometry_role}.{role}_repeat_u", 1.0, 0.1, 1000.0,
    )
    geometry_repeat_v = _number(
        geometry.get(f"{role}_repeat_v", geometry.get("repeat_v")),
        f"{geometry_role}.{role}_repeat_v", 1.0, 0.1, 1000.0,
    )
    rotation = _number(override.get("rotation_degrees", defaults["rotation_degrees"]), f"{role}.rotation_degrees", 0.0, -180.0, 180.0)
    rotation += _number(geometry.get("rotation_degrees"), f"{geometry_role}.rotation_degrees", 0.0, -360.0, 360.0)
    crop_center_u = _number(override.get("crop_center_u", defaults["crop_center_u"]), f"{role}.crop_center_u", 0.5, 0.0, 1.0)
    crop_center_v = _number(override.get("crop_center_v", defaults["crop_center_v"]), f"{role}.crop_center_v", 0.5, 0.0, 1.0)
    crop_size_u = _number(override.get("crop_size_u", defaults["crop_size_u"]), f"{role}.crop_size_u", 1.0, 0.05, 1.0)
    crop_size_v = _number(override.get("crop_size_v", defaults["crop_size_v"]), f"{role}.crop_size_v", 1.0, 0.05, 1.0)
    if crop_center_u < crop_size_u / 2 or crop_center_u > 1 - crop_size_u / 2:
        raise MaterialSurfaceError(f"Crop window for {role} lies outside the map U bounds.")
    if crop_center_v < crop_size_v / 2 or crop_center_v > 1 - crop_size_v / 2:
        raise MaterialSurfaceError(f"Crop window for {role} lies outside the map V bounds.")
    channel = override.get("uv_channel", defaults["uv_channel"])
    if isinstance(channel, bool) or not isinstance(channel, int) or not 1 <= channel <= 99:
        raise MaterialSurfaceError(f"UV channel for {role} must be an integer from 1 to 99.")
    texture_scale = defaults["texture_scale"]
    return {
        "repeat_u": geometry_repeat_u * repeat_u / texture_scale,
        "repeat_v": geometry_repeat_v * repeat_v / texture_scale,
        "rotation_degrees": rotation,
        "crop_center_u": crop_center_u,
        "crop_center_v": crop_center_v,
        "crop_size_u": crop_size_u,
        "crop_size_v": crop_size_v,
        "uv_channel": channel,
    }


def serialize_surface(surface: dict) -> dict:
    """Strip resolved file references before storing a material document."""
    result = {
        "schema_version": SURFACE_SCHEMA_VERSION,
        "mode": surface["mode"],
        "normal_strength": surface["normal_strength"],
        "height_amount": surface["height_amount"],
        "height_distance_mm": surface["height_distance_mm"],
        "maps": {},
    }
    for role in MAP_ROLES:
        item = surface["maps"].get(role) or {}
        result["maps"][role] = {
            "enabled": bool(item.get("requested_enabled", item.get("enabled"))),
            "uv": copy.deepcopy(item.get("uv") or {}),
            "color_space": item.get("color_space") or ("srgb" if role == "base_color" else "non_color"),
            "normal_convention": item.get("normal_convention") if role == "normal" else None,
        }
    return result
