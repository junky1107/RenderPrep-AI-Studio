import os
import sys
import time
import tempfile
import threading
import unittest
import hashlib
import json
import math
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image

from app import corona_render_worker, material_render_backend


class CoronaRenderBackendTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.max_batch = self.root / "3dsmaxbatch.exe"
        self.max_batch.write_bytes(b"test executable placeholder")
        self.plugin = self.root / "plugins" / "CoronaRenderer.dlr"
        self.plugin.parent.mkdir()
        self.plugin.write_bytes(b"test plugin placeholder")
        self.texture = self.root / "oak grain.png"
        Image.new("RGB", (8, 4), (128, 96, 60)).save(self.texture)
        self.template = self.root / "corona_render_job.ms"
        self.template.write_text("global ai4kJob = __AI4K_JOB_CONFIG__\n", encoding="utf-8")
        self.jobs = self.root / "jobs"
        self.outputs = self.root / "outputs"

    def tearDown(self):
        self.temp.cleanup()

    def _snapshot(self):
        return {
            "engine": "corona_max",
            "kind": "final",
            "material": {
                "id": "21386",
                "custom_name": "Oak 21386",
                "base_color": {"name": self.texture.name, "path": str(self.texture)},
                "bump": {},
                "normal": {},
                "noise": {},
                "params": {"level": 1.0, "roughness": 0.4, "bump": 0.2, "ior": 1.52},
            },
            "scene_preset": "wood_product_v1",
            "preview_model": "sphere",
            "width": 320,
            "height": 256,
            "samples": 12,
            "denoise": False,
            "output_depth": 8,
        }

    def _patch_runtime(self):
        return (
            patch.object(material_render_backend, "find_3dsmaxbatch_executable", return_value=self.max_batch),
            patch.object(material_render_backend, "find_corona_plugin", return_value=self.plugin),
            patch.object(corona_render_worker, "CORONA_JOB_DIR", self.jobs),
            patch.object(corona_render_worker, "RENDER_OUTPUT_DIR", self.outputs),
            patch.object(corona_render_worker, "CORONA_SCRIPT_TEMPLATE", self.template),
        )

    def test_runtime_probe_distinguishes_missing_max_and_corona(self):
        with patch.object(material_render_backend, "find_3dsmaxbatch_executable", return_value=None):
            missing_max = material_render_backend.probe_corona_runtime()
        self.assertFalse(missing_max["available"])
        self.assertEqual(missing_max["status"], "missing_3dsmax")

        with (
            patch.object(material_render_backend, "find_3dsmaxbatch_executable", return_value=self.max_batch),
            patch.object(material_render_backend, "find_corona_plugin", return_value=None),
        ):
            missing_corona = material_render_backend.probe_corona_runtime()
        self.assertFalse(missing_corona["available"])
        self.assertEqual(missing_corona["status"], "missing_corona")

    def test_render_uses_batch_executable_and_publishes_a_valid_fresh_image(self):
        original_digest = hashlib.sha256(self.texture.read_bytes()).hexdigest()

        def fake_process(command, cwd, timeout_seconds, cancel_event, progress_callback):
            self.assertEqual(command[0], str(self.max_batch))
            self.assertEqual(command[1], str(Path(cwd) / "job.ms"))
            # Simulate a source bitmap being replaced during a long render.
            Image.new("RGB", (8, 4), (1, 2, 3)).save(self.texture)
            Image.new("RGB", (320, 256), (100, 80, 50)).save(Path(cwd) / "render.png")
            return 0, "[AI4K_TONE_MAPPING] disabled\n[AI4K_RENDER_COMPLETE] engine=corona_max\n"

        patches = self._patch_runtime()
        with patches[0], patches[1], patches[2], patches[3], patches[4], patch.object(
            corona_render_worker, "_run_max_process", side_effect=fake_process
        ):
            result = corona_render_worker.render_corona(self._snapshot(), lambda _update: None, threading.Event())

        self.assertTrue(result["success"])
        self.assertEqual(result["engine"], "corona_max")
        self.assertEqual(result["width"], 320)
        self.assertEqual(result["height"], 256)
        self.assertEqual(result["parity_status"], "not_verified")
        metadata = json.loads(Path(result["metadata_path"]).read_text(encoding="utf-8"))
        self.assertEqual(metadata["material"]["maps"]["base_color"]["sha256"], original_digest)
        self.assertEqual(metadata["material"]["maps"]["base_color"]["uv_by_geometry"]["material"]["uv_channel"], 1)
        self.assertEqual(metadata["scene_transfer"]["neutral_white_lumens_per_watt"], 175.0)
        self.assertTrue(result["warnings"])
        image_path = Path(result["image_path"])
        self.assertTrue(image_path.is_relative_to(self.outputs.resolve()))
        with Image.open(image_path) as image:
            self.assertEqual(image.size, (320, 256))

    def test_generated_job_preserves_unicode_asset_paths_and_escapes_material_quotes(self):
        unicode_dir = self.root / "bản đồ gỗ"
        unicode_dir.mkdir()
        unicode_texture = unicode_dir / "vân óc chó.png"
        Image.new("RGB", (8, 4), (80, 50, 30)).save(unicode_texture)
        snapshot = self._snapshot()
        snapshot["material"]["custom_name"] = 'Wood "sample"'
        snapshot["material"]["base_color"] = {"name": unicode_texture.name, "path": str(unicode_texture)}
        captured = {}

        def fake_process(command, cwd, timeout_seconds, cancel_event, progress_callback):
            captured["script"] = (Path(cwd) / "job.ms").read_text(encoding="utf-8-sig")
            Image.new("RGB", (320, 256), (100, 80, 50)).save(Path(cwd) / "render.png")
            return 0, "[AI4K_TONE_MAPPING] disabled\n[AI4K_RENDER_COMPLETE] engine=corona_max\n"

        patches = self._patch_runtime()
        with patches[0], patches[1], patches[2], patches[3], patches[4], patch.object(
            corona_render_worker, "_run_max_process", side_effect=fake_process
        ):
            result = corona_render_worker.render_corona(snapshot, None, threading.Event())
        self.assertTrue(result["success"])
        self.assertIn('Wood \\\"sample\\\"', captured["script"])
        self.assertIn("textures\\\\base_color.png", captured["script"])

    def test_process_runner_kills_its_child_when_cancelled_or_timed_out(self):
        class FakeProcess:
            pid = 4242
            stdout = None

            def __init__(self):
                self.returncode = None
                self.terminated = False
                self.killed = False

            def poll(self):
                return self.returncode

            def wait(self, timeout=None):
                self.returncode = -15
                return self.returncode

            def terminate(self):
                self.terminated = True
                self.returncode = -15

            def kill(self):
                self.killed = True
                self.returncode = -9

        process = FakeProcess()
        cancel_event = threading.Event()
        timer = threading.Timer(0.03, cancel_event.set)
        timer.start()
        with (
            patch.object(corona_render_worker.subprocess, "Popen", return_value=process),
            patch.object(corona_render_worker.subprocess, "run", return_value=None),
        ):
            with self.assertRaises(corona_render_worker.CoronaRenderCancelled):
                corona_render_worker._run_max_process(["fake"], self.root, 10, cancel_event)
        timer.join()
        self.assertIsNotNone(process.returncode)

        timeout_process = FakeProcess()
        with (
            patch.object(corona_render_worker.subprocess, "Popen", return_value=timeout_process),
            patch.object(corona_render_worker.subprocess, "run", return_value=None),
            patch.object(corona_render_worker.time, "monotonic", side_effect=[0.0, 1.0]),
        ):
            with self.assertRaises(corona_render_worker.CoronaRenderTimeout):
                corona_render_worker._run_max_process(["fake"], self.root, 0, threading.Event())
        self.assertIsNotNone(timeout_process.returncode)

    def test_render_fails_clearly_when_runtime_or_license_is_unavailable(self):
        with patch.object(
            corona_render_worker,
            "probe_corona_runtime",
            return_value={"available": False, "status": "missing_corona", "reason": "Corona plugin not found"},
        ):
            with self.assertRaisesRegex(corona_render_worker.CoronaBackendError, "Corona plugin not found"):
                corona_render_worker.render_corona(self._snapshot(), None, threading.Event())

        patches = self._patch_runtime()

        def license_failure(*_args, **_kwargs):
            return 1, "Chaos license checkout failed"

        with patches[0], patches[1], patches[2], patches[3], patches[4], patch.object(
            corona_render_worker, "_run_max_process", side_effect=license_failure
        ):
            with self.assertRaisesRegex(corona_render_worker.CoronaBackendError, "license"):
                corona_render_worker.render_corona(self._snapshot(), None, threading.Event())

    def test_enabled_missing_map_is_rejected_before_starting_max(self):
        snapshot = self._snapshot()
        snapshot["material"]["surface"] = {
            "schema_version": 2,
            "mode": "height",
            "maps": {"height": {"enabled": True}},
        }
        snapshot["material"]["bump"] = {"name": "missing.png", "path": str(self.root / "missing.png")}
        patches = self._patch_runtime()
        with patches[0], patches[1], patches[2], patches[3], patches[4], patch.object(
            corona_render_worker, "_run_max_process"
        ) as run_process:
            with self.assertRaisesRegex(corona_render_worker.CoronaBackendError, "height"):
                corona_render_worker.render_corona(snapshot, None, threading.Event())
        run_process.assert_not_called()

    def test_timeout_cancel_crash_and_missing_output_never_publish_a_result(self):
        patches = self._patch_runtime()
        for exception in (
            corona_render_worker.CoronaRenderTimeout("timeout"),
            corona_render_worker.CoronaRenderCancelled("cancelled"),
        ):
            with patches[0], patches[1], patches[2], patches[3], patches[4], patch.object(
                corona_render_worker, "_run_max_process", side_effect=exception
            ):
                with self.assertRaises(type(exception)):
                    corona_render_worker.render_corona(self._snapshot(), None, threading.Event())

        with patches[0], patches[1], patches[2], patches[3], patches[4], patch.object(
            corona_render_worker, "_run_max_process", return_value=(7, "MAX crashed")
        ):
            with self.assertRaisesRegex(corona_render_worker.CoronaBackendError, "MAX crashed"):
                corona_render_worker.render_corona(self._snapshot(), None, threading.Event())

        with patches[0], patches[1], patches[2], patches[3], patches[4], patch.object(
            corona_render_worker, "_run_max_process", return_value=(0, "[AI4K_TONE_MAPPING] disabled\n[AI4K_RENDER_COMPLETE]")
        ):
            with self.assertRaisesRegex(corona_render_worker.CoronaBackendError, "output"):
                corona_render_worker.render_corona(self._snapshot(), None, threading.Event())

    def test_render_requires_tone_mapping_off_confirmation_from_host(self):
        patches = self._patch_runtime()
        with patches[0], patches[1], patches[2], patches[3], patches[4], patch.object(
            corona_render_worker, "_run_max_process", return_value=(0, "[AI4K_RENDER_COMPLETE]")
        ):
            with self.assertRaisesRegex(corona_render_worker.CoronaBackendError, "tone mapping"):
                corona_render_worker.render_corona(self._snapshot(), None, threading.Event())

    def test_non_square_camera_fov_is_converted_from_vertical_to_horizontal(self):
        position, target, fov = corona_render_worker._camera_from_snapshot(
            {"camera_state": {"position": [0, 0, 0], "quaternion": [0, 0, 0, 1], "fov": 60}},
            {"camera": {"position": [0, 0, 1], "target": [0, 0, 0], "fov": 32}},
            16 / 9,
        )
        self.assertEqual(position, [0, 0, 0])
        self.assertEqual(target, [0, 1, 0])
        expected = math.degrees(2 * math.atan(math.tan(math.radians(60) / 2) * (16 / 9)))
        self.assertAlmostEqual(fov, expected)

    def test_fractional_pass_limit_and_output_outside_render_root_are_rejected(self):
        patches = self._patch_runtime()
        snapshot = self._snapshot()
        snapshot["samples"] = 12.5
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            with self.assertRaisesRegex(corona_render_worker.CoronaBackendError, "số nguyên"):
                corona_render_worker.render_corona(snapshot, None, threading.Event())

        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            with self.assertRaisesRegex(corona_render_worker.CoronaBackendError, "ngoài thư mục render"):
                corona_render_worker.render_corona(
                    self._snapshot(), None, threading.Event(), output_path=self.root / "outside.png"
                )

    def test_legacy_material_fails_explicitly_instead_of_being_rendered_as_physical(self):
        patches = self._patch_runtime()
        snapshot = self._snapshot()
        snapshot["material"]["params"]["corona_model"] = "legacy"
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            with self.assertRaisesRegex(corona_render_worker.CoronaBackendError, "Legacy"):
                corona_render_worker.render_corona(snapshot, None, threading.Event())


if __name__ == "__main__":
    unittest.main()
