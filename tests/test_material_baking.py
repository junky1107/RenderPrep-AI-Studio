import tempfile
import unittest
from pathlib import Path
import sys

from PIL import Image

from runtime_paths import get_runtime_root

ROOT = get_runtime_root()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.material_baking import bake_material_maps


class MaterialBakingTests(unittest.TestCase):
    def test_bakes_level_in_linear_color_and_preserves_source_map(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "wood.png"
            Image.new("RGBA", (4, 4), (128, 64, 32, 128)).save(source)
            material = {
                "id": "wood-1", "custom_name": "Wood",
                "params": {"level": 0.5, "roughness": 0.4, "opacity": 1.0, "noise_target": "none"},
                "base_color": {"path": str(source), "name": "wood.png"},
                "bump": {}, "normal": {}, "noise": {},
            }
            result = bake_material_maps(material, {"target": "d5_pbr"}, root / "baked")
            self.assertEqual(source.read_bytes(), (root / "wood.png").read_bytes())
            with Image.open(result["maps"]["base_color"]) as baked:
                self.assertEqual(baked.mode, "RGBA")
                self.assertEqual(baked.getpixel((0, 0)), (92, 44, 20, 128))
            self.assertIn("base_color_level", result["baked_operations"])

    def test_bakes_scalar_roughness_with_noise_and_opacity_with_noise(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            base = root / "base.png"
            noise = root / "noise.png"
            Image.new("RGB", (8, 8), (180, 90, 40)).save(base)
            Image.new("L", (8, 8), 128).save(noise)
            material = {
                "id": "wood-2", "custom_name": "Wood 2",
                "params": {"level": 1.0, "roughness": 0.5, "opacity": 0.8, "noise_target": "roughness"},
                "base_color": {"path": str(base), "name": "base.png"},
                "bump": {}, "normal": {},
                "noise": {"path": str(noise), "name": "noise.png", "map_kind": "scalar"},
            }
            result = bake_material_maps(material, {"target": "d5_pbr"}, root / "baked")
            with Image.open(result["maps"]["roughness"]) as roughness:
                self.assertEqual(roughness.mode, "L")
                self.assertAlmostEqual(roughness.getpixel((0, 0)), 64, delta=1)
            self.assertNotIn("opacity", result["maps"])
            self.assertIn("noise_target_roughness", result["baked_operations"])

            material["params"]["noise_target"] = "opacity"
            result = bake_material_maps(material, {"target": "d5_pbr"}, root / "baked_opacity")
            with Image.open(result["maps"]["opacity"]) as opacity:
                self.assertEqual(opacity.getpixel((0, 0)), 102)
            self.assertIn("noise_target_opacity", result["baked_operations"])

    def test_reports_unresolved_physical_controls_without_overwriting_maps(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            base = root / "base.png"
            Image.new("RGB", (2, 2), (120, 100, 80)).save(base)
            material = {
                "id": "glass", "custom_name": "Glass",
                "params": {"level": 1.0, "roughness": 0.2, "opacity": 1.0, "noise_target": "refraction",
                           "ior": 1.52, "refract_amount": 0.8, "metalness": 0.0, "thin_shell": True},
                "base_color": {"path": str(base), "name": "base.png"},
                "bump": {}, "normal": {}, "noise": {},
            }
            result = bake_material_maps(material, {"target": "d5_pbr"}, root / "baked")
            self.assertIn("ior", result["unresolved_parameters"])
            self.assertIn("refract_amount", result["unresolved_parameters"])
            self.assertIn("thin_shell", result["unresolved_parameters"])
            self.assertTrue(Path(result["maps"]["base_color"]).is_file())
            self.assertTrue(base.is_file())

    def test_normal_map_in_bump_slot_uses_normal_channel_without_height_alias(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            normal = root / "legacy_normal.png"
            Image.new("RGB", (4, 4), (128, 128, 255)).save(normal)
            material = {
                "id": "normal-in-bump", "custom_name": "Normal in bump slot",
                "params": {"level": 1.0, "roughness": 0.4, "noise_target": "none"},
                "base_color": {}, "bump": {"path": str(normal), "name": normal.name, "map_kind": "normal"},
                "normal": {}, "noise": {},
            }
            result = bake_material_maps(material, {"target": "d5_pbr"}, root / "baked")
            self.assertEqual(Path(result["maps"]["normal"]), normal.resolve())
            self.assertNotIn("bump", result["maps"])
            self.assertIn("bump_amount", result["unresolved_parameters"])

    def test_two_normal_maps_remain_named_separately_for_manual_choice(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            normal_a = root / "normal_a.png"
            normal_b = root / "normal_b.png"
            Image.new("RGB", (4, 4), (128, 128, 255)).save(normal_a)
            Image.new("RGB", (4, 4), (140, 120, 255)).save(normal_b)
            material = {
                "id": "two-normals", "custom_name": "Two normals",
                "params": {"level": 1.0, "roughness": 0.4, "noise_target": "none"},
                "base_color": {}, "bump": {"path": str(normal_a), "name": normal_a.name, "map_kind": "normal"},
                "normal": {"path": str(normal_b), "name": normal_b.name, "map_kind": "normal"}, "noise": {},
            }
            result = bake_material_maps(material, {"target": "d5_pbr"}, root / "baked")
            self.assertEqual(Path(result["maps"]["normal"]), normal_b.resolve())
            self.assertEqual(Path(result["maps"]["alternate_normal"]), normal_a.resolve())
            self.assertIn("multiple_normal_maps", result["unresolved_parameters"])


if __name__ == "__main__":
    unittest.main()
