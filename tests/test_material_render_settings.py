import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.material_render_settings import RenderSettingsError, normalize_render_settings
from app.material_scene_spec import resolve_scene_spec, scene_spec_hash


class MaterialRenderSettingsTests(unittest.TestCase):
    def test_product_defaults_are_neutral_and_legacy_defaults_are_preserved(self):
        product = normalize_render_settings(None, "wood_product_v1")
        legacy = normalize_render_settings(None, "wood_corner")

        self.assertEqual(product["lighting"]["key_power"], 700.0)
        self.assertEqual(product["lighting"]["key_size"], 2.5)
        self.assertEqual(product["lighting"]["world_strength"], 0.2)
        self.assertEqual(product["color_management"]["exposure"], 0.0)
        self.assertEqual(legacy["lighting"]["key_power"], 2200.0)
        self.assertEqual(legacy["lighting"]["key_size"], 12.0)

    def test_partial_values_are_normalized_and_included_in_scene_hash(self):
        settings = normalize_render_settings({
            "schema_version": 1,
            "lighting": {"key_power": 950, "world_strength": 0.1},
            "color_management": {"exposure": -0.5},
            "room_uv": {"repeat_u": 2.5},
        }, "wood_product_v1")
        scene = resolve_scene_spec("wood_product_v1", render_settings=settings)
        changed = resolve_scene_spec("wood_product_v1", render_settings={
            **settings,
            "lighting": {**settings["lighting"], "key_power": 951},
        })

        self.assertEqual(scene["lights"]["key_power"], 950.0)
        self.assertEqual(scene["lights"]["world_strength"], 0.1)
        self.assertEqual(scene["color_management"]["exposure"], -0.5)
        self.assertEqual(scene["room"]["room_repeat_u"], 2.5)
        self.assertNotEqual(scene_spec_hash(scene), scene_spec_hash(changed))

    def test_rejects_non_finite_unknown_and_out_of_range_settings(self):
        invalid_values = [
            {"lighting": {"key_power": math.inf}},
            {"lighting": {"world_strength": -0.1}},
            {"color_management": {"exposure": 3.1}},
            {"lighting": {"key_color": [1, 1]}},
            {"lighting": {"unexpected": 1}},
            {"schema_version": 2},
        ]
        for values in invalid_values:
            with self.subTest(values=values), self.assertRaises(RenderSettingsError):
                normalize_render_settings(values, "wood_product_v1")

    def test_rejects_arbitrary_render_settings_override(self):
        with self.assertRaises(Exception):
            resolve_scene_spec("wood_product_v1", render_settings={"worker": {"path": "x"}})


if __name__ == "__main__":
    unittest.main()
