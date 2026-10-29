"""Per-target material conversion coverage and honest verification reports."""

from __future__ import annotations

import math
from typing import Any


CONVERSION_PARAMETERS = (
    "base_color", "level", "roughness", "bump", "normal", "ior", "texture_scale",
    "metalness", "thin_shell", "anisotropy", "aniso_rot", "translucency",
    "refract_amount", "caustics", "dispersion", "clearcoat", "clearcoat_rough",
    "clearcoat_ior", "opacity", "noise", "noise_target",
)
_TARGETS = {"corona", "vray_3dsmax", "sketchup_vray", "d5"}
_MISSING = object()
_NUMERIC_LIMITS = {
    "level": (0.0, 1.0), "roughness": (0.0, 1.0), "bump": (0.0, 1.0),
    "ior": (0.0, 3.0), "texture_scale": (1.0, 3.0), "metalness": (0.0, 1.0),
    "anisotropy": (0.0, 1.0), "aniso_rot": (0.0, 360.0), "translucency": (0.0, 1.0),
    "refract_amount": (0.0, 1.0), "dispersion": (10.0, 100.0), "clearcoat": (0.0, 1.0),
    "clearcoat_rough": (0.0, 1.0), "clearcoat_ior": (1.0, 3.0), "opacity": (0.0, 1.0),
}


def _source_values(material: dict[str, Any]) -> dict[str, Any]:
    params = material.get("params") if isinstance(material.get("params"), dict) else {}
    values = {key: params.get(key, _MISSING) for key in CONVERSION_PARAMETERS}
    maps: dict[str, str | None] = {}
    map_kinds: dict[str, str] = {}
    for key in ("base_color", "bump", "normal", "noise"):
        slot = material.get(key) if isinstance(material.get(key), dict) else {}
        maps[key] = slot.get("name") or None
        default_kind = "normal" if key == "normal" else "height" if key == "bump" else "color" if key == "base_color" else "scalar"
        map_kinds[key] = str(slot.get("map_kind") or default_kind)
        # Bump strength is a numeric parameter; the map itself is kept separately.
        if key != "bump":
            values[key] = maps[key]
    for key, default in {
        "level": 1.0, "roughness": 0.3, "bump": 0.35, "ior": 1.52,
        "texture_scale": 1.0, "metalness": 0.0, "thin_shell": False,
        "anisotropy": 0.0, "aniso_rot": 0.0, "translucency": 0.0,
        "refract_amount": 0.0, "caustics": False, "dispersion": 40.0,
        "clearcoat": 0.0, "clearcoat_rough": 0.2, "clearcoat_ior": 1.52,
        "opacity": 1.0, "noise_target": "refraction",
    }.items():
        if values[key] is _MISSING:
            values[key] = default
    for key in _NUMERIC_LIMITS:
        try:
            value = float(values[key])
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"Giá trị {key} phải là số.") from exc
        if not math.isfinite(value):
            raise ValueError(f"Giá trị {key} phải là số hữu hạn.")
        values[key] = value
    values["_maps"] = maps
    values["_map_kinds"] = map_kinds
    return values


def _bump_source(values: dict[str, Any]) -> dict[str, Any]:
    return {"strength": values["bump"], "map": values["_maps"]["bump"],
            "map_kind": values["_map_kinds"]["bump"]}


def _result(source_value: Any, target_value: Any, method: str, reason: str) -> dict[str, Any]:
    return {
        "source_value": source_value,
        "target_value": target_value,
        "method": method,
        "reason": reason,
        "verification": "generated",
    }


