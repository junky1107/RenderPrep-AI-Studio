import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import main as main_module
from app.material_renderer import MaterialRenderError


def local_request(path: str):
    return main_module.Request({
        "type": "http",
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": [(b"origin", b"http://localhost:7860"), (b"host", b"localhost:7860")],
        "server": ("localhost", 7860),
        "client": ("127.0.0.1", 12345),
    })


class RenderEngineSelectionTests(unittest.TestCase):
    def test_corona_option_stays_disabled_until_runtime_preflight_confirms_it(self):
        root = Path(__file__).resolve().parents[1]
        html = (root / "app" / "static" / "index.html").read_text(encoding="utf-8")
        javascript = (root / "app" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('<option value="corona_max" disabled>', html)
        self.assertIn("option.disabled = corona.available !== true", javascript)
        self.assertIn("materialRenderEngineAvailability?.corona_max?.available !== true", javascript)

    def test_render_snapshot_freezes_selected_engine_and_corona_scene(self):
        cycles = main_module._normalized_render_settings_payload({"material": {"id": "oak"}})
        corona = main_module._normalized_render_settings_payload({
            "material": {"id": "oak"},
            "engine": "corona_max",
        })
        self.assertEqual(cycles["engine"], "cycles")
        self.assertNotIn("reference_scene_id", cycles)
        self.assertEqual(corona["engine"], "corona_max")
        self.assertEqual(corona["reference_scene_id"], "studio-generated-v1")
        with self.assertRaises(main_module.HTTPException):
            main_module._normalized_render_settings_payload({"engine": "vray"})
        with self.assertRaises(main_module.HTTPException):
            main_module._normalized_render_settings_payload({
                "engine": "corona_max",
                "reference_scene_id": "unregistered-scene",
            })

    def test_corona_dispatch_does_not_acquire_the_gpu_scheduler(self):
        snapshot = {"engine": "corona_max", "kind": "single", "material": {"id": "oak"}}
        expected = {"success": True, "engine": "corona_max"}
        with (
            patch.object(main_module.gpu_scheduler, "acquire", side_effect=AssertionError("GPU scheduler must not be used")),
            patch.object(main_module, "release_upscaler_model"),
            patch.object(main_module, "render_corona", return_value=expected) as render,
        ):
            result = main_module._render_material_snapshot(snapshot, None, threading.Event())
        self.assertEqual(result, expected)
        render.assert_called_once()

    def test_corona_batch_dispatches_through_the_serial_batch_backend(self):
        snapshot = {"engine": "corona_max", "kind": "batch", "materials": [{"id": "oak"}]}
        expected = {"success": True, "engine": "corona_max", "items": []}
        with (
            patch.object(main_module.gpu_scheduler, "acquire", side_effect=AssertionError("GPU scheduler must not be used")),
            patch.object(main_module, "release_upscaler_model"),
            patch.object(main_module, "render_corona_batch", return_value=expected) as render,
        ):
            result = main_module._render_material_snapshot(snapshot, None, threading.Event())
        self.assertEqual(result, expected)
        render.assert_called_once()

    def test_unknown_engine_fails_instead_of_falling_back(self):
        with self.assertRaisesRegex(MaterialRenderError, "engine"):
            main_module._render_material_snapshot({"engine": "unknown"}, None, threading.Event())

    def test_engine_probe_reports_status_without_exposing_install_paths(self):
        corona_report = {
            "engine": "corona_max",
            "available": False,
            "status": "missing_3dsmax",
            "reason": "3ds Max is missing",
            "max_version": None,
            "corona_version": None,
            "license": "not_checked",
            "executable": "C:/private/path/3dsmaxbatch.exe",
        }
        with (
            patch.object(main_module, "probe_corona_runtime", return_value=corona_report),
            patch.object(main_module, "find_blender_executable", return_value=Path("blender.exe")),
        ):
            result = main_module.api_material_render_engines(local_request("/api/material/render-engines"))
        self.assertTrue(result["engines"]["cycles"]["available"])
        self.assertFalse(result["engines"]["corona_max"]["available"])
        self.assertNotIn("executable", result["engines"]["corona_max"])


if __name__ == "__main__":
    unittest.main()
