import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.material_exporter import generate_corona_master_maxscript
from app.material_surface import resolve_map_uv, resolve_surface
from app.material_renderer import _resolve_surface_map_uvs


class MaterialSurfaceExportTests(unittest.TestCase):
    def test_uv_resolution_uses_global_defaults_and_explicit_per_map_overrides(self):
        material = {
            "id": "21386",
            "params": {
                "tiling_u": 1.0,
                "tiling_v": 1.0,
                "rotation": 0.0,
                "uv_crop_center_u": 0.5,
                "uv_crop_center_v": 0.5,
                "uv_crop_size_u": 1.0,
                "uv_crop_size_v": 1.0,
                "texture_scale": 1.0,
            },
            "bump": {"path": "height.jpg", "map_kind": "height"},
            "normal": {"path": "normal.png", "map_kind": "normal"},
            "surface": {
                "schema_version": 2,
                "mode": "combined",
                "maps": {
                    "base_color": {"enabled": True},
                    "height": {"enabled": True, "uv": {
                        "repeat_u": 2.0, "repeat_v": 3.0,
                        "rotation_degrees": 90.0,
                        "crop_center_u": 0.3, "crop_center_v": 0.65,
                        "crop_size_u": 0.5, "crop_size_v": 0.4,
                        "uv_channel": 2,
                    }},
                    "normal": {"enabled": True, "uv": {"repeat_u": 5.0, "repeat_v": 5.0}},
                },
            },
        }

        surface = resolve_surface(material)
        base_uv = resolve_map_uv(surface, "base_color", "material")
        height_uv = resolve_map_uv(surface, "height", "material")
        normal_uv = resolve_map_uv(surface, "normal", "material")

        self.assertEqual((base_uv["repeat_u"], base_uv["repeat_v"]), (1.0, 1.0))
        self.assertEqual((height_uv["repeat_u"], height_uv["repeat_v"]), (2.0, 3.0))
        self.assertEqual(height_uv["rotation_degrees"], 90.0)
        self.assertEqual((height_uv["crop_center_u"], height_uv["crop_center_v"]), (0.3, 0.65))
        self.assertEqual((height_uv["crop_size_u"], height_uv["crop_size_v"]), (0.5, 0.4))
        self.assertEqual(height_uv["uv_channel"], 2)
        self.assertEqual((normal_uv["repeat_u"], normal_uv["repeat_v"]), (5.0, 5.0))
        self.assertEqual(normal_uv["rotation_degrees"], 0.0)
        floor_uv = resolve_map_uv({**surface, "geometry_uv_defaults": {
            "room_floor": {"repeat_u": 5.0, "repeat_v": 3.0, "rotation_degrees": 90.0},
        }}, "height", "room_floor")
        self.assertEqual((floor_uv["repeat_u"], floor_uv["repeat_v"]), (10.0, 9.0))
        self.assertEqual(floor_uv["rotation_degrees"], 180.0)
        scene_uv = _resolve_surface_map_uvs(surface, {"room": {"room_repeat_u": 5, "room_repeat_v": 3}})
        self.assertEqual((scene_uv["material"]["normal"]["repeat_u"], scene_uv["material"]["normal"]["repeat_v"]), (5.0, 5.0))
        self.assertEqual((scene_uv["room_floor"]["base_color"]["repeat_u"], scene_uv["room_floor"]["base_color"]["repeat_v"]), (5.0, 3.0))
        self.assertEqual(scene_uv["room_floor"]["base_color"]["rotation_degrees"], 90.0)
        self.assertEqual(scene_uv["room_wall"]["base_color"]["rotation_degrees"], 0.0)

    def test_scene_floor_uv_rotation_overrides_the_default_orientation(self):
        material = {
            "id": "21386",
            "params": {"tiling_u": 1.0, "tiling_v": 1.0},
            "base_color": {"path": "oak.jpg"},
            "surface": {"schema_version": 2, "mode": "flat", "maps": {
                "base_color": {"enabled": True},
            }},
        }
        surface = resolve_surface(material)

        scene_uv = _resolve_surface_map_uvs(surface, {
            "room": {
                "room_repeat_u": 5,
                "room_repeat_v": 0.75,
                "floor_uv_rotation_degrees": 0.0,
            },
        })

        self.assertEqual(scene_uv["room_floor"]["base_color"]["rotation_degrees"], 0.0)

    def test_corona_export_respects_map_mode_and_per_map_uv_settings(self):
        material = {
            "id": "21386",
            "custom_name": "Oak",
            "params": {"level": 1, "roughness": 0.4, "bump": 0.2, "ior": 1.52},
            "base_color": {"name": "oak.jpg", "path": "oak.jpg"},
            "bump": {"name": "oak-height.jpg", "path": "oak-height.jpg", "map_kind": "height"},
            "normal": {"name": "oak-normal.png", "path": "oak-normal.png", "map_kind": "normal"},
            "noise": {},
            "surface": {
                "schema_version": 2,
                "mode": "height",
                "normal_strength": 0.4,
                "height_amount": 0.2,
                "height_distance_mm": 0.8,
                "maps": {
                    "base_color": {"enabled": True, "uv": {"repeat_u": 1, "repeat_v": 1}},
                    "height": {"enabled": True, "uv": {"repeat_u": 2, "repeat_v": 3, "rotation_degrees": 90}},
                    "normal": {"enabled": False, "uv": {"repeat_u": 5, "repeat_v": 5}},
                },
            },
        }

        script = generate_corona_master_maxscript([material])

        self.assertIn('texFile_height_0 = scriptDir + "textures\\\\oak-height.jpg"', script)
        self.assertNotIn("texFile_normal_0", script)
        self.assertIn("baseBumpMapAmount = 0.20000", script)
        self.assertIn("coords.mapChannel = 1", script)
        self.assertIn("W_Angle = 90.000000", script)
        self.assertIn("U_Tiling = 2.000000", script)
        self.assertIn("V_Tiling = 3.000000", script)

    def test_normal_only_export_does_not_connect_height_as_additional_bump(self):
        material = {
            "id": "normal-only",
            "custom_name": "Normal only",
            "params": {"bump": 0.2},
            "base_color": {},
            "bump": {"name": "height.jpg", "path": "height.jpg", "map_kind": "height"},
            "normal": {"name": "normal.png", "path": "normal.png", "map_kind": "normal"},
            "noise": {},
            "surface": {
                "schema_version": 2,
                "mode": "normal",
                "normal_strength": 0.6,
                "height_amount": 0.2,
                "height_distance_mm": 0.8,
                "maps": {"height": {"enabled": False}, "normal": {"enabled": True}},
            },
        }

        script = generate_corona_master_maxscript([material])

        self.assertIn("texFile_normal_0", script)
        self.assertNotIn("texFile_height_0", script)
        self.assertIn("#(#strengthMult, #strength, #normalStrength, #normal_strength) 0.600000", script)

    def test_corona_export_emits_independent_transforms_for_enabled_maps(self):
        material = {
            "id": "21386",
            "params": {"texture_scale": 1.0, "bump": 0.2},
            "base_color": {"name": "oak.jpg", "path": "oak.jpg"},
            "bump": {"name": "height.jpg", "path": "height.jpg", "map_kind": "height"},
            "normal": {"name": "normal.png", "path": "normal.png", "map_kind": "normal"},
            "surface": {
                "schema_version": 2,
                "mode": "combined",
                "maps": {
                    "base_color": {"enabled": True, "uv": {"repeat_u": 1, "repeat_v": 1}},
                    "height": {"enabled": True, "uv": {
                        "repeat_u": 2, "repeat_v": 3, "rotation_degrees": 90,
                        "crop_center_u": 0.3, "crop_center_v": 0.65,
                        "crop_size_u": 0.5, "crop_size_v": 0.4, "uv_channel": 2,
                    }},
                    "normal": {"enabled": True, "uv": {"repeat_u": 5, "repeat_v": 5}},
                },
            },
        }
        script = generate_corona_master_maxscript([material])

        self.assertIn("bmapBase_0.coords.U_Tiling = 1.000000", script)
        self.assertIn("bmapBase_0.coords.V_Tiling = 1.000000", script)
        self.assertIn("bmapBump_0.coords.U_Tiling = 1.000000", script)
        self.assertIn("bmapBump_0.coords.V_Tiling = 1.200000", script)
        self.assertIn("bmapBump_0.coords.W_Angle = 90.000000", script)
        self.assertIn("bmapBump_0.coords.mapChannel = 2", script)
        self.assertIn("bmapBump_0.coords.U_Offset = 0.900000", script)
        self.assertIn("bmapNormal_0.coords.U_Tiling = 5.000000", script)
        self.assertIn("bmapNormal_0.coords.V_Tiling = 5.000000", script)
        self.assertIn("ai4kSetBitmapInputGamma bmapBump_0 texFile_height_0 1.0", script)
        self.assertIn("addGammaToInput, #addGamma, #add_gamma) false", script)
        self.assertIn("coronaNormal_0.additionalBump = bmapBump_0", script)
        self.assertIn("m_0.baseBumpMapAmount = 0.20000", script)


if __name__ == "__main__":
    unittest.main()
