import sys
import json
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch


from runtime_paths import get_runtime_root

PORTABLE_ROOT = get_runtime_root()
if str(PORTABLE_ROOT) not in sys.path:
    sys.path.insert(0, str(PORTABLE_ROOT))

from app.material_render_jobs import (  # noqa: E402
    IdempotencyConflict,
    MaterialRenderJobManager,
    RenderJobCancelled,
)
from app import main as main_module  # noqa: E402


class MaterialRenderJobTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary_directory.name) / "render-jobs.sqlite3"

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_progress_and_completed_result_are_persisted_across_manager_restart(self):
        started = threading.Event()

        def renderer(snapshot, progress_callback, cancel_event):
            started.set()
            progress_callback({
                "stage": "rendering",
                "message": "Đang render 1/2 • Oak Board",
                "progress": {"current": 1, "total": 2, "items": [{"name": "Oak Board", "status": "completed"}]},
            })
            return {"success": True, "image_url": "/result.png", "width": 512, "height": 512}

        manager = MaterialRenderJobManager(self.database, renderer=renderer, auto_start=True)
        try:
            submitted = manager.submit({"material": {"id": "wood"}}, idempotency_key="request-1")
            self.assertTrue(started.wait(2))
            completed = manager.wait_for_terminal(submitted["id"], timeout=3)
            self.assertEqual(completed["status"], "completed")
            self.assertEqual(completed["result"]["width"], 512)
            self.assertEqual(completed["stage"], "completed")
            self.assertEqual(completed["progress"]["current"], 1)
        finally:
            manager.shutdown()

        restored = MaterialRenderJobManager(self.database, renderer=renderer, auto_start=False)
        try:
            persisted = restored.get(submitted["id"])
            self.assertEqual(persisted["status"], "completed")
            self.assertEqual(persisted["result"]["image_url"], "/result.png")
            self.assertEqual(persisted["progress"]["total"], 2)
        finally:
            restored.shutdown()

    def test_queued_engine_message_names_the_actual_renderer_and_device(self):
        manager = MaterialRenderJobManager(
            self.database,
            renderer=lambda *_: {"success": True},
            auto_start=False,
        )
        try:
            cycles = manager.submit({"engine": "cycles", "material": {"id": "cycles"}})
            corona = manager.submit({"engine": "corona_max", "material": {"id": "corona"}})
            self.assertIn("GPU", cycles["message"])
            self.assertIn("Corona", corona["message"])
            self.assertIn("CPU", corona["message"])
            self.assertNotIn("GPU", corona["message"])
        finally:
            manager.shutdown()

    def test_cancel_signals_running_worker_and_never_exposes_partial_result(self):
        started = threading.Event()

        def renderer(snapshot, progress_callback, cancel_event):
            progress_callback({"stage": "rendering", "message": "Đang render 1/2: Oak Board", "progress": {"current": 1, "total": 2, "items": [{"name": "Oak Board", "status": "completed"}]}})
            progress_callback({"stage": "rendering", "message": "Cycles đang tính ảnh."})
            started.set()
            while not cancel_event.wait(0.01):
                pass
            raise RenderJobCancelled("cancelled")

        manager = MaterialRenderJobManager(self.database, renderer=renderer, auto_start=True)
        try:
            submitted = manager.submit({"material": {"id": "wood"}})
            self.assertTrue(started.wait(2))
            self.assertTrue(manager.cancel(submitted["id"]))
            cancelled = manager.wait_for_terminal(submitted["id"], timeout=3)
            self.assertEqual(cancelled["status"], "cancelled")
            self.assertIsNone(cancelled["result"])
            self.assertEqual(cancelled["progress"]["items"][0]["name"], "Oak Board")
        finally:
            manager.shutdown()

    def test_cancel_wins_if_worker_has_read_queued_state_but_not_claimed_job(self):
        worker_read_queued = threading.Event()
        allow_worker_to_continue = threading.Event()
        renderer_calls = []

        def renderer(snapshot, progress_callback, cancel_event):
            renderer_calls.append(snapshot)
            return {"success": True, "image_url": "/result.png", "width": 256, "height": 256}

        manager = MaterialRenderJobManager(self.database, renderer=renderer, auto_start=False)
        try:
            submitted = manager.submit({"material": {"id": "wood"}})
            original_get = manager.get

            def pause_after_worker_reads_queued(job_id):
                job = original_get(job_id)
                if (
                    threading.current_thread().name == "MaterialRenderQueue"
                    and job_id == submitted["id"]
                    and job is not None
                    and job["status"] == "queued"
                    and not worker_read_queued.is_set()
                ):
                    worker_read_queued.set()
                    allow_worker_to_continue.wait(2)
                return job

            manager.get = pause_after_worker_reads_queued
            manager.start()
            self.assertTrue(worker_read_queued.wait(2))
            self.assertTrue(manager.cancel(submitted["id"]))
            allow_worker_to_continue.set()
            manager._queue.join()

            final = manager.wait_for_terminal(submitted["id"], timeout=2)
            self.assertEqual(final["status"], "cancelled")
            self.assertEqual(renderer_calls, [])
        finally:
            allow_worker_to_continue.set()
            manager.shutdown()

    def test_idempotency_key_reuses_identical_snapshot_and_rejects_different_snapshot(self):
        started = threading.Event()
        release = threading.Event()

        def renderer(snapshot, progress_callback, cancel_event):
            started.set()
            release.wait(1)
            return {"success": True}

        manager = MaterialRenderJobManager(self.database, renderer=renderer, auto_start=True)
        try:
            first = manager.submit({"material": {"id": "wood"}}, idempotency_key="same-key")
            second = manager.submit({"material": {"id": "wood"}}, idempotency_key="same-key")
            self.assertEqual(first["id"], second["id"])
            with self.assertRaises(IdempotencyConflict):
                manager.submit({"material": {"id": "metal"}}, idempotency_key="same-key")
        finally:
            release.set()
            manager.shutdown()

    def test_queued_snapshot_is_resumed_after_application_restart(self):
        paused = MaterialRenderJobManager(
            self.database,
            renderer=lambda *_: {"success": True},
            auto_start=False,
        )
        queued = paused.submit({"material": {"id": "restart-wood"}})
        paused.shutdown()

        resumed = MaterialRenderJobManager(
            self.database,
            renderer=lambda *_: {"success": True, "device": "GPU"},
            auto_start=True,
        )
        try:
            completed = resumed.wait_for_terminal(queued["id"], timeout=3)
            self.assertEqual(completed["status"], "completed")
            self.assertEqual(completed["result"]["device"], "GPU")
        finally:
            resumed.shutdown()

    def test_existing_job_database_is_migrated_with_progress_storage(self):
        with sqlite3.connect(self.database) as connection:
            connection.execute("""
                CREATE TABLE material_render_jobs (
                    id TEXT PRIMARY KEY, status TEXT NOT NULL, stage TEXT NOT NULL, message TEXT NOT NULL,
                    request_json TEXT NOT NULL, request_hash TEXT NOT NULL, idempotency_key TEXT UNIQUE,
                    result_json TEXT, error TEXT, version INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                )
            """)
        manager = MaterialRenderJobManager(self.database, renderer=lambda *_: {"success": True}, auto_start=False)
        try:
            with sqlite3.connect(self.database) as connection:
                columns = {row[1] for row in connection.execute("PRAGMA table_info(material_render_jobs)")}
            self.assertIn("progress_json", columns)
        finally:
            manager.shutdown()

    def test_worker_crash_is_persisted_as_failed_without_result(self):
        def crashed_renderer(*_):
            raise RuntimeError("simulated GPU worker crash")

        manager = MaterialRenderJobManager(self.database, renderer=crashed_renderer, auto_start=True)
        try:
            submitted = manager.submit({"material": {"id": "crash-wood"}})
            failed = manager.wait_for_terminal(submitted["id"], timeout=3)
            self.assertEqual(failed["status"], "failed")
            self.assertIn("simulated GPU worker crash", failed["error"])
            self.assertIsNone(failed["result"])
        finally:
            manager.shutdown()

    def test_api_returns_accepted_job_and_prevents_result_access_until_complete(self):
        manager = MaterialRenderJobManager(self.database, renderer=lambda *_: {"success": True}, auto_start=False)
        request = main_module.Request({
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/material/render-jobs",
            "raw_path": b"/api/material/render-jobs",
            "query_string": b"",
            "headers": [(b"origin", b"http://localhost:7860"), (b"host", b"localhost:7860")],
            "server": ("localhost", 7860),
            "client": ("127.0.0.1", 12345),
        })
        try:
            with patch.object(main_module, "_material_render_job_manager", manager):
                response = main_module.api_submit_material_render_job(request, {"material": {"id": "wood"}})
                payload = json.loads(response.body.decode("utf-8"))
                self.assertEqual(response.status_code, 202)
                self.assertEqual(payload["status"], "queued")
                self.assertIsNone(payload["result"])

                with self.assertRaises(main_module.HTTPException) as unavailable:
                    main_module.api_download_material_render_result(request, payload["id"])
                self.assertEqual(unavailable.exception.status_code, 409)

                cancelled = main_module.api_cancel_material_render_job(request, payload["id"])
                self.assertTrue(cancelled["accepted"])
                self.assertEqual(cancelled["job"]["status"], "cancelled")
        finally:
            manager.shutdown()

    def test_batch_api_accepts_material_snapshots_and_common_render_settings(self):
        manager = MaterialRenderJobManager(self.database, renderer=lambda *_: {"success": True}, auto_start=False)
        request = main_module.Request({
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/material/render-batches",
            "raw_path": b"/api/material/render-batches",
            "query_string": b"",
            "headers": [(b"origin", b"http://localhost:7860"), (b"host", b"localhost:7860")],
            "server": ("localhost", 7860),
            "client": ("127.0.0.1", 12345),
        })
        payload = {
            "materials": [
                {"id": "wood-1", "custom_name": "Oak Board", "params": {"roughness": 0.3}},
                {"id": "wood-2", "custom_name": "Dark Oak", "params": {"roughness": 0.6}},
            ],
            "width": 2048,
            "height": 1152,
            "samples": 256,
            "denoise": True,
        }
        try:
            with patch.object(main_module, "_material_render_job_manager", manager):
                response = main_module.api_submit_material_render_batch(request, payload)
                data = json.loads(response.body.decode("utf-8"))
                self.assertEqual(response.status_code, 202)
                self.assertEqual(data["status"], "queued")
                queued = manager.get(data["id"])
                with closing(manager._connect()) as connection:
                    stored_snapshot = json.loads(
                        connection.execute(
                            "SELECT request_json FROM material_render_jobs WHERE id = ?", (data["id"],)
                        ).fetchone()["request_json"]
                    )
                self.assertEqual(stored_snapshot["kind"], "batch")
                self.assertEqual(len(stored_snapshot["materials"]), 2)
                self.assertEqual(stored_snapshot["width"], 2048)
                self.assertEqual(stored_snapshot["height"], 1152)
                self.assertTrue(stored_snapshot["denoise"])
                self.assertIsNone(queued["result"])
        finally:
            manager.shutdown()

    def test_batch_api_rejects_empty_or_oversized_material_lists(self):
        manager = MaterialRenderJobManager(self.database, renderer=lambda *_: {"success": True}, auto_start=False)
        request = main_module.Request({
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/material/render-batches",
            "raw_path": b"/api/material/render-batches",
            "query_string": b"",
            "headers": [(b"origin", b"http://localhost:7860"), (b"host", b"localhost:7860")],
            "server": ("localhost", 7860),
            "client": ("127.0.0.1", 12345),
        })
        try:
            with patch.object(main_module, "_material_render_job_manager", manager):
                for materials in ([], [{"id": str(index)} for index in range(101)]):
                    with self.subTest(count=len(materials)):
                        with self.assertRaises(main_module.HTTPException) as error:
                            main_module.api_submit_material_render_batch(request, {"materials": materials})
                        self.assertEqual(error.exception.status_code, 422)
        finally:
            manager.shutdown()

    def test_material_api_rejects_same_origin_remote_tunnel_hosts(self):
        request = main_module.Request({
            "type": "http",
            "http_version": "1.1",
            "method": "GET",
            "scheme": "https",
            "path": "/api/material/render-jobs/abc",
            "raw_path": b"/api/material/render-jobs/abc",
            "query_string": b"",
            "headers": [
                (b"origin", b"https://example.ngrok.app"),
                (b"host", b"example.ngrok.app"),
            ],
            "server": ("127.0.0.1", 7860),
            "client": ("127.0.0.1", 12345),
        })

        with self.assertRaises(main_module.HTTPException) as blocked:
            main_module._require_local_same_origin(request)

        self.assertEqual(blocked.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
