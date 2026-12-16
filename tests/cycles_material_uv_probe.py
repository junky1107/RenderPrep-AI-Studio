import math
import os
import sys
from pathlib import Path

import bpy

runtime_root = Path(os.environ["UPGRADE4K_TEST_ROOT"]).resolve()
sys.path.insert(0, str(runtime_root / "app"))
import cycles_render_worker

image = bpy.data.images.new("UV contract test", width=2, height=2)
spec = {
    "name": "UV contract",
    "noise_target": "none",
    "roughness": 0.4,
    "cycles_roughness": 0.28,
    "ior": 1.52,
    "metalness": 0.0,
    "clearcoat": 0.0,
    "clearcoat_rough": 0.2,
    "refract_amount": 0.0,
    "opacity": 1.0,
    "texture_scale": 1.0,
    "tiling_u": 2.0,
    "tiling_v": 0.5,
    "rotation_degrees": 30.0,
    "uv_crop_center_u": 0.3,
    "uv_crop_center_v": 0.65,
    "uv_crop_size_u": 0.5,
    "uv_crop_size_v": 0.4,
    "bump_amount": 0.5,
    "bump_distance_mm": 0.4,
    "cycles_height_distance_multiplier": 3.0,
    "bump_kind": "height",
    "noise_target": "none",
    "level": 1.0,
    "map_color_space": {"base_color": "srgb", "height": "non_color", "normal": "non_color"},
    "normal_convention": "unknown",
    "map_uv": {
        "material": {
            "base_color": {"repeat_u": 1.0, "repeat_v": 1.0, "rotation_degrees": 0.0, "crop_center_u": 0.5, "crop_center_v": 0.5, "crop_size_u": 1.0, "crop_size_v": 1.0, "uv_channel": 1},
            "height": {"repeat_u": 2.0, "repeat_v": 3.0, "rotation_degrees": 90.0, "crop_center_u": 0.3, "crop_center_v": 0.65, "crop_size_u": 0.5, "crop_size_v": 0.4, "uv_channel": 2},
            "normal": {"repeat_u": 5.0, "repeat_v": 5.0, "rotation_degrees": 0.0, "crop_center_u": 0.5, "crop_center_v": 0.5, "crop_size_u": 1.0, "crop_size_v": 1.0, "uv_channel": 1},
        },
    },
}
warnings = []
material = cycles_render_worker.make_uv_material(spec, image, image, image, None, 1.0, 1.0, warnings=warnings)
height_mapping = next(node for node in material.node_tree.nodes if node.bl_idname == "ShaderNodeMapping" and node.label.startswith("height UV"))
normal_mapping = next(node for node in material.node_tree.nodes if node.bl_idname == "ShaderNodeMapping" and node.label.startswith("normal UV"))
scale = height_mapping.inputs["Scale"].default_value
location = height_mapping.inputs["Location"].default_value
angle = math.radians(90.0)
center_x = location[0] + math.cos(angle) * scale[0] * 0.5 - math.sin(angle) * scale[1] * 0.5
center_y = location[1] + math.sin(angle) * scale[0] * 0.5 + math.cos(angle) * scale[1] * 0.5
bump = next(node for node in material.node_tree.nodes if node.bl_idname == "ShaderNodeBump")
height_texture = next(node for node in material.node_tree.nodes if node.name == "Bump / Height")
principled = next(node for node in material.node_tree.nodes if node.bl_idname == "ShaderNodeBsdfPrincipled")
assert tuple(round(value, 6) for value in scale) == (1.0, 1.2, 1.0), scale[:]
assert abs(center_x - 0.3) < 1e-6 and abs(center_y - 0.65) < 1e-6, (center_x, center_y)
assert abs(bump.inputs["Distance"].default_value - 0.0012) < 1e-9
assert height_texture.interpolation == "Cubic", height_texture.interpolation
assert abs(principled.inputs["Roughness"].default_value - 0.28) < 1e-6
assert tuple(round(value, 6) for value in normal_mapping.inputs["Scale"].default_value) == (5.0, 5.0, 1.0)
assert any(warning.startswith("UV channel 2 requested") for warning in warnings), warnings

legacy_spec = dict(spec, tiling_u=1.0, tiling_v=1.0, rotation_degrees=0.0)
for key in ("uv_crop_center_u", "uv_crop_center_v", "uv_crop_size_u", "uv_crop_size_v"):
    legacy_spec.pop(key)
legacy_material = cycles_render_worker.make_uv_material(legacy_spec, image, image, None, None, 1.0, 1.0)
legacy_mapping = next(node for node in legacy_material.node_tree.nodes if node.bl_idname == "ShaderNodeMapping")
assert tuple(round(value, 6) for value in legacy_mapping.inputs["Scale"].default_value) == (1.0, 1.0, 1.0)
assert tuple(round(value, 6) for value in legacy_mapping.inputs["Location"].default_value) == (0.0, 0.0, 0.0)
print("MATERIAL_UV_CONTRACT_OK")
