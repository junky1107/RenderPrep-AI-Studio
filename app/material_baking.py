"""Non-destructive PBR map baking for material-library packages."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

MAX_BAKE_PIXELS = 16_777_216
_UNRESOLVED_D5 = (
    "ior", "thin_shell", "anisotropy", "aniso_rot", "translucency",
    "refract_amount", "caustics", "dispersion", "clearcoat", "clearcoat_rough", "clearcoat_ior",
)


def _finite_parameter(params: dict[str, Any], name: str, default: float, low: float, high: float) -> float:
    value = params.get(name, default)
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Thông số {name} không phải số hợp lệ.") from exc
    if not math.isfinite(result) or not low <= result <= high:
        raise ValueError(f"Thông số {name} nằm ngoài khoảng hỗ trợ.")
    return result


def _source_image(material: dict[str, Any], slot: str) -> Image.Image | None:
    data = material.get(slot) if isinstance(material.get(slot), dict) else {}
    raw_path = data.get("path")
    if not raw_path:
        return None
    source = Path(str(raw_path)).expanduser().resolve(strict=True)
    if not source.is_file():
        raise ValueError(f"Không tìm thấy map {slot}.")
    with Image.open(source) as opened:
        opened.load()
        return opened.copy()


def _bounded_size(width: int, height: int, profile: dict[str, Any]) -> tuple[int, int]:
    max_edge = int(profile.get("max_edge", 8192))
    if not 1 <= max_edge <= 16384:
        raise ValueError("Giới hạn kích thước map bake không hợp lệ.")
    scale = min(1.0, max_edge / max(width, height), math.sqrt(MAX_BAKE_PIXELS / (width * height)))
    return max(1, round(width * scale)), max(1, round(height * scale))


def _save_png(image: Image.Image, output: Path, profile: dict[str, Any]) -> Path:
    width, height = _bounded_size(image.width, image.height, profile)
    if (width, height) != image.size:
        image = image.resize((width, height), Image.Resampling.LANCZOS)
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, format="PNG", optimize=True)
    return output.resolve()


def _base_level_lut(level: float) -> list[int]:
    lookup = []
    for value in range(256):
        srgb = value / 255.0
        linear = srgb / 12.92 if srgb <= 0.04045 else ((srgb + 0.055) / 1.055) ** 2.4
        linear *= level
        out = 12.92 * linear if linear <= 0.0031308 else (1.055 * (linear ** (1 / 2.4)) - 0.055)
        lookup.append(max(0, min(255, round(out * 255))))
    return lookup


def _scalar_image(image: Image.Image, scalar: float) -> Image.Image:
    data = image.convert("L")
    lookup = [max(0, min(255, round(value * scalar))) for value in range(256)]
    return data.point(lookup)


def bake_material_maps(material: dict[str, Any], target_profile: dict[str, Any], destination: Path) -> dict[str, Any]:
    """Bake Level/Noise for PBR interchange, preserving source files untouched.

    `target_profile` may set a portable `max_edge`; only image-channel operations
    representable in metallic/roughness PBR are baked. Physical controls remain
    in `unresolved_parameters` for a target-specific report.
    """
    if not isinstance(material, dict) or not isinstance(target_profile, dict):
        raise ValueError("Material và target profile phải là object.")
    target_name = str(target_profile.get("target", "d5_pbr")).lower()
    if target_name not in {"d5", "d5_pbr"}:
        raise ValueError("PBR bake hiện chỉ hỗ trợ profile D5.")
    params = material.get("params") if isinstance(material.get("params"), dict) else {}
    level = _finite_parameter(params, "level", 1.0, 0.0, 1.0)
    roughness = _finite_parameter(params, "roughness", 0.3, 0.0, 1.0)
    opacity = _finite_parameter(params, "opacity", 1.0, 0.0, 1.0)
    noise_target = str(params.get("noise_target", "refraction"))
    if noise_target not in {"refraction", "roughness", "ior", "displacement", "opacity", "none"}:
        raise ValueError("noise_target không hợp lệ.")

    output_root = Path(destination).expanduser().resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    def safe_component(value: Any) -> str:
        cleaned = re.sub(r"[^\w.-]+", "_", str(value or "")).strip("_.-")
        return cleaned or "Material"

    safe_name = safe_component(material.get("custom_name") or material.get("id"))[:80]
    safe_id = safe_component(material.get("id"))[:48]
    asset_prefix = safe_component(target_profile.get("asset_prefix", ""))
    stem = f"{asset_prefix}_{safe_id}_{safe_name}" if target_profile.get("asset_prefix") else f"{safe_id}_{safe_name}"
    maps: dict[str, str] = {}
    baked_operations: list[str] = []

    base = _source_image(material, "base_color")
    if base is not None:
        rgba = base.convert("RGBA")
        red, green, blue, alpha = rgba.split()
        lookup = _base_level_lut(level)
        baked_base = Image.merge("RGBA", (red.point(lookup), green.point(lookup), blue.point(lookup), alpha))
        path = _save_png(baked_base, output_root / f"{stem}_basecolor.png", target_profile)
        maps["base_color"] = str(path)
        if level != 1.0:
            baked_operations.append("base_color_level")
        base.close()

    noise = _source_image(material, "noise")
    if noise_target == "roughness":
        roughness_source = _scalar_image(noise, roughness) if noise is not None else Image.new("L", (512, 512), round(roughness * 255))
        path = _save_png(roughness_source, output_root / f"{stem}_roughness.png", target_profile)
        maps["roughness"] = str(path)
        baked_operations.append("noise_target_roughness" if noise is not None else "roughness_scalar")
        if noise is not None:
            roughness_source.close()
    else:
        constant = Image.new("L", (512, 512), round(roughness * 255))
        maps["roughness"] = str(_save_png(constant, output_root / f"{stem}_roughness.png", target_profile))
        baked_operations.append("roughness_scalar")
        constant.close()

    if noise_target == "opacity" and noise is None and opacity < 1.0:
        opacity_map = Image.new("L", (512, 512), round(opacity * 255))
        maps["opacity"] = str(_save_png(opacity_map, output_root / f"{stem}_opacity.png", target_profile))
        baked_operations.append("opacity_scalar")
        opacity_map.close()

    if noise is not None:
        if noise_target == "opacity":
            opacity_map = _scalar_image(noise, opacity)
            maps["opacity"] = str(_save_png(opacity_map, output_root / f"{stem}_opacity.png", target_profile))
            baked_operations.append("noise_target_opacity")
            opacity_map.close()
        elif noise_target == "displacement":
            height_map = noise.convert("L")
            maps["height"] = str(_save_png(height_map, output_root / f"{stem}_height.png", target_profile))
            maps["noise_source"] = str(_save_png(height_map, output_root / f"{stem}_noise_source.png", target_profile))
            height_map.close()
        else:
            maps["noise_source"] = str(_save_png(noise.convert("RGB"), output_root / f"{stem}_noise_source.png", target_profile))
        noise.close()

    unresolved = list(_UNRESOLVED_D5)
    bump_data = material.get("bump") if isinstance(material.get("bump"), dict) else {}
    normal_data = material.get("normal") if isinstance(material.get("normal"), dict) else {}
    for slot, data in (("bump", bump_data), ("normal", normal_data)):
        if not data.get("path"):
            continue
        source_path = Path(str(data["path"])).expanduser().resolve(strict=True)
        if not source_path.is_file():
            raise ValueError(f"Không tìm thấy map {slot}.")
        if slot == "bump" and str(data.get("map_kind") or "height") == "normal":
            if normal_data.get("path"):
                maps["alternate_normal"] = str(source_path)
                unresolved.append("multiple_normal_maps")
            else:
                maps["normal"] = str(source_path)
        else:
            maps[slot] = str(source_path)

    if noise_target in {"refraction", "ior"}:
        unresolved.append(f"noise_target:{noise_target}")
    if noise_target == "displacement":
        unresolved.append("displacement_silhouette")
    if "bump" in maps and "normal" in maps:
        unresolved.append("combine_bump_and_normal")
    if bump_data.get("path"):
        unresolved.append("bump_amount")
    if opacity < 1.0 and noise_target != "opacity":
        unresolved.append("opacity_scalar")
    return {
        "maps": maps,
        "baked_operations": baked_operations,
        "unresolved_parameters": sorted(set(unresolved)),
        "profile": target_name,
        "source_maps_preserved": True,
        "max_pixels": MAX_BAKE_PIXELS,
    }
