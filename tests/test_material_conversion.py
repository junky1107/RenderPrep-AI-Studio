import unittest
import sys
from pathlib import Path

from runtime_paths import get_runtime_root

ROOT = get_runtime_root()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.material_conversion import CONVERSION_PARAMETERS, convert_material


class MaterialConversionTests(unittest.TestCase):
    def setUp(self):
        self.material = {
            "id": "wood-1",
            "custom_name": "Gỗ sáng",
            "params": {
                "corona_model": "legacy",
                "level": 0.8,
                "roughness": 0.3,
                "bump": 0.25,
                "ior": 1.52,
                "metalness": 0.1,
                "thin_shell": False,
                "anisotropy": 0.2,
                "aniso_rot": 30,
                "translucency": 0.1,
                "refract_amount": 0.4,
                "caustics": False,
                "dispersion": 40,
                "clearcoat": 0.15,
                "clearcoat_rough": 0.2,
                "clearcoat_ior": 1.52,
                "opacity": 0.9,
                "texture_scale": 2.0,
                "noise_target": "roughness",
            },
            "base_color": {"name": "wood.png"},
            "bump": {"name": "height.png", "map_kind": "height"},
            "normal": {"name": "normal.png", "map_kind": "normal"},
            "noise": {"name": "noise.png", "map_kind": "scalar"},
        }

    def test_every_reviewed_parameter_has_an_explicit_result(self):
        result = convert_material(self.material, "corona", "legacy")
        self.assertEqual(set(result["parameter_results"]), set(CONVERSION_PARAMETERS))
        self.assertTrue(all(item["method"] in {"direct", "approximate", "baked", "unsupported"}
                            for item in result["parameter_results"].values()))
        self.assertTrue(all(item["verification"] in {"generated", "import-tested", "render-tested"}
                            for item in result["parameter_results"].values()))

    def test_legacy_glossiness_is_inverted_once_and_unsupported_controls_are_reported(self):
        result = convert_material(self.material, "corona", "legacy")
        roughness = result["parameter_results"]["roughness"]
        self.assertEqual(roughness["target_value"], 0.7)
        self.assertEqual(roughness["method"], "approximate")
        self.assertEqual(result["parameter_results"]["metalness"]["method"], "unsupported")

    def test_noise_route_status_is_per_target_and_vray_ior_route_is_not_overclaimed(self):
        vray = convert_material(self.material, "vray_3dsmax", "vray_maxscript_unverified")
        self.assertEqual(vray["parameter_results"]["noise_target"]["method"], "approximate")
        self.assertEqual(vray["parameter_results"]["noise"]["method"], "approximate")
        self.material["params"]["noise_target"] = "ior"
        vray_ior = convert_material(self.material, "vray_3dsmax", "vray_maxscript_unverified")
        self.assertEqual(vray_ior["parameter_results"]["noise"]["method"], "direct")

    def test_normal_map_stored_in_bump_slot_is_not_misreported_as_height(self):
        self.material["bump"]["map_kind"] = "normal"
        self.material["normal"] = {}
        corona = convert_material(self.material, "corona", "physical")
        d5 = convert_material(self.material, "d5")
        self.assertEqual(corona["parameter_results"]["normal"]["source_value"], "height.png")
        self.assertEqual(d5["parameter_results"]["normal"]["source_value"], "height.png")
        self.assertEqual(d5["parameter_results"]["bump"]["source_value"]["map_kind"], "normal")

    def test_non_finite_values_are_rejected_instead_of_silently_clamped(self):
        self.material["params"]["roughness"] = float("nan")
        with self.assertRaises(ValueError):
            convert_material(self.material, "corona", "legacy")

    def test_bump_report_keeps_strength_separate_from_height_map(self):
        result = convert_material(self.material, "corona", "physical")
        bump = result["parameter_results"]["bump"]
        self.assertEqual(bump["source_value"], {"strength": 0.25, "map": "height.png", "map_kind": "height"})
        self.assertEqual(bump["target_value"], {"slot": "baseBumpTexmap", "strength": 0.25})
        self.assertEqual(bump["method"], "direct")

    def test_out_of_range_values_are_reported_without_clamping_or_division_errors(self):
        self.material["params"]["ior"] = 4.25
        self.material["params"]["texture_scale"] = 0.0
        result = convert_material(self.material, "vray_3dsmax")
        self.assertEqual(result["parameter_results"]["ior"]["source_value"], 4.25)
        self.assertIsNone(result["parameter_results"]["ior"]["target_value"])
        self.assertEqual(result["parameter_results"]["ior"]["method"], "unsupported")
        self.assertEqual(result["parameter_results"]["texture_scale"]["source_value"], 0.0)
        self.assertEqual(result["parameter_results"]["texture_scale"]["method"], "unsupported")

    def test_sketchup_target_alias_is_normalized(self):
        result = convert_material(self.material, "sketchup")
        self.assertEqual(result["target"], "sketchup_vray")

    def test_all_noise_choices_have_truthful_target_specific_status(self):
        expectations = {
            "refraction": {"corona": "direct", "vray_3dsmax": "direct", "d5": "unsupported"},
            "roughness": {"corona": "direct", "vray_3dsmax": "approximate", "d5": "baked"},
            "ior": {"corona": "direct", "vray_3dsmax": "direct", "d5": "unsupported"},
            "displacement": {"corona": "direct", "vray_3dsmax": "unsupported", "d5": "approximate"},
            "opacity": {"corona": "direct", "vray_3dsmax": "direct", "d5": "baked"},
            "none": {"corona": "direct", "vray_3dsmax": "direct", "d5": "direct"},
        }
        for noise_target, targets in expectations.items():
            with self.subTest(noise_target=noise_target):
                self.material["params"]["noise_target"] = noise_target
                for renderer, expected_method in targets.items():
                    profile = "physical" if renderer == "corona" else None
                    report = convert_material(self.material, renderer, profile)
                    self.assertEqual(report["parameter_results"]["noise_target"]["method"], expected_method)
                    if noise_target == "none":
                        self.assertIsNone(report["parameter_results"]["noise_target"]["target_value"])

    def test_unknown_target_is_rejected(self):
        with self.assertRaises(ValueError):
            convert_material(self.material, "unknown", "anything")


if __name__ == "__main__":
    unittest.main()