def convert_material(material: dict[str, Any], target: str, target_profile: str | None = None) -> dict[str, Any]:
    """Describe every source control's target mapping without claiming host validation.

    This function reports what the package generator actually emits. Native host
    import/render remains unverified until its validation harness has run there.
    """
    if not isinstance(material, dict):
        raise ValueError("Material phải là object.")
    target = str(target or "").strip().lower()
    if target == "sketchup":
        target = "sketchup_vray"
    if target not in _TARGETS:
        raise ValueError("Target renderer không được hỗ trợ.")
    params = material.get("params") if isinstance(material.get("params"), dict) else {}
    source_model = "legacy" if params.get("corona_model") == "legacy" else "physical"
    profile = str(target_profile or (source_model if target == "corona" else target))
    if target == "corona" and profile not in {"physical", "legacy"}:
        raise ValueError("Corona profile phải là physical hoặc legacy.")
    values = _source_values(material)
    out_of_range = {
        key: values[key]
        for key, (minimum, maximum) in _NUMERIC_LIMITS.items()
        if not minimum <= float(values[key]) <= maximum
    }
    results: dict[str, dict[str, Any]] = {}

    if target == "corona":
        model = profile
        physical_fields = {
            "level": (values["level"], "baseLevel"),
            "roughness": (values["roughness"], "baseRoughness"),
            "ior": (values["ior"], "baseIor"),
            "metalness": (values["metalness"], "metalness"),
            "thin_shell": (values["thin_shell"], "thinShell"),
            "anisotropy": (values["anisotropy"], "baseAnisotropy"),
            "aniso_rot": (values["aniso_rot"], "baseAnisotropyRotation"),
            "translucency": (values["translucency"], "translucencyFraction"),
            "refract_amount": (values["refract_amount"], "refractionAmount"),
            "caustics": (values["caustics"], "refractionCaustics"),
            "dispersion": (values["dispersion"], "refractionDispersion"),
            "clearcoat": (values["clearcoat"], "clearcoatAmount"),
            "clearcoat_rough": (values["clearcoat_rough"], "clearcoatRoughness"),
            "clearcoat_ior": (values["clearcoat_ior"], "clearcoatIor"),
            "opacity": (values["opacity"], "opacityLevel"),
        }
        legacy_fields = {
            "level": (values["level"], "levelDiffuse"),
            "roughness": (1.0 - float(values["roughness"]), "reflectGlossiness"),
            "ior": (values["ior"], "fresnelIor"),
            "refract_amount": (values["refract_amount"], "levelRefract"),
            "opacity": (values["opacity"], "levelOpacity"),
        }
        fields = physical_fields if model == "physical" else legacy_fields
        for key, (target_value, property_name) in fields.items():
            reason = f"Gán {property_name} trong script Corona {model.title()}."
            method = "approximate" if key == "roughness" and model == "legacy" else "direct"
            if key == "roughness" and model == "legacy":
                reason = "Đổi roughness thành reflectGlossiness = 1 - roughness."
            results[key] = _result(values[key], target_value, method, reason)
        method = "direct" if values["base_color"] else "unsupported"
        results["base_color"] = _result(values["base_color"], "baseTexmap/texmapDiffuse" if values["base_color"] else None, method,
                                         "Map được đóng gói và nối bằng script Corona." if values["base_color"] else "Vật liệu không có map này.")
        has_normal = bool(values["normal"] or (values["_maps"]["bump"] and values["_map_kinds"]["bump"] == "normal"))
        normal_source = values["normal"] or (values["_maps"]["bump"] if has_normal else None)
        results["normal"] = _result(normal_source, "CoronaNormal" if has_normal else None, "direct" if has_normal else "unsupported",
                                     "Map được nối qua CoronaNormal." if has_normal else "Vật liệu không có normal map.")
        bump_slot = "baseBumpTexmap" if model == "physical" else "texmapBump"
        bump_map = values["_maps"]["bump"]
        bump_source = _bump_source(values)
        results["bump"] = _result(
            bump_source,
            {"slot": bump_slot, "strength": values["bump"]} if bump_map else None,
            "direct" if bump_map else "unsupported",
            "Gắn height/normal map vào cổng bump Corona và giữ strength riêng." if bump_map else "Strength được lưu, nhưng chưa có bump map để áp dụng.",
        )
        scale = float(values["texture_scale"])
        results["texture_scale"] = _result(values["texture_scale"], 1.0 / scale if scale > 0 else None, "approximate",
                                           "Chuyển scale tương đối thành UV repeat; chưa biết kích thước vật lý của map.")
        target = values["noise_target"]
        supported_noise = {"refraction", "roughness", "ior", "opacity", "none"}
        noise_ok = target in supported_noise or (target == "displacement" and model == "physical")
        noise_map_method = "direct" if values["noise"] and noise_ok else "unsupported"
        noise_target_value = None if target == "none" else target if noise_ok else None
        results["noise_target"] = _result(target, noise_target_value,
                                          "direct" if noise_ok else "unsupported",
                                          "Không nối Noise theo lựa chọn người dùng." if target == "none" else "Nối vào cổng đã chọn." if noise_ok else "Corona Legacy displacement cần gắn qua modifier riêng.")
        results["noise"] = _result(values["noise"], noise_target_value if values["noise"] and noise_ok else None,
                                   noise_map_method,
                                   "Noise map được giữ nhưng để rời theo lựa chọn người dùng." if target == "none" and noise_map_method == "direct" else "Noise map được nối đúng cổng Corona đã chọn." if noise_map_method == "direct" else "Map được giữ trong gói nhưng cổng chưa được tạo.")
        if model == "legacy":
            for key in ("metalness", "thin_shell", "anisotropy", "aniso_rot", "translucency", "caustics", "dispersion", "clearcoat", "clearcoat_rough", "clearcoat_ior"):
                results[key] = _result(values[key], None, "unsupported", f"Corona Legacy adapter không xuất {key}.")

    elif target == "vray_3dsmax":
        results["base_color"] = _result(values["base_color"], "texmap_diffuse", "direct", "Bitmap diffuse được nối trong MAXScript.")
        results["level"] = _result(values["level"], "diffuse multiplier", "approximate", "Được gộp vào diffuse color; host render chưa hiệu chuẩn.")
        roughness_has_map = values["noise_target"] == "roughness" and bool(values["noise"])
        results["roughness"] = _result(values["roughness"], 1.0 - float(values["roughness"]),
                                        "approximate" if roughness_has_map else "direct",
                                        "Scalar đổi thành reflect_glossiness = 1 - roughness; Noise map được đảo một lần và có thể thay scalar trong host.")
        results["ior"] = _result(values["ior"], values["ior"], "direct", "Gán Fresnel reflection_ior trong MAXScript.")
        has_normal = bool(values["normal"] or (values["_maps"]["bump"] and values["_map_kinds"]["bump"] == "normal"))
        normal_source = values["normal"] or (values["_maps"]["bump"] if has_normal else None)
        results["normal"] = _result(normal_source, "VRayNormalMap" if has_normal else None, "approximate" if has_normal else "unsupported", "Cần kiểm tra convention normal và host version." if has_normal else "Vật liệu không có normal map.")
        scale = float(values["texture_scale"])
        results["texture_scale"] = _result(values["texture_scale"], 1.0 / scale if scale > 0 else None, "approximate", "UV repeat tương đối; chưa biết world scale của map.")
        bump_source = _bump_source(values)
        bump_map = values["_maps"]["bump"]
        results["bump"] = _result(
            bump_source,
            {"slot": "texmap_bump", "strength": values["bump"]} if bump_map else None,
            "approximate" if bump_map else "unsupported",
            "MAXScript gán bump map và strength; hệ đơn vị chưa được hiệu chuẩn bằng render V-Ray." if bump_map else "Strength được lưu, nhưng chưa có bump map để áp dụng.",
        )
        selected = str(values["noise_target"])
        supported = {"refraction", "roughness", "ior", "opacity", "none"}
        route_supported = selected in supported
        route_method = "approximate" if route_supported and selected == "roughness" else "direct" if route_supported else "unsupported"
        results["noise_target"] = _result(
            selected,
            None if selected == "none" else selected if route_supported else None,
            route_method,
            "Không nối Noise theo lựa chọn người dùng." if selected == "none" else "Map thay scalar roughness và cần xác nhận trong host." if selected == "roughness" else "MAXScript có property probe cho cổng đã chọn." if route_supported else "V-Ray adapter không sinh cổng Noise đã chọn.",
        )
        if not values["noise"]:
            results["noise"] = _result(None, None, "unsupported", "Vật liệu không có Noise map để nối.")
        elif selected == "none":
            results["noise"] = _result(values["noise"], None, "direct", "Noise map được giữ trong gói nhưng để rời theo lựa chọn người dùng.")
        elif route_supported:
            method = "approximate" if selected == "roughness" else "direct"
            reason = "Map roughness được đảo thành glossiness; scalar roughness chưa được nhân vào map trong MAXScript." if method == "approximate" else "Noise map được nối vào cổng V-Ray đang sinh."
            results["noise"] = _result(values["noise"], selected, method, reason)
        else:
            results["noise"] = _result(values["noise"], None, "unsupported", "V-Ray adapter không sinh cổng Noise đã chọn.")
        results["metalness"] = _result(values["metalness"], values["metalness"], "direct", "Gán Metalness qua property probe; host chưa được kiểm tra.")
        results["refract_amount"] = _result(values["refract_amount"], values["refract_amount"], "approximate", "Ánh xạ vào màu Refraction; cần render trong V-Ray để hiệu chuẩn energy preservation.")
        results["opacity"] = _result(values["opacity"], values["opacity"], "approximate", "Ánh xạ scalar thành opacity color; cần kiểm tra ảnh hưởng phản xạ trong phiên bản host.")
        for key in ("thin_shell", "anisotropy", "aniso_rot", "translucency", "caustics", "dispersion", "clearcoat", "clearcoat_rough", "clearcoat_ior"):
            results[key] = _result(values[key], None, "unsupported", f"V-Ray MAXScript adapter hiện chưa gán {key}.")

    elif target == "sketchup_vray":
        results["base_color"] = _result(values["base_color"], "SketchUp material texture", "direct", "Ruby script nạp Base Color vào vật liệu SketchUp.")
        scale = float(values["texture_scale"])
        results["texture_scale"] = _result(values["texture_scale"], 1200.0 * scale, "approximate", "Kích thước mặc định 1200×2400 mm được giả định khi không có world scale map.")
        for key in CONVERSION_PARAMETERS:
            if key not in results:
                source_value = _bump_source(values) if key == "bump" else values[key]
                results[key] = _result(source_value, None, "unsupported", "Ruby fallback chỉ tạo vật liệu SketchUp cơ bản; phần V-Ray native chưa được kiểm chứng.")

    else:  # D5 PBR batch preparation
        results["base_color"] = _result(values["base_color"], "basecolor_baked", "baked" if values["base_color"] else "unsupported",
                                         "Bake Level vào map màu trong không gian tuyến tính." if values["base_color"] else "Thiếu Base Color để tạo map PBR.")
        has_base_color = bool(values["base_color"])
        results["level"] = _result(values["level"], 1.0 if has_base_color else None,
                                    "baked" if has_base_color else "unsupported",
                                    "Level được bake vào Base Color trong không gian tuyến tính." if has_base_color else "Không có Base Color để bake Level.")
        results["roughness"] = _result(values["roughness"], "roughness_baked", "baked", "Tạo map roughness từ scalar và nhân Noise nếu Noise nối vào roughness.")
        results["bump"] = _result(_bump_source(values), None, "unsupported", "Batch import PBR không áp scalar bump; giữ map và giá trị trong report để nhập tay.")
        has_normal = bool(values["normal"] or (values["_maps"]["bump"] and values["_map_kinds"]["bump"] == "normal"))
        normal_source = values["normal"] or (values["_maps"]["bump"] if has_normal else None)
        results["normal"] = _result(normal_source, "normal" if has_normal else None, "approximate" if has_normal else "unsupported", "Map normal được giữ; cần xác nhận đúng DirectX slot trong D5." if has_normal else "Không có normal map.")
        results["texture_scale"] = _result(values["texture_scale"], None, "unsupported", "Manifest không tự áp UV scale trong D5 batch import.")
        for key in ("metalness",):
            results[key] = _result(values[key], values[key], "direct", "Giá trị PBR được ghi trong manifest; batch importer cần nhập tay.")
        has_opacity = values["noise_target"] == "opacity" and (bool(values["noise"]) or float(values["opacity"]) < 1.0)
        results["opacity"] = _result(values["opacity"], "opacity map" if has_opacity else (1.0 if float(values["opacity"]) == 1.0 else None),
                                     "baked" if has_opacity else ("direct" if float(values["opacity"]) == 1.0 else "unsupported"),
                                     "Bake scalar opacity nhân Noise map." if has_opacity and values["noise"] else "Bake opacity scalar thành map." if has_opacity else "D5 PBR importer không áp opacity scalar từ manifest.")
        target_value = str(values["noise_target"])
        if target_value in {"roughness", "opacity"}:
            noise_method, noise_target = "baked", f"{target_value}_baked"
        elif target_value == "displacement":
            noise_method, noise_target = "approximate", "height map cần gán thủ công"
        elif target_value == "none":
            noise_method, noise_target = "direct", None
        else:
            noise_method, noise_target = "unsupported", None
        results["noise_target"] = _result(target_value, noise_target, noise_method,
                                          "Không nối Noise theo lựa chọn người dùng." if target_value == "none" else "Bake vào PBR slot tương ứng." if noise_method == "baked" else "Giữ height map để gán thủ công." if target_value == "displacement" else "PBR importer không có slot tương ứng để tự nối.")
        results["noise"] = _result(values["noise"], noise_target if values["noise"] else None,
                                   noise_method if values["noise"] and noise_method in {"baked", "approximate"} else "direct" if values["noise"] and target_value == "none" else "unsupported",
                                   "Noise map được giữ rời theo lựa chọn người dùng." if target_value == "none" and values["noise"] else "Bake hoặc giữ map Noise theo slot PBR được hỗ trợ." if values["noise"] else "Vật liệu không có Noise map.")
        for key in ("ior", "thin_shell", "anisotropy", "aniso_rot", "translucency", "refract_amount", "caustics", "dispersion", "clearcoat", "clearcoat_rough", "clearcoat_ior"):
            results[key] = _result(values[key], None, "unsupported", f"D5 PBR importer không nhận thiết lập {key} từ manifest.")

    if set(results) != set(CONVERSION_PARAMETERS):
        missing = sorted(set(CONVERSION_PARAMETERS) - set(results))
        raise RuntimeError("Conversion report bỏ sót tham số: " + ", ".join(missing))
    for key, value in out_of_range.items():
        results[key].update(
            target_value=None,
            method="unsupported",
            reason=f"Giá trị {value} vượt miền hỗ trợ của Studio; dữ liệu nguồn được giữ và không tự clamp trong conversion report.",
        )
    counts = {key: sum(item["method"] == key for item in results.values()) for key in ("direct", "approximate", "baked", "unsupported")}
    warnings = sorted({item["reason"] for item in results.values() if item["method"] in {"approximate", "unsupported"}})
    return {
        "schema_version": 1,
        "material": {"id": str(material.get("id") or "Material"), "name": str(material.get("custom_name") or material.get("id") or "Material")},
        "target": target,
        "profile": profile,
        "parameter_results": results,
        "counts": counts,
        "status": "needs_manual_review" if counts["unsupported"] or counts["approximate"] else "generated_unverified",
        "host_validation": "generated; import/render not run in the target host",
        "warnings": warnings,
    }
