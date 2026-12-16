import json
import sys
import tempfile
import threading
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image

from app import main as main_module
from app.material_renderer import _build_render_provenance, _resolve_cycles_roughness


class MaterialRenderSettingsFlowTests(unittest.TestCase):
    def test_cycles_roughness_uses_scene_calibration_without_changing_controls(self):
        corona_wood = {"material_response": {"roughness_multiplier": 0.7}}
        default_scene = {"material_response": {}}

        self.assertAlmostEqual(_resolve_cycles_roughness(0.4, corona_wood), 0.28)
        self.assertAlmostEqual(_resolve_cycles_roughness(0.4, default_scene), 0.4)
        self.assertAlmostEqual(_resolve_cycles_roughness(0.0, corona_wood), 0.0)

    def test_render_snapshot_uses_frozen_settings_for_single_preview_and_batch(self):
        settings = {
            "schema_version": 1,
            "lighting": {"key_power": 850},
            "color_management": {"exposure": -0.2},
        }
        snapshot = {
            "kind": "final",
            "material": {"id": "oak", "params": {"tiling_u": 2}},
            "materials": [{"id": "oak"}],
            "scene_preset": "wood_product_v1",
            "render_settings": settings,
        }
        with (
            patch.object(main_module.gpu_scheduler, "acquire", return_value=nullcontext()),
            patch.object(main_module, "release_upscaler_model"),
            patch.object(main_module, "render_material_cycles", return_value={"success": True}) as render_one,
        ):
            main_module._render_material_snapshot(snapshot, lambda _value: None, threading.Event())
        self.assertEqual(render_one.call_args.kwargs["render_settings"]["lighting"]["key_power"], 850.0)
        self.assertEqual(render_one.call_args.kwargs["material"]["params"]["tiling_u"], 2)

        snapshot.update({"kind": "preview", "preview_session_id": "a" * 32, "preview_revision": 1})
        with (
            patch.object(main_module.gpu_scheduler, "acquire", return_value=nullcontext()),
            patch.object(main_module, "release_upscaler_model"),
            patch.object(main_module, "_cleanup_old_material_previews"),
            patch.object(main_module, "render_material_cycles", return_value={"success": True}) as render_preview,
        ):
            main_module._render_material_snapshot(snapshot, lambda _value: None, threading.Event())
        self.assertEqual(render_preview.call_args.kwargs["render_settings"]["lighting"]["key_power"], 850.0)
        self.assertEqual(render_preview.call_args.kwargs["quality_profile"], "preview")

        snapshot["kind"] = "batch"
        with (
            patch.object(main_module.gpu_scheduler, "acquire", return_value=nullcontext()),
            patch.object(main_module, "release_upscaler_model"),
            patch.object(main_module, "render_material_batch_cycles", return_value={"success": True}) as render_batch,
        ):
            main_module._render_material_snapshot(snapshot, lambda _value: None, threading.Event())
        self.assertEqual(render_batch.call_args.kwargs["render_settings"]["color_management"]["exposure"], -0.2)

    def test_render_submission_normalizes_settings_and_rejects_unknown_fields(self):
        normalized = main_module._normalized_render_settings_payload({
            "scene_preset": "wood_product_v1",
            "render_settings": {"lighting": {"key_power": 900}},
        })
        self.assertEqual(normalized["render_settings"]["lighting"]["key_power"], 900.0)
        self.assertEqual(normalized["render_settings"]["lighting"]["key_size"], 2.5)
        with self.assertRaises(main_module.HTTPException) as error:
            main_module._normalized_render_settings_payload({
                "scene_preset": "wood_product_v1",
                "render_settings": {"worker": {"output": "C:/secret"}},
            })
        self.assertEqual(error.exception.status_code, 422)

    def test_render_provenance_records_texture_hashes_without_local_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            texture = Path(directory) / "oak.jpg"
            Image.new("RGB", (4, 2), (80, 45, 20)).save(texture)
            spec = {
                "name": "Oak",
                "base_color": str(texture),
                "bump": None,
                "normal": None,
                "noise": None,
                "level": 1.0,
                "roughness": 0.4,
                "cycles_roughness": 0.28,
                "cycles_roughness_multiplier": 0.7,
                "bump_amount": 0.5,
                "bump_distance_mm": 0.4,
                "uv_crop_center_u": 0.68,
                "uv_crop_center_v": 0.56,
                "uv_crop_size_u": 0.14,
                "uv_crop_size_v": 0.3,
                "scene": {"preset_id": "wood_product_v1", "lights": {"key_power": 700}},
                "scene_hash": "scene-hash",
                "width": 2048,
                "height": 2048,
                "samples": 512,
                "output_depth": 16,
            }
            provenance = _build_render_provenance(spec, {"device": "GPU", "blender_version": "4.5"})
            encoded = json.dumps(provenance, sort_keys=True)

        self.assertEqual(provenance["material"]["inputs"]["base_color"]["size"], [4, 2])
        self.assertEqual(provenance["quality"]["samples"], 512)
        self.assertEqual(provenance["material"]["params"]["uv_crop_center_u"], 0.68)
        self.assertEqual(provenance["material"]["params"]["uv_crop_size_v"], 0.3)
        self.assertEqual(provenance["material"]["params"]["roughness"], 0.4)
        self.assertEqual(provenance["material"]["params"]["cycles_roughness"], 0.28)
        self.assertEqual(provenance["material"]["params"]["cycles_roughness_multiplier"], 0.7)
        self.assertEqual(provenance["worker"]["blender_version"], "4.5")
        self.assertNotIn(str(texture), encoded)
        self.assertEqual(len(provenance["snapshot_hash"]), 64)


if __name__ == "__main__":
    unittest.main()
