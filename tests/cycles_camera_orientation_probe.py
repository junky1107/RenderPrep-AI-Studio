import ast
from pathlib import Path

import bpy
from mathutils import Matrix, Vector


worker_path = Path(__file__).resolve().parents[1] / "Upgrade4K_Portable" / "app" / "cycles_render_worker.py"
worker_ast = ast.parse(worker_path.read_text(encoding="utf-8"), filename=str(worker_path))
camera_function = next(
    node for node in worker_ast.body
    if isinstance(node, ast.FunctionDef) and node.name == "orient_camera_y_up"
)
namespace = {"Matrix": Matrix, "Vector": Vector}
exec(compile(ast.Module(body=[camera_function], type_ignores=[]), str(worker_path), "exec"), namespace)

camera_data = bpy.data.cameras.new("Orientation regression test")
camera = bpy.data.objects.new("Orientation regression test", camera_data)
camera.location = (0.0, 1.25, 2.15)
camera.rotation_mode = "QUATERNION"
target = Vector((0.0, 1.22, 0.0))
namespace["orient_camera_y_up"](camera, target)

forward = camera.rotation_quaternion @ Vector((0.0, 0.0, -1.0))
up = camera.rotation_quaternion @ Vector((0.0, 1.0, 0.0))
expected_forward = (target - camera.location).normalized()
if forward.dot(expected_forward) < 0.99999:
    raise RuntimeError("Camera no longer points at the selected target.")
if up.dot(Vector((0.0, 1.0, 0.0))) < 0.999:
    raise RuntimeError("Camera up axis is inverted or rolled away from world +Y.")

print("CAMERA_Y_UP_OK")
