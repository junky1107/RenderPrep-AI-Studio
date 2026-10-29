"""Build the legacy Studio scene inside bundled Blender and validate its table material."""

import os
import sys
import json
from pathlib import Path

import bpy


runtime_root = Path(os.environ["UPGRADE4K_TEST_ROOT"]).resolve()
scene_manifest = json.loads((runtime_root / "app" / "static" / "studio" / "scene-presets.json").read_text(encoding="utf-8"))
scene = dict(scene_manifest["presets"]["studio"])
scene["preset_id"] = "studio"
scene["aspect"] = 1.0
sys.path.insert(0, str(runtime_root / "app"))
import cycles_render_worker as worker  # noqa: E402

worker.choose_cycles_device = lambda scene: ("CPU", "scene regression probe", [])
spec = {
    "name": "Studio scene table regression",
    "base_color": None,
    "bump": None,
    "normal": None,
    "noise": None,
    "bump_kind": "height",
    "noise_kind": "scalar",
    "noise_target": "none",
    "level": 1.0,
    "roughness": 0.4,
    "bump_amount": 0.0,
    "ior": 1.52,
    "texture_scale": 1.0,
    "refract_amount": 0.0,
    "opacity": 1.0,
    "metalness": 0.0,
    "clearcoat": 0.0,
    "clearcoat_rough": 0.2,
    "width": 256,
    "height": 256,
    "samples": 16,
    "preview_model": "sphere",
    "camera": None,
    "light_angle": 75.0,
    "environment_preset": "window_sun",
    "output_path": str(runtime_root / "temp" / "studio-scene-probe.png"),
    "scene": scene,
}

worker.build_scene(spec)
bpy.context.view_layer.update()
table = bpy.data.objects.get("Material Studio Table")
floor = bpy.data.objects.get("Wood Studio Floor")
if table is None or floor is None:
    raise RuntimeError("Studio preset must build both its table and floor.")
if not table.data.materials or table.data.materials[0] is None:
    raise RuntimeError("Studio table must receive a valid room surface material.")
if table.data.materials[0] != floor.data.materials[0]:
    raise RuntimeError("Studio table and floor must share the Cycles floor material.")

print("STUDIO_TABLE_MATERIAL_OK")
