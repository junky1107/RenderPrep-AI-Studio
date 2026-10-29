import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image


from runtime_paths import get_runtime_root

PORTABLE_ROOT = get_runtime_root()
if str(PORTABLE_ROOT) not in sys.path:
    sys.path.insert(0, str(PORTABLE_ROOT))

from app.material_renderer import MaterialRenderCancelled, MaterialRenderError, _run_cancellable_process  # noqa: E402
from app import material_renderer  # noqa: E402


class MaterialRenderProcessTests(unittest.TestCase):
    def test_render_request_preserves_product_ring_preview_model(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            output_dir = root / "outputs"
            temp_dir = root / "temp"
            temp_dir.mkdir()
            worker_specs = []

            def fake_worker(command, cwd, timeout_seconds, cancel_event, progress_callback):
                request_path = Path(command[-1])
                spec = json.loads(request_path.read_text(encoding="utf-8"))
                worker_specs.append(spec)
                Image.new("RGB", (spec["width"], spec["height"]), color=(110, 65, 30)).save(spec["output_path"], format="PNG")
                Path(spec["metadata_path"]).write_text(
                    json.dumps({"device": "CPU", "device_name": "CPU", "warnings": []}),
                    encoding="utf-8",
                )
                return 0, "render complete"

            with patch.object(material_renderer, "RENDER_OUTPUT_DIR", output_dir), \
                    patch.object(material_renderer, "TEMP_DIR", temp_dir), \
                    patch.object(material_renderer, "find_blender_executable", return_value=root / "blender.exe"), \
                    patch.object(material_renderer, "_run_cancellable_process", side_effect=fake_worker):
                material_renderer.render_material_cycles(
                    material={"id": "21006", "custom_name": "21006 ring", "preview_model": "product_ring", "params": {}},
                    width=256,
                    height=256,
                    samples=16,
                    output_path=output_dir / "product-ring.png",
                )

            self.assertEqual(worker_specs[0]["preview_model"], "product_ring")

    def test_batch_render_uses_material_names_and_continues_after_one_material_fails(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            output_dir = root / "outputs"
            materials = [
                {"id": "oak-1", "custom_name": "Oak Board", "params": {}},
                {"id": "bad", "custom_name": "../Bad:Name", "params": {}},
                {"id": "oak-2", "custom_name": "Oak Board", "params": {}},
            ]
            calls = []
            progress = []

            def fake_render(*, material, output_path, **kwargs):
                calls.append((material["id"], Path(output_path)))
                if material["id"] == "bad":
                    raise MaterialRenderError("bad material")
                kwargs["progress_callback"]({
                    "stage": "rendering",
                    "message": "Sample 8/16",
                    "progress": {"percent": 50, "samples": 8, "samples_total": 16},
                })
                Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                Image.new("RGB", (kwargs["width"], kwargs["height"]), color=(20, 30, 40)).save(output_path)
                relative = Path(output_path).resolve().relative_to(output_dir.resolve()).as_posix()
                return {
                    "success": True,
                    "image_path": str(Path(output_path).resolve()),
                    "image_url": "/files/outputs/material_renders/" + relative,
                    "width": kwargs["width"],
                    "height": kwargs["height"],
                    "samples": kwargs["samples"],
                    "engine": "Cycles",
                    "device": "GPU",
                    "warnings": [],
                }

            with patch.object(material_renderer, "RENDER_OUTPUT_DIR", output_dir), \
                    patch.object(material_renderer, "render_material_cycles", side_effect=fake_render):
                result = material_renderer.render_material_batch_cycles(
                    materials=materials,
                    width=256,
                    height=192,
                    samples=16,
                    denoise=False,
                    progress_callback=progress.append,
                    scene_preset="wood_corner",
                )

            self.assertEqual(result["total_count"], 3)
            self.assertEqual(result["completed_count"], 2)
            self.assertEqual(result["failed_count"], 1)
            self.assertEqual([item["status"] for item in result["items"]], ["completed", "failed", "completed"])
            self.assertEqual([item["id"] for item in result["items"]], ["oak-1", "bad", "oak-2"])
            self.assertEqual(calls[0][1].parent.name, "oak-1")
            self.assertEqual(calls[0][1].name, "Oak Board.png")
            self.assertEqual(calls[1][1].parent.name, "bad")
            self.assertEqual(calls[1][1].name, "_Bad_Name.png")
            self.assertNotEqual(calls[0][1].parent, calls[2][1].parent)
            self.assertTrue(all(path.resolve().is_relative_to(output_dir.resolve()) for _, path in calls))
            self.assertTrue(calls[0][1].is_file())
            self.assertEqual(progress[-1]["progress"]["current"], 3)
            self.assertEqual(progress[-1]["progress"]["failed"], 1)
            self.assertEqual(progress[-1]["progress"]["percent"], 100)
            self.assertTrue(any(item.get("progress", {}).get("percent", 0) > 0 for item in progress))
            self.assertNotIn("image_path", result["items"][0])

    def test_batch_render_checks_cancellation_between_materials(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_dir = Path(temporary_directory) / "outputs"
            cancel_event = threading.Event()
            calls = []
            progress = []

            def fake_render(*, material, **kwargs):
                calls.append(material["id"])
                cancel_event.set()
                return {
                    "success": True,
                    "image_path": str(output_dir / material["id"] / "render.png"),
                    "image_url": "/render.png",
                    "width": 256,
                    "height": 256,
                    "samples": 16,
                    "engine": "Cycles",
                    "device": "GPU",
                    "warnings": [],
                }

            with patch.object(material_renderer, "RENDER_OUTPUT_DIR", output_dir), \
                    patch.object(material_renderer, "render_material_cycles", side_effect=fake_render):
                with self.assertRaises(MaterialRenderCancelled):
                    material_renderer.render_material_batch_cycles(
                        materials=[
                            {"id": "one", "custom_name": "One", "params": {}},
                            {"id": "two", "custom_name": "Two", "params": {}},
                        ],
                        width=256,
                        height=256,
                        samples=16,
                        cancel_event=cancel_event,
                        progress_callback=progress.append,
                    )

            self.assertEqual(calls, ["one"])
            self.assertEqual(progress[-1]["progress"]["items"][0]["status"], "completed")

    def test_single_render_rejects_output_path_outside_render_root(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            with patch.object(material_renderer, "RENDER_OUTPUT_DIR", root / "renders"):
                with self.assertRaises(MaterialRenderError):
                    material_renderer.render_material_cycles(
                        material={"id": "test", "params": {}},
                        width=256,
                        height=256,
                        samples=16,
                        output_path=root / "outside.png",
                    )

    def test_final_render_rejects_unsupported_output_bit_depth(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            with patch.object(material_renderer, "RENDER_OUTPUT_DIR", Path(temporary_directory) / "renders"):
                with self.assertRaises(MaterialRenderError):
                    material_renderer.render_material_cycles(
                        material={"id": "test", "params": {}},
                        width=256,
                        height=256,
                        samples=16,
                        output_depth=12,
                    )

    def test_running_blender_process_can_be_cancelled_and_streams_progress(self):
        cancel_event = threading.Event()
        progress = []
        with tempfile.TemporaryDirectory() as temporary_directory:
            command = [sys.executable, "-c", "import time; print('worker-started', flush=True); time.sleep(20)"]
            canceller = threading.Thread(target=lambda: (time.sleep(0.35), cancel_event.set()), daemon=True)
            canceller.start()

            with self.assertRaises(MaterialRenderCancelled):
                _run_cancellable_process(
                    command,
                    cwd=Path(temporary_directory),
                    timeout_seconds=30,
                    cancel_event=cancel_event,
                    progress_callback=progress.append,
                )

        self.assertTrue(any(item.get("stage") == "rendering" for item in progress))

    def test_nonzero_worker_exit_includes_captured_diagnostic_tail(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            command = [sys.executable, "-c", "import sys; print('worker-diagnostic', flush=True); sys.exit(7)"]
            return_code, output = _run_cancellable_process(
                command,
                cwd=Path(temporary_directory),
                timeout_seconds=5,
                cancel_event=None,
                progress_callback=None,
            )

        self.assertEqual(return_code, 7)
        self.assertIn("worker-diagnostic", output)

    def test_cycles_progress_reports_sample_count_and_percent_from_worker_log(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            command = [sys.executable, "-c", "print('Sample 32/256', flush=True)"]
            progress = []
            _run_cancellable_process(
                command,
                cwd=Path(temporary_directory),
                timeout_seconds=5,
                cancel_event=None,
                progress_callback=progress.append,
            )

        sample_update = next(item for item in progress if item.get("progress", {}).get("samples") == 32)
        self.assertEqual(sample_update["progress"]["samples_total"], 256)
        self.assertGreater(sample_update["progress"]["percent"], 0)
        self.assertLessEqual(sample_update["progress"]["percent"], 90)

    def test_final_image_is_validated_then_atomically_moved_out_of_temp_storage(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            output_dir = root / "outputs"
            temp_dir = root / "temp"
            temp_dir.mkdir()
            progress = []
            worker_specs = []

            def fake_worker(command, cwd, timeout_seconds, cancel_event, progress_callback):
                request_path = Path(command[-1])
                spec = json.loads(request_path.read_text(encoding="utf-8"))
                worker_specs.append(spec)
                Image.new("RGB", (spec["width"], spec["height"]), color=(110, 65, 30)).save(spec["output_path"], format="PNG")
                Path(spec["metadata_path"]).write_text(
                    json.dumps({"device": "GPU", "device_name": "Test GPU", "warnings": []}),
                    encoding="utf-8",
                )
                progress_callback({"stage": "rendering", "message": "rendering"})
                return 0, "render complete"

            with patch.object(material_renderer, "RENDER_OUTPUT_DIR", output_dir), \
                    patch.object(material_renderer, "TEMP_DIR", temp_dir), \
                    patch.object(material_renderer, "find_blender_executable", return_value=root / "blender.exe"), \
                    patch.object(material_renderer, "_run_cancellable_process", side_effect=fake_worker):
                result = material_renderer.render_material_cycles(
                    material={"id": "test-wood", "custom_name": "Oak Board", "params": {"roughness": 0.3, "bump": 0.0, "ior": 0.5}},
                    width=256,
                    height=256,
                    samples=16,
                    denoise=False,
                    progress_callback=progress.append,
                    scene_preset="wood_corner",
                    output_depth=16,
                    noise_threshold=0.0025,
                )

            final_path = Path(result["image_path"])
            self.assertTrue(final_path.is_file())
            self.assertEqual(final_path.name, "Oak Board.png")
            with Image.open(final_path) as image:
                self.assertEqual(image.size, (256, 256))
            self.assertEqual(result["device_name"], "Test GPU")
            self.assertEqual(list(output_dir.rglob("*.png")), [final_path])
            self.assertEqual(list(temp_dir.iterdir()), [])
            self.assertIn("finalizing", [item["stage"] for item in progress])
            self.assertEqual(progress[-1]["progress"]["percent"], 100)
            self.assertEqual(worker_specs[0]["ior"], 0.5)
            self.assertFalse(worker_specs[0]["denoise"])
            self.assertEqual(worker_specs[0]["scene_preset"], "wood_corner")
            self.assertEqual(worker_specs[0]["scene"]["room"]["support_ring"], False)
            self.assertEqual(worker_specs[0]["scene"]["sphere"]["position"], [0.25, 1.275, 0.0])
            self.assertTrue(worker_specs[0]["scene_hash"])
            self.assertEqual(worker_specs[0]["output_depth"], 16)
            self.assertEqual(worker_specs[0]["noise_threshold"], 0.0025)
            self.assertFalse(result["denoise"])

    def test_progress_observer_failure_does_not_discard_a_valid_render(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            output_dir = root / "outputs"
            temp_dir = root / "temp"
            temp_dir.mkdir()

            def fake_worker(command, cwd, timeout_seconds, cancel_event, progress_callback):
                request_path = Path(command[-1])
                spec = json.loads(request_path.read_text(encoding="utf-8"))
                Image.new("RGB", (spec["width"], spec["height"]), color=(110, 65, 30)).save(spec["output_path"], format="PNG")
                Path(spec["metadata_path"]).write_text(json.dumps({
                    "device": "GPU", "device_name": "Test GPU", "blender_version": "4.5.14",
                    "warnings": [],
                }), encoding="utf-8")
                return 0, "render complete"

            def failing_progress(update):
                if update.get("stage") == "finalizing":
                    raise UnicodeEncodeError("cp1252", "Đang kiểm tra", 0, 1, "console encoding")

            with patch.object(material_renderer, "RENDER_OUTPUT_DIR", output_dir), \
                    patch.object(material_renderer, "TEMP_DIR", temp_dir), \
                    patch.object(material_renderer, "find_blender_executable", return_value=root / "blender.exe"), \
                    patch.object(material_renderer, "_run_cancellable_process", side_effect=fake_worker):
                result = material_renderer.render_material_cycles(
                    material={"id": "test-wood", "params": {"roughness": 0.3, "bump": 0.0}},
                    width=256,
                    height=256,
                    samples=16,
                    progress_callback=failing_progress,
                )

            self.assertTrue(Path(result["image_path"]).is_file())
            self.assertTrue(Path(result["metadata_path"]).is_file())
            self.assertEqual(list(output_dir.rglob("*.png")), [Path(result["image_path"])])


if __name__ == "__main__":
    unittest.main()
