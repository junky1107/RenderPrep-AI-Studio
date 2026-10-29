import sys
from pathlib import Path

import bpy


project_root = Path(__file__).resolve().parents[1]
portable_app = project_root / "Upgrade4K_Portable" / "app"
sys.path.insert(0, str(portable_app))
import cycles_render_worker as worker

worker.choose_cycles_device = lambda scene: ("CPU", "camera/fixture test", [])
spec = {
    "name": "sphere fixture test",
    "base_color": None,
    "bump": None,
    "normal": None,
    "noise": None,
    "bump_kind": "height",
    "noise_kind": "scalar",
    "noise_target": "none",
    "level": 1.0,
    "roughness": 0.75,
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
    "output_path": str(project_root / "outputs" / "sphere-fixture-test.png"),
}
worker.build_scene(spec)
bpy.context.view_layer.update()
sphere = bpy.data.objects["Material Preview Sphere"]
floor = bpy.data.objects["Wood Studio Floor"]
floor_y = floor.location.y
sphere_bottom = sphere.location.y - sphere.dimensions.y / 2
if abs(sphere_bottom - floor_y) > 1e-4:
    raise RuntimeError(f"Sphere must rest on the floor: bottom={sphere_bottom}, floor={floor_y}.")
if bpy.data.objects.get("Material Preview Ring") is not None:
    raise RuntimeError("Reference sphere scene must not add the interactive support ring.")
if bpy.data.objects.get("Material Studio Table") is not None:
    raise RuntimeError("Reference sphere scene must not add a table between the sphere and floor.")

print("SPHERE_FLOOR_CONTACT_OK")
