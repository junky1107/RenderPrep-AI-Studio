import math
import sys
import unittest
from pathlib import Path

from runtime_paths import get_runtime_root

RUNTIME_ROOT = get_runtime_root()
if str(RUNTIME_ROOT) not in sys.path:
    sys.path.insert(0, str(RUNTIME_ROOT))

from app.material_surface import MaterialSurfaceError, resolve_surface, serialize_surface


class MaterialSurfaceTests(unittest.TestCase):
    def test_legacy_document_with_height_and_normal_preserves_combined_behavior(self):
        material = {
            "id": "21386",
            "base_color": {"path": "wood.jpg"},
            "bump": {"path": "height.jpg", "map_kind": "height"},
            "normal": {"path": "normal.png", "map_kind": "normal"},
            "params": {"bump": 0.2, "bump_distance_mm": 0.8},
        }

        surface = resolve_surface(material)

        self.assertEqual(surface["mode"], "combined")
        self.assertTrue(surface["maps"]["height"]["enabled"])
        self.assertTrue(surface["maps"]["normal"]["enabled"])
        self.assertEqual(surface["height_amount"], 0.2)
        self.assertEqual(surface["normal_strength"], 0.2)
        self.assertEqual(serialize_surface(surface)["maps"]["normal"]["enabled"], True)
        self.assertEqual(surface["maps"]["base_color"]["color_space"], "srgb")
        self.assertEqual(surface["maps"]["normal"]["color_space"], "non_color")
        self.assertEqual(surface["maps"]["normal"]["normal_convention"], "unknown")

    def test_explicit_map_interpretation_survives_round_trip(self):
        material = {
            "id": "normal-directx",
            "normal": {"path": "normal.png", "map_kind": "normal"},
            "surface": {
                "schema_version": 2,
                "mode": "normal",
                "maps": {"normal": {
                    "enabled": True,
                    "color_space": "non_color",
                    "normal_convention": "directx",
                    "uv": {"repeat_u": 5, "repeat_v": 5},
                }},
            },
        }
        surface = resolve_surface(material)
        saved = serialize_surface(surface)

        self.assertEqual(surface["maps"]["normal"]["normal_convention"], "directx")
        self.assertEqual(saved["maps"]["normal"]["normal_convention"], "directx")
        self.assertEqual(saved["maps"]["normal"]["uv"], {"repeat_u": 5, "repeat_v": 5})

    def test_invalid_map_color_space_and_normal_convention_are_rejected(self):
        with self.assertRaises(MaterialSurfaceError):
            resolve_surface({"id": "bad", "surface": {
                "schema_version": 2, "mode": "flat",
                "maps": {"base_color": {"color_space": "executable"}},
            }})
        with self.assertRaises(MaterialSurfaceError):
            resolve_surface({"id": "bad", "surface": {
                "schema_version": 2, "mode": "flat",
                "maps": {"normal": {"normal_convention": "unknown-mode"}},
            }})

    def test_explicit_height_mode_keeps_a_later_discovered_normal_disabled(self):
        material = {
            "id": "21386",
            "bump": {"path": "height.jpg", "map_kind": "height"},
            "normal": {"path": "new-normal.png", "map_kind": "normal"},
            "surface": {
                "schema_version": 2,
                "mode": "height",
                "normal_strength": 0.35,
                "height_amount": 0.2,
                "height_distance_mm": 0.8,
                "maps": {"height": {"enabled": True}, "normal": {"enabled": False}},
            },
            "params": {},
        }

        surface = resolve_surface(material)

        self.assertTrue(surface["maps"]["height"]["enabled"])
        self.assertFalse(surface["maps"]["normal"]["enabled"])
        self.assertIsNone(surface["maps"]["normal"]["asset"])

    def test_normal_only_can_use_a_normal_map_stored_in_the_legacy_bump_slot(self):
        material = {
            "id": "normal-only",
            "bump": {"path": "normal.png", "map_kind": "normal"},
            "params": {"bump": 0.45},
        }

        surface = resolve_surface(material)

        self.assertEqual(surface["mode"], "normal")
        self.assertEqual(surface["maps"]["normal"]["source_role"], "bump")
        self.assertFalse(surface["maps"]["height"]["enabled"])
        self.assertEqual(surface["normal_strength"], 0.45)

    def test_flat_mode_disables_surface_maps_without_deleting_the_assets(self):
        material = {
            "id": "flat",
            "bump": {"path": "height.jpg"},
            "normal": {"path": "normal.png"},
            "surface": {"schema_version": 2, "mode": "flat", "maps": {}},
            "params": {},
        }

        surface = resolve_surface(material)

        self.assertFalse(surface["maps"]["height"]["enabled"])
        self.assertFalse(surface["maps"]["normal"]["enabled"])
        self.assertEqual(material["bump"]["path"], "height.jpg")
        self.assertEqual(material["normal"]["path"], "normal.png")

    def test_shared_height_map_is_resolved_without_changing_the_scanned_material(self):
        material = {"id": "shared", "normal": {"path": "normal.png"}, "params": {"bump": 0.2}}

        surface = resolve_surface(material, {"path": "shared-height.jpg", "map_kind": "height"})

        self.assertEqual(surface["mode"], "combined")
        self.assertEqual(surface["maps"]["height"]["source_role"], "shared_bump")
        self.assertNotIn("bump", material)

    def test_invalid_modes_and_non_finite_strengths_are_rejected(self):
        with self.assertRaises(MaterialSurfaceError):
            resolve_surface({"id": "bad", "surface": {"schema_version": 2, "mode": "auto"}})
        with self.assertRaises(MaterialSurfaceError):
            resolve_surface({"id": "bad", "surface": {"schema_version": 2, "mode": "flat", "height_amount": math.nan}})


if __name__ == "__main__":
    unittest.main()
