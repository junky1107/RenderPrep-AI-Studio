import sys
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.material_repository import MaterialDocumentError, MaterialRepository, normalize_material_document
from app.material_renderer import find_blender_executable


class MaterialUvContractTests(unittest.TestCase):
    def test_cycles_builds_a_product_ring_with_long_grain_following_the_shell(self):
        blender = find_blender_executable()
        self.assertIsNotNone(blender, "Bundled Blender is required for the product-ring scene probe.")
        probe = Path(__file__).with_name("cycles_product_ring_scene_probe.py")
        env = os.environ.copy()
        env["UPGRADE4K_TEST_ROOT"] = str(Path(__file__).resolve().parents[1])
        result = subprocess.run(
            [str(blender), "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(probe)],
            capture_output=True, text=True, timeout=45, check=False, env=env,
        )
        self.assertEqual(result.returncode, 0, result.stdout + "\n" + result.stderr)
        self.assertIn("PRODUCT_RING_PREVIEW_OK", result.stdout)

    def test_cycles_mapping_applies_crop_window_and_uses_bump_distance_mm(self):
        blender = find_blender_executable()
        self.assertIsNotNone(blender, "Bundled Blender is required for the UV node probe.")
        probe = Path(__file__).with_name("cycles_material_uv_probe.py")
        env = os.environ.copy()
        env["UPGRADE4K_TEST_ROOT"] = str(Path(__file__).resolve().parents[1])
        result = subprocess.run(
            [str(blender), "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(probe)],
            capture_output=True, text=True, timeout=45, check=False, env=env,
        )
        self.assertEqual(result.returncode, 0, result.stdout + "\n" + result.stderr)
        self.assertIn("MATERIAL_UV_CONTRACT_OK", result.stdout)

    def test_material_uv_and_bump_distance_survive_repository_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            repository = MaterialRepository(Path(directory) / "materials.sqlite3", base_dir=Path(directory))
            document = {
                "id": "wood", "params": {
                    "texture_scale": 1.0, "tiling_u": 2.0, "tiling_v": 0.5,
                    "rotation": 30.0, "bump_distance_mm": 0.4,
                    "uv_crop_center_u": 0.3, "uv_crop_center_v": 0.65,
                    "uv_crop_size_u": 0.5, "uv_crop_size_v": 0.4,
                },
                "bump": {"path": "height.png", "map_kind": "height"},
                "normal": {"path": "normal.png", "map_kind": "normal"},
                "surface": {
                    "schema_version": 2,
                    "mode": "combined",
                    "maps": {
                        "height": {"enabled": True, "uv": {
                            "repeat_u": 2.0, "repeat_v": 3.0, "rotation_degrees": 90.0,
                            "crop_center_u": 0.3, "crop_center_v": 0.65,
                            "crop_size_u": 0.5, "crop_size_v": 0.4, "uv_channel": 2,
                        }},
                        "normal": {"enabled": True, "normal_convention": "directx", "uv": {"repeat_u": 5.0, "repeat_v": 5.0}},
                    },
                },
            }
            saved = repository.save(document, expected_revision=0)
            loaded = repository.get("wood")

        for key in (
            "tiling_u", "tiling_v", "rotation", "bump_distance_mm",
            "uv_crop_center_u", "uv_crop_center_v", "uv_crop_size_u", "uv_crop_size_v",
        ):
            self.assertEqual(saved["params"][key], document["params"][key])
            self.assertEqual(loaded["params"][key], document["params"][key])
        self.assertEqual(loaded["surface"]["maps"]["height"]["uv"], {
            "repeat_u": 2.0, "repeat_v": 3.0, "rotation_degrees": 90.0,
            "crop_center_u": 0.3, "crop_center_v": 0.65,
            "crop_size_u": 0.5, "crop_size_v": 0.4, "uv_channel": 2,
        })
        self.assertEqual(loaded["surface"]["maps"]["normal"]["uv"], {"repeat_u": 5.0, "repeat_v": 5.0})
        self.assertEqual(loaded["surface"]["maps"]["normal"]["normal_convention"], "directx")

    def test_missing_bump_distance_keeps_the_legacy_point_eight_millimeter_default(self):
        normalized = normalize_material_document({"id": "legacy-wood", "params": {"bump": 0.5}})
        self.assertEqual(normalized["params"]["bump_distance_mm"], 0.8)

    def test_material_uv_and_bump_distance_reject_invalid_ranges(self):
        invalid_params = [
            {"tiling_u": 0.0}, {"tiling_v": 12.1}, {"rotation": 181.0},
            {"bump_distance_mm": -0.01}, {"bump_distance_mm": 2.01},
            {"uv_crop_center_u": -0.01}, {"uv_crop_center_v": 1.01},
            {"uv_crop_size_u": 0.049}, {"uv_crop_size_v": 1.01},
            {"uv_crop_center_u": 0.1, "uv_crop_size_u": 1.0},
        ]
        for params in invalid_params:
            with self.subTest(params=params), self.assertRaises(MaterialDocumentError):
                normalize_material_document({"id": "wood", "params": params})

    def test_web_uv_transform_scales_a_crop_and_offsets_its_center(self):
        node = Path(__file__).with_name("material_uv_transform_probe.js")
        node_exe = os.environ.get("UPGRADE4K_TEST_NODE") or shutil.which("node")
        if not node_exe:
            self.skipTest("Node.js is unavailable for the browser texture UV probe.")
        result = subprocess.run(
            [str(node_exe), str(node)],
            capture_output=True, text=True, timeout=15, check=False,
            cwd=Path(__file__).resolve().parents[1],
        )
        self.assertEqual(result.returncode, 0, result.stdout + "\n" + result.stderr)
        self.assertIn("MATERIAL_UV_TRANSFORM_OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
