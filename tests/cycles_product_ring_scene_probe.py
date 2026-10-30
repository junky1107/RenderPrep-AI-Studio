import sys
import math
import os
from pathlib import Path

import bpy


project_root = Path(__file__).resolve().parents[1]
runtime_root = Path(os.environ.get("UPGRADE4K_TEST_ROOT", str(project_root))).resolve()
runtime_app = runtime_root / "app"
sys.path.insert(0, str(runtime_app))
import cycles_render_worker as worker

worker.choose_cycles_device = lambda scene: ("CPU", "product ring test", [])
spec = {
    "name": "product ring fixture test",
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
    "bump_distance_mm": 0.12,
    "ior": 1.52,
    "texture_scale": 1.0,
    "tiling_u": 1.0,
    "tiling_v": 1.0,
    "rotation_degrees": 0.0,
    "uv_crop_center_u": 0.75,
    "uv_crop_center_v": 0.2,
    "uv_crop_size_u": 0.14,
    "uv_crop_size_v": 0.3,
    "refract_amount": 0.0,
    "opacity": 1.0,
    "metalness": 0.0,
    "clearcoat": 0.0,
    "clearcoat_rough": 0.2,
    "width": 256,
    "height": 256,
    "samples": 16,
    "preview_model": "product_ring",
    "scene": {
        "room": {"floor_y": 0.795},
        "sphere": {"position": [0.0, 1.275, 0.0], "radius": 0.48},
        "camera": {"position": [0.8, 1.5, 2.0], "target": [0.0, 1.275, 0.0], "fov": 32.0},
    },
    "camera": None,
    "light_angle": 75.0,
    "environment_preset": "window_sun",
    "output_path": str(project_root / "outputs" / "product-ring-fixture-test.png"),
}
worker.build_scene(spec)
bpy.context.view_layer.update()

shell = bpy.data.objects.get("Material Preview Product Ring")
face = bpy.data.objects.get("Material Preview Product Ring Face")
bezel = bpy.data.objects.get("Material Preview Product Ring Bezel")
root = bpy.data.objects.get("Material Preview Product Ring Root")
if shell is None or face is None or bezel is None or root is None:
    raise RuntimeError("Product ring preview must include a spherical wood shell, bezel, and light center face.")
if shell.type != "MESH" or not shell.data.uv_layers:
    raise RuntimeError("Product ring shell must have a UV map for long-grain alignment.")

for polygon in shell.data.polygons:
    for loop_index in polygon.loop_indices:
        loop = shell.data.loops[loop_index]
        vertex = shell.data.vertices[loop.vertex_index].co
        expected_long_grain_v = math.acos(max(-1.0, min(1.0, vertex.y / 0.48))) / math.pi
        actual_uv = shell.data.uv_layers.active.data[loop_index].uv
        if abs(actual_uv.y - expected_long_grain_v) > 1e-4:
            raise RuntimeError("Texture V must follow the shell's vertical meridians.")
        column = loop.vertex_index % 257
        if column == 0:
            expected_u = 0.0 if vertex.z < 0.0 else 0.5
        elif column == 256:
            expected_u = 1.0 if vertex.z < 0.0 else 0.5
        else:
            expected_u = math.atan2(vertex.x, vertex.z) / (2.0 * math.pi) + 0.5
        distance = abs(actual_uv.x - expected_u)
        if min(distance, abs(distance - 1.0)) > 1e-4:
            raise RuntimeError("Texture U must wrap at the hidden rear of the shell.")

opening_vertex = shell.data.vertices[0].co
expected_opening_z = math.sqrt(0.48 ** 2 - 0.205 ** 2)
if abs(opening_vertex.y - 0.205) > 1e-4 or abs(opening_vertex.z - expected_opening_z) > 1e-4:
    raise RuntimeError("The circular opening must face the camera on the front of the spherical shell.")

if face.location.z <= 0.0:
    raise RuntimeError("Center face must sit toward the camera on the front of the shell.")
expected_yaw = math.atan2(0.8, 2.0)
if abs(root.rotation_euler[1] - expected_yaw) > 1e-4:
    raise RuntimeError("The product opening must face the selected preview camera.")

print("PRODUCT_RING_PREVIEW_OK")
