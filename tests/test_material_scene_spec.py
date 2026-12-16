import json
import math
import os
import subprocess
import sys
import unittest
from pathlib import Path

from runtime_paths import get_runtime_root

RUNTIME_ROOT = get_runtime_root()
if str(RUNTIME_ROOT) not in sys.path:
    sys.path.insert(0, str(RUNTIME_ROOT))

from app.material_scene_spec import SceneSpecError, available_scene_presets, resolve_scene_spec, scene_spec_hash
from app.material_renderer import find_blender_executable


class MaterialSceneSpecTests(unittest.TestCase):
    def test_defaults_to_wood_corner_and_has_studio_choice(self):
        scene = resolve_scene_spec(None)
        self.assertEqual(scene["preset_id"], "wood_product_v1")
        self.assertFalse(scene["room"]["support_ring"])
        self.assertIn("studio", available_scene_presets())

    def test_product_preset_inherits_geometry_and_resolves_its_lighting(self):
        old_scene = resolve_scene_spec("wood_corner")
        product = resolve_scene_spec("wood_product_v1")

        self.assertEqual(product["room"]["floor_y"], old_scene["room"]["floor_y"])
        self.assertEqual(product["camera"], old_scene["camera"])
        self.assertEqual(product["lights"]["key_power"], 700.0)
        self.assertEqual(product["lights"]["key_size"], 2.5)
        self.assertEqual(product["lights"]["world_strength"], 0.2)

    def test_corona_wood_preset_uses_soft_gi_lighting_for_room_and_sphere(self):
        scene = resolve_scene_spec("wood_reference_v1")
        lights = scene["lights"]

        self.assertTrue(lights["link_main_lights_to_preview"])
        self.assertEqual(lights["wall_wash"]["power"], 650.0)
        self.assertEqual(lights["floor_wash"]["power"], 80.0)
        self.assertEqual(lights["world_strength"], 0.12)
        self.assertEqual(scene["material_response"]["roughness_multiplier"], 1.0)

    def test_aspect_and_camera_override_do_not_change_scene_geometry(self):
        base = resolve_scene_spec("wood_corner", aspect=1)
        camera = {"position": [1, 2, 4], "quaternion": [0, 0, 0, 1], "fov": 40}
        adjusted = resolve_scene_spec("wood_corner", aspect=16 / 9, overrides={"camera": camera})
        self.assertEqual(adjusted["room"], base["room"])
        self.assertEqual(adjusted["sphere"], base["sphere"])
        self.assertNotEqual(scene_spec_hash(base), scene_spec_hash(adjusted))

    def test_default_wood_camera_keeps_the_sphere_inside_common_aspects(self):
        for preset_id in ("wood_corner", "studio"):
            for aspect in (1.0, 4 / 3, 16 / 9, 9 / 16):
                with self.subTest(preset=preset_id, aspect=aspect):
                    scene = resolve_scene_spec(preset_id, aspect=aspect)
                    camera = scene["camera"]
                    position = camera["position"]
                    target = camera["target"]
                    frame = camera["aspect_fit"]
                    focus = scene["sphere"]["position"] if frame["focus"] == "sphere" else frame["position"]
                    radius = scene["sphere"]["radius"] if frame["focus"] == "sphere" else frame["radius"]

                    def subtract(left, right):
                        return [a - b for a, b in zip(left, right)]

                    def dot(left, right):
                        return sum(a * b for a, b in zip(left, right))

                    def normalize(vector):
                        length = math.sqrt(dot(vector, vector))
                        return [component / length for component in vector]

                    def cross(left, right):
                        return [
                            left[1] * right[2] - left[2] * right[1],
                            left[2] * right[0] - left[0] * right[2],
                            left[0] * right[1] - left[1] * right[0],
                        ]

                    forward = normalize(subtract(target, position))
                    right = normalize(cross(forward, [0.0, 1.0, 0.0]))
                    up = normalize(cross(right, forward))
                    to_focus = subtract(focus, position)
                    depth = dot(to_focus, forward)
                    tan_vertical = math.tan(math.radians(camera["fov"]) / 2)
                    tangent_radius = radius / math.sqrt(depth * depth - radius * radius)
                    center_x = dot(to_focus, right) / depth / (tan_vertical * aspect)
                    center_y = dot(to_focus, up) / depth / tan_vertical
                    extent_x = tangent_radius / (tan_vertical * aspect)
                    extent_y = tangent_radius / tan_vertical

                    self.assertLessEqual(abs(center_x) + extent_x, 0.92)
                    self.assertLessEqual(abs(center_y) + extent_y, 0.92)

    def test_explicit_camera_override_is_preserved_without_aspect_framing(self):
        camera = {"position": [1, 2, 4], "quaternion": [0, 0, 0, 1], "fov": 40}
        adjusted = resolve_scene_spec("wood_corner", aspect=9 / 16, overrides={"camera": camera})
        self.assertEqual(adjusted["camera"]["position"], camera["position"])
        self.assertEqual(adjusted["camera"]["quaternion"], camera["quaternion"])

    def test_rejects_unknown_presets_unbounded_aspect_and_arbitrary_scene_overrides(self):
        with self.assertRaises(SceneSpecError):
            resolve_scene_spec("D:/arbitrary-scene")
        with self.assertRaises(SceneSpecError):
            resolve_scene_spec("wood_corner", aspect=9)
        with self.assertRaises(SceneSpecError):
            resolve_scene_spec("wood_corner", overrides={"objects": [{"asset_path": "secret"}]})

    def test_studio_scene_builds_a_table_with_a_valid_floor_material(self):
        blender = find_blender_executable()
        self.assertIsNotNone(blender, "Bundled Blender is required for the Studio scene probe.")
        probe = Path(__file__).with_name("cycles_studio_scene_probe.py")
        env = os.environ.copy()
        env["UPGRADE4K_TEST_ROOT"] = str(RUNTIME_ROOT)
        result = subprocess.run(
            [str(blender), "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(probe)],
            capture_output=True,
            text=True,
            timeout=45,
            check=False,
            env=env,
        )
        self.assertEqual(result.returncode, 0, result.stdout + "\n" + result.stderr)
        self.assertIn("STUDIO_TABLE_MATERIAL_OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
