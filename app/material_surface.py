"""Resolve persisted surface-map choices into effective renderer inputs."""

from __future__ import annotations

import copy
import math
from typing import Any


SURFACE_SCHEMA_VERSION = 2
SURFACE_MODES = {"flat", "height", "normal", "combined"}
MAP_ROLES = ("base_color", "height", "normal", "noise")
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
    assets = _available_assets(material, shared_bump)
    supplied = material.get("surface")
    if supplied is None:
        has_height = assets["height"][1] is not None
        has_normal = assets["normal"][1] is not None
        mode = "combined" if has_height and has_normal else "height" if has_height else "normal" if has_normal else "flat"
        surface = {
            "schema_version": SURFACE_SCHEMA_VERSION,
            "mode": mode,
            "normal_strength": _number(params.get("bump"), "normal_strength", 0.35, 0.0, 1.0),
            "height_amount": _number(params.get("bump"), "height_amount", 0.35, 0.0, 1.0),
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
    return {**surface, "maps": effective_maps}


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
