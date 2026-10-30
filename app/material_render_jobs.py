"""Durable single-worker queue for local material renders."""

from __future__ import annotations

import hashlib
import json
import queue
import re
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from app.config import BASE_DIR, DATA_DIR


MAX_RENDER_SNAPSHOT_BYTES = 4 * 1024 * 1024
_IDEMPOTENCY_KEY = re.compile(r"^[^\x00-\x1f\x7f]{1,128}$")
_TERMINAL = {"completed", "failed", "cancelled"}
_RENDER_STAGES = {"preparing", "rendering", "denoising", "finalizing"}


class RenderJobError(RuntimeError):
    pass


class IdempotencyConflict(RenderJobError):
    pass


class RenderJobCancelled(RenderJobError):
    pass


Renderer = Callable[[Dict[str, Any], Callable[[Dict[str, Any]], None], threading.Event], Dict[str, Any]]


class MaterialRenderJobManager:
    """Serializes GPU renders, tracks honest stage progress, and recovers job state."""

    def __init__(
        self,
        database_path: Optional[Path] = None,
        renderer: Optional[Renderer] = None,
        auto_start: bool = True,
    ):
        self.database_path = Path(database_path) if database_path else DATA_DIR / "material_render_jobs.sqlite3"
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.renderer = renderer
        self._auto_start = auto_start
        self._queue: queue.Queue = queue.Queue()
        self._condition = threading.Condition(threading.RLock())
        self._cancel_events: Dict[str, threading.Event] = {}
        self._worker: Optional[threading.Thread] = None
        self._shutdown = False
        self._initialize_database()
        self._recover_jobs()
        if auto_start:
            self.start()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.database_path), timeout=10.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    def _initialize_database(self) -> None:
        with closing(self._connect()) as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS material_render_jobs (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    message TEXT NOT NULL,
                    request_json TEXT NOT NULL,
                    request_hash TEXT NOT NULL,
                    idempotency_key TEXT UNIQUE,
                    result_json TEXT,
                    progress_json TEXT,
                    error TEXT,
                    version INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(material_render_jobs)")}
            if "progress_json" not in columns:
                connection.execute("ALTER TABLE material_render_jobs ADD COLUMN progress_json TEXT")
            connection.commit()

    def _recover_jobs(self) -> None:
        now = self._now()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE material_render_jobs SET status = 'failed', stage = 'failed', "
                "message = 'Ứng dụng đã khởi động lại khi render đang chạy.', "
                "error = 'Ứng dụng đã khởi động lại khi render đang chạy.', result_json = NULL, "
                "version = version + 1, updated_at = ? WHERE status IN ('preparing', 'rendering', 'denoising', 'finalizing', 'cancelling')",
                (now,),
            )
            rows = connection.execute(
                "SELECT id FROM material_render_jobs WHERE status = 'queued' ORDER BY created_at, id"
            ).fetchall()
            connection.commit()
        for row in rows:
            self._queue.put(row["id"])

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def start(self) -> None:
        with self._condition:
            if self._shutdown:
                raise RenderJobError("Render queue đã dừng.")
            if self._worker and self._worker.is_alive():
                return
            self._worker = threading.Thread(target=self._work, name="MaterialRenderQueue", daemon=True)
            self._worker.start()

    def shutdown(self, timeout: float = 5.0) -> None:
        with self._condition:
            if self._shutdown:
                return
            self._shutdown = True
            for event in self._cancel_events.values():
                event.set()
            worker = self._worker
            while True:
                try:
                    queued_item = self._queue.get_nowait()
                except queue.Empty:
                    break
                else:
                    self._queue.task_done()
            self._queue.put(None)
        if worker and worker.is_alive():
            worker.join(max(0.0, timeout))

    def submit(self, snapshot: Dict[str, Any], idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        if not isinstance(snapshot, dict):
            raise RenderJobError("SceneSnapshot phải là một đối tượng JSON.")
        try:
            request_json = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
        except (TypeError, ValueError) as exc:
            raise RenderJobError("SceneSnapshot không phải JSON hữu hạn hợp lệ.") from exc
        if len(request_json.encode("utf-8")) > MAX_RENDER_SNAPSHOT_BYTES:
            raise RenderJobError("SceneSnapshot vượt quá giới hạn 4 MiB.")
        if idempotency_key is not None:
            if not isinstance(idempotency_key, str) or not _IDEMPOTENCY_KEY.fullmatch(idempotency_key):
                raise RenderJobError("Idempotency key không hợp lệ.")
        request_hash = hashlib.sha256(request_json.encode("utf-8")).hexdigest()
        queued_message = (
            "Đang chờ 3ds Max Batch/Corona trên CPU."
            if snapshot.get("engine", "cycles") == "corona_max"
            else "Đang chờ GPU render Cycles."
        )
        now = self._now()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            if idempotency_key:
                existing = connection.execute(
                    "SELECT id, request_hash FROM material_render_jobs WHERE idempotency_key = ?",
                    (idempotency_key,),
                ).fetchone()
                if existing:
                    connection.rollback()
                    if existing["request_hash"] != request_hash:
                        raise IdempotencyConflict("Idempotency key đã được dùng cho một SceneSnapshot khác.")
                    return self.get(existing["id"])
            job_id = uuid.uuid4().hex
            connection.execute(
                "INSERT INTO material_render_jobs "
                "(id, status, stage, message, request_json, request_hash, idempotency_key, version, created_at, updated_at) "
                "VALUES (?, 'queued', 'queued', ?, ?, ?, ?, 1, ?, ?)",
                (job_id, queued_message, request_json, request_hash, idempotency_key, now, now),
            )
            connection.commit()
        self._queue.put(job_id)
        self._notify()
        if self._auto_start and self.renderer is not None:
            self.start()
        return self.get(job_id)

    def get(self, job_id: str) -> Optional[Dict[str, Any]]:
        with closing(self._connect()) as connection:
            row = connection.execute("SELECT * FROM material_render_jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        result = json.loads(row["result_json"]) if row["status"] == "completed" and row["result_json"] else None
        progress = json.loads(row["progress_json"]) if row["progress_json"] else None
        return {
            "id": row["id"],
            "status": row["status"],
            "stage": row["stage"],
            "message": row["message"],
            "version": int(row["version"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "error": row["error"],
            "result": result,
            "progress": progress,
        }

    def cancel(self, job_id: str) -> bool:
        event = None
        with self._condition:
            job = self.get(job_id)
            if job is None or job["status"] in _TERMINAL or job["status"] == "cancelling":
                return False
            event = self._cancel_events.get(job_id)
            if job["status"] == "queued":
                self._set_state(job_id, "cancelled", "cancelled", "Render đã được hủy trước khi chạy.", error=None)
                return True
            self._set_state(job_id, "cancelling", "cancelling", "Đang dừng tiến trình render.", error=None)
            if event:
                event.set()
            return True

    def wait_for_terminal(self, job_id: str, timeout: float = 5.0) -> Optional[Dict[str, Any]]:
        deadline = time.monotonic() + timeout
        with self._condition:
            while True:
                job = self.get(job_id)
                if job is None or job["status"] in _TERMINAL:
                    return job
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return job
                self._condition.wait(remaining)

    def wait_for_change(self, job_id: str, after_version: int, timeout: float = 15.0) -> Optional[Dict[str, Any]]:
        deadline = time.monotonic() + timeout
        with self._condition:
            while True:
                job = self.get(job_id)
                if job is None or job["version"] > after_version or job["status"] in _TERMINAL:
                    return job
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return job
                self._condition.wait(remaining)

    def _notify(self) -> None:
        with self._condition:
            self._condition.notify_all()

    def _set_state(
        self,
        job_id: str,
        status: str,
        stage: str,
        message: str,
        error: Optional[str] = None,
        result: Optional[Dict[str, Any]] = None,
        progress: Optional[Dict[str, Any]] = None,
        expected_statuses: Optional[set] = None,
    ) -> bool:
        result_json = json.dumps(result, ensure_ascii=False, allow_nan=False) if result is not None else None
        progress_json = json.dumps(progress, ensure_ascii=False, allow_nan=False) if progress is not None else None
        with closing(self._connect()) as connection:
            if progress is None:
                query = (
                    "UPDATE material_render_jobs SET status = ?, stage = ?, message = ?, error = ?, result_json = ?, "
                    "version = version + 1, updated_at = ? WHERE id = ?"
                )
                parameters = [status, stage, message[:500], error[:2000] if error else None, result_json, self._now(), job_id]
            else:
                query = (
                    "UPDATE material_render_jobs SET status = ?, stage = ?, message = ?, error = ?, result_json = ?, "
                    "progress_json = ?, version = version + 1, updated_at = ? WHERE id = ?"
                )
                parameters = [status, stage, message[:500], error[:2000] if error else None, result_json, progress_json, self._now(), job_id]
            if expected_statuses is not None:
                values = sorted(expected_statuses)
                if not values:
                    return False
                query += " AND status IN (" + ", ".join("?" for _ in values) + ")"
                parameters.extend(values)
            cursor = connection.execute(query, parameters)
            connection.commit()
        changed = cursor.rowcount == 1
        if changed:
            self._notify()
        return changed

    def _claim_queued_job(self, job_id: str, cancel_event: threading.Event) -> bool:
        """Atomically transition queued -> preparing so a racing cancel cannot be lost."""
        with self._condition:
            self._cancel_events[job_id] = cancel_event
            try:
                with closing(self._connect()) as connection:
                    connection.execute("BEGIN IMMEDIATE")
                    row = connection.execute(
                        "SELECT request_json FROM material_render_jobs WHERE id = ? AND status = 'queued'",
                        (job_id,),
                    ).fetchone()
                    if row is None:
                        connection.rollback()
                        self._cancel_events.pop(job_id, None)
                        return False
                    snapshot = json.loads(row["request_json"])
                    engine_message = (
                        "Đang chuẩn bị 3ds Max Batch/Corona trên CPU."
                        if snapshot.get("engine", "cycles") == "corona_max"
                        else "Đang chuẩn bị vật liệu và ưu tiên GPU cho Cycles."
                    )
                    cursor = connection.execute(
                        "UPDATE material_render_jobs SET status = 'preparing', stage = 'preparing', "
                        "message = ?, error = NULL, result_json = NULL, version = version + 1, updated_at = ? "
                        "WHERE id = ? AND status = 'queued'",
                        (engine_message, self._now(), job_id),
                    )
                    connection.commit()
            except Exception:
                self._cancel_events.pop(job_id, None)
                raise
            if cursor.rowcount != 1:
                self._cancel_events.pop(job_id, None)
                return False
            self._notify()
            return True

    def _progress(self, job_id: str, update: Dict[str, Any]) -> None:
        stage = update.get("stage") if isinstance(update, dict) else None
        if stage not in _RENDER_STAGES:
            stage = "rendering"
        message = update.get("message") if isinstance(update, dict) else None
        if not isinstance(message, str) or not message.strip():
            message = "Renderer đang tính toán ảnh." if stage == "rendering" else f"Đang {stage}."
        current = self.get(job_id)
        if current and current["status"] == "cancelling":
            return
        self._set_state(
            job_id,
            stage,
            stage,
            message,
            progress=update.get("progress") if isinstance(update.get("progress"), dict) else None,
            expected_statuses={"preparing", "rendering", "denoising", "finalizing"},
        )

    def _work(self) -> None:
        while True:
            job_id = self._queue.get()
            if job_id is None:
                self._queue.task_done()
                return
            cancel_event = None
            try:
                current = self.get(job_id)
                if current is None or current["status"] != "queued":
                    continue
                if self.renderer is None:
                    self._set_state(
                        job_id,
                        "failed",
                        "failed",
                        "Chưa cấu hình renderer cho job.",
                        error="renderer unavailable",
                        expected_statuses={"queued"},
                    )
                    continue
                cancel_event = threading.Event()
                if not self._claim_queued_job(job_id, cancel_event):
                    continue
                with closing(self._connect()) as connection:
                    row = connection.execute("SELECT request_json FROM material_render_jobs WHERE id = ?", (job_id,)).fetchone()
                if row is None:
                    continue
                snapshot = json.loads(row["request_json"])
                if cancel_event.is_set():
                    raise RenderJobCancelled("Render đã được hủy.")
                result = self.renderer(snapshot, lambda update: self._progress(job_id, update), cancel_event)
                if cancel_event.is_set():
                    raise RenderJobCancelled("Render đã được hủy.")
                if not isinstance(result, dict):
                    raise RenderJobError("Renderer trả về kết quả không hợp lệ.")
                completed = self._set_state(
                    job_id,
                    "completed",
                    "completed",
                    "Render hoàn tất.",
                    result=result,
                    expected_statuses={"preparing", "rendering", "denoising", "finalizing"},
                )
                if not completed and cancel_event.is_set():
                    raise RenderJobCancelled("Render đã được hủy.")
            except RenderJobCancelled:
                self._set_state(
                    job_id,
                    "cancelled",
                    "cancelled",
                    "Render đã được hủy.",
                    expected_statuses={"cancelling", "preparing", "rendering", "denoising", "finalizing"},
                )
            except Exception as exc:
                failed = self._set_state(
                    job_id,
                    "failed",
                    "failed",
                    "Render thất bại.",
                    error=str(exc),
                    expected_statuses={"preparing", "rendering", "denoising", "finalizing"},
                )
                if not failed and cancel_event is not None and cancel_event.is_set():
                    self._set_state(
                        job_id,
                        "cancelled",
                        "cancelled",
                        "Render đã được hủy.",
                        expected_statuses={"cancelling"},
                    )
            finally:
                with self._condition:
                    self._cancel_events.pop(job_id, None)
                self._queue.task_done()
