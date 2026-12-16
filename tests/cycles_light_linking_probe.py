import os
import sys
from pathlib import Path

import bpy

runtime_root = Path(os.environ["UPGRADE4K_TEST_ROOT"]).resolve()
sys.path.insert(0, str(runtime_root / "app"))
from cycles_render_worker import add_area_light

bpy.ops.mesh.primitive_cube_add(location=(0, 0, 0))
wall = bpy.context.object
wall.name = "Wall receiver"
bpy.ops.mesh.primitive_uv_sphere_add(location=(0, 0, 2))
sphere = bpy.context.object
sphere.name = "Excluded preview object"

light = add_area_light(
    "Wall-only wash",
    (3, 2, 0),
    (0, 1, -1),
    300,
    2,
    (1, 0.9, 0.8),
    receiver_objects=[wall],
)
receivers = light.light_linking.receiver_collection
assert receivers is not None
assert receivers.objects.get(wall.name) is wall
assert receivers.objects.get(sphere.name) is None
print("CYCLES_LIGHT_LINKING_OK")
