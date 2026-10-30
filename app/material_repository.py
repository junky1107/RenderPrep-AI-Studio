"""Versioned, portable persistence for material-studio documents."""

from __future__ import annotations

import copy
import json
import math
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional

from app.config import BASE_DIR, DATA_DIR
from app.material_surface import MaterialSurfaceError, resolve_surface, serialize_surface


SCHEMA_VERSION = 3
MAX_DOCUMENT_BYTES = 2 * 1024 * 1024
MAX_ID_LENGTH = 128
MAP_SLOTS = ("base_color", "bump", "normal", "noise")
PORTABLE_PATH_PREFIX = "upgrade4k://"
_SAFE_ID = re.compile(r"^[^/\\\x00-\x1f\x7f]{1,128}$")


class MaterialDocumentError(ValueError):
    """A material document is malformed or exceeds a supported limit."""


class MaterialRevisionConflict(RuntimeError):
    """The document changed since the caller last loaded it."""

    def __init__(self, current_revision: int):
        self.current_revision = current_revision
        super().__init__(f"Material revision conflict; current revision is {current_revision}.")


def _check_json_tree(value: Any, depth: int = 0) -> None:
    if depth > 24:
        raise MaterialDocumentError("Cấu trúc vật liệu quá sâu.")
    if isinstance(value, float) and not math.isfinite(value):
        raise MaterialDocumentError("Thông số vật liệu phải là số hữu hạn.")
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str) or len(key) > 256:
                raise MaterialDocumentError("Tên trường dữ liệu vật liệu không hợp lệ.")
            _check_json_tree(child, depth + 1)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _check_json_tree(child, depth + 1)
    elif value is not None and not isinstance(value, (str, int, float, bool)):
        raise MaterialDocumentError("Dữ liệu vật liệu phải ở dạng JSON.")


def normalize_material_document(document: Dict[str, Any], base_dir: Path = BASE_DIR) -> Dict[str, Any]:
    """Validate and migrate legacy browser material records without guessing IOR."""
    if not isinstance(document, dict):
        raise MaterialDocumentError("Dữ liệu vật liệu phải là một đối tượng.")
    normalized = copy.deepcopy(document)
    material_id = normalized.get("id")
    if not isinstance(material_id, str) or not _SAFE_ID.fullmatch(material_id):
        raise MaterialDocumentError("Mã vật liệu không hợp lệ.")

    version = normalized.get("schema_version", normalized.get("schemaVersion", 1))
    if isinstance(version, bool) or not isinstance(version, int) or version not in (1, 2, SCHEMA_VERSION):
        raise MaterialDocumentError("Phiên bản dữ liệu vật liệu không được hỗ trợ.")
    normalized.pop("schemaVersion", None)
    if version < SCHEMA_VERSION:
        migration = normalized.get("migration") if isinstance(normalized.get("migration"), dict) else {}
        migration.setdefault("from_schema_version", version)
        migration["to_schema_version"] = SCHEMA_VERSION
        if version == 1:
            migration.setdefault("ior_policy", "preserve_unverified_value")
        normalized["migration"] = migration
    normalized["schema_version"] = SCHEMA_VERSION

    source = normalized.get("source")
    if source is not None:
        if not isinstance(source, dict):
            raise MaterialDocumentError("Thông tin thư mục nguồn không hợp lệ.")
        if source.get("version") != 1:
            raise MaterialDocumentError("Phiên bản thông tin nguồn không được hỗ trợ.")
        collection_id = source.get("collection_id")
        if not isinstance(collection_id, str) or not re.fullmatch(r"[0-9a-f]{16}", collection_id):
            raise MaterialDocumentError("Mã thư viện nguồn không hợp lệ.")
        material_key = source.get("material_key")
        if material_key != material_id:
            raise MaterialDocumentError("Mã định danh vật liệu không khớp thư mục nguồn.")
        relative_dir = source.get("relative_dir")
        if not isinstance(relative_dir, str) or len(relative_dir) > 1024 or "\\" in relative_dir:
            raise MaterialDocumentError("Đường dẫn tương đối của vật liệu không hợp lệ.")
        relative_path = PurePosixPath(relative_dir)
        if relative_path.is_absolute() or ".." in relative_path.parts or (relative_dir not in {"", "."} and not relative_path.parts):
            raise MaterialDocumentError("Thư mục nguồn phải là đường dẫn tương đối bên trong thư viện.")
        for key, limit in (("root_name", 256), ("display_code", 120)):
            value = source.get(key)
            if not isinstance(value, str) or not value or len(value) > limit or any(ord(ch) < 32 for ch in value):
                raise MaterialDocumentError(f"Trường {key} trong thông tin nguồn không hợp lệ.")
        if source.get("origin_status") not in {"known", "unknown"}:
            raise MaterialDocumentError("Trạng thái nguồn vật liệu không hợp lệ.")
        legacy_document_id = source.get("legacy_document_id")
        legacy_revision = source.get("legacy_revision")
        if (legacy_document_id is None) != (legacy_revision is None):
            raise MaterialDocumentError("Thông tin chuyển đổi tài liệu cũ chưa đầy đủ.")
        if legacy_document_id is not None:
            if not isinstance(legacy_document_id, str) or not _SAFE_ID.fullmatch(legacy_document_id):
                raise MaterialDocumentError("Mã tài liệu cũ không hợp lệ.")
            if isinstance(legacy_revision, bool) or not isinstance(legacy_revision, int) or legacy_revision < 1:
                raise MaterialDocumentError("Revision tài liệu cũ không hợp lệ.")

    revision = normalized.get("revision", 0)
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 0:
        raise MaterialDocumentError("Revision vật liệu không hợp lệ.")
    normalized["revision"] = revision

    name = normalized.get("custom_name", normalized.get("name", material_id))
    if not isinstance(name, str) or len(name) > 120:
        raise MaterialDocumentError("Tên vật liệu phải có tối đa 120 ký tự.")
    if "custom_name" in normalized:
        normalized["custom_name"] = name

    params = normalized.get("params", {})
    if not isinstance(params, dict):
        raise MaterialDocumentError("Thông số vật liệu không hợp lệ.")
    normalized["params"] = params
    texture_scale = params.get("texture_scale", 1.0)
    if isinstance(texture_scale, bool) or not isinstance(texture_scale, (int, float)):
        raise MaterialDocumentError("Scale vân phải là số từ 1.0 đến 3.0.")
    if not math.isfinite(float(texture_scale)) or not 1.0 <= float(texture_scale) <= 3.0:
        raise MaterialDocumentError("Scale vân phải nằm trong khoảng 1.0–3.0.")
    for key, default, minimum, maximum, label in (
        ("tiling_u", 1.0, 0.1, 12.0, "UV U"),
        ("tiling_v", 1.0, 0.1, 12.0, "UV V"),
        ("rotation", 0.0, -180.0, 180.0, "Góc xoay UV"),
        ("uv_crop_center_u", 0.5, 0.0, 1.0, "Tâm vùng cắt UV U"),
        ("uv_crop_center_v", 0.5, 0.0, 1.0, "Tâm vùng cắt UV V"),
        ("uv_crop_size_u", 1.0, 0.05, 1.0, "Kích thước vùng cắt UV U"),
        ("uv_crop_size_v", 1.0, 0.05, 1.0, "Kích thước vùng cắt UV V"),
        ("bump_distance_mm", 0.8, 0.0, 2.0, "Độ cao bump"),
    ):
        value = params.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise MaterialDocumentError(f"{label} phải là số.")
        if not math.isfinite(float(value)) or not minimum <= float(value) <= maximum:
            raise MaterialDocumentError(f"{label} phải nằm trong khoảng {minimum:g}–{maximum:g}.")
        if key == "bump_distance_mm":
            params[key] = float(value)
    for axis in ("u", "v"):
        center = float(params.get(f"uv_crop_center_{axis}", 0.5))
        size = float(params.get(f"uv_crop_size_{axis}", 1.0))
        if center < size / 2 or center + size / 2 > 1:
            raise MaterialDocumentError("Vùng cắt UV phải nằm trọn trong ảnh map.")
    if "corona_model" in params and params["corona_model"] not in ("physical", "legacy"):
        raise MaterialDocumentError("Loại vật liệu Corona không hợp lệ.")
    if "noise_target" in params and params["noise_target"] not in (
        "refraction", "roughness", "ior", "displacement", "opacity", "none"
    ):
        raise MaterialDocumentError("Cổng nối Noise không được hỗ trợ.")

    for slot in MAP_SLOTS:
        map_data = normalized.get(slot)
        if map_data is not None and not isinstance(map_data, dict):
            raise MaterialDocumentError(f"Map {slot} không hợp lệ.")
        if isinstance(map_data, dict):
            path = map_data.get("path")
            if path is not None and (not isinstance(path, str) or len(path) > 4096 or any(ord(ch) < 32 for ch in path)):
                raise MaterialDocumentError(f"Đường dẫn map {slot} không hợp lệ.")

    try:
        normalized["surface"] = serialize_surface(resolve_surface(normalized))
    except MaterialSurfaceError as exc:
        raise MaterialDocumentError("Cấu hình bản đồ bề mặt không hợp lệ.") from exc

    _check_json_tree(normalized)
    try:
        encoded = json.dumps(normalized, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise MaterialDocumentError("Dữ liệu vật liệu không thể chuyển thành JSON hợp lệ.") from exc
    if len(encoded.encode("utf-8")) > MAX_DOCUMENT_BYTES:
        raise MaterialDocumentError("Dữ liệu vật liệu vượt quá giới hạn 2 MiB.")
    return normalized


def _rewrite_portable_paths(document: Dict[str, Any], base_dir: Path, store: bool) -> Dict[str, Any]:
    result = copy.deepcopy(document)
    root = base_dir.resolve()
    for slot in MAP_SLOTS:
        map_data = result.get(slot)
        if not isinstance(map_data, dict):
            continue
        raw_path = map_data.get("path")
        if not raw_path:
            continue
        if store and raw_path.startswith(PORTABLE_PATH_PREFIX):
            relative = raw_path[len(PORTABLE_PATH_PREFIX):].replace("\\", "/")
            pure = PurePosixPath(relative)
            if pure.is_absolute() or ".." in pure.parts:
                raise MaterialDocumentError(f"Đường dẫn map {slot} thoát khỏi thư mục ứng dụng.")
            continue
        if not store and raw_path.startswith(PORTABLE_PATH_PREFIX):
            relative = raw_path[len(PORTABLE_PATH_PREFIX):].replace("\\", "/")
            pure = PurePosixPath(relative)
            if pure.is_absolute() or ".." in pure.parts:
                raise MaterialDocumentError(f"Đường dẫn map {slot} thoát khỏi thư mục ứng dụng.")
            map_data["path"] = str((root.joinpath(*pure.parts)).resolve())
            continue

        candidate = Path(raw_path).expanduser()
        if not candidate.is_absolute():
            candidate = root / candidate
        resolved = candidate.resolve(strict=False)
        if store:
            try:
                relative = resolved.relative_to(root)
            except ValueError:
                map_data["path"] = str(resolved)
            else:
                map_data["path"] = PORTABLE_PATH_PREFIX + relative.as_posix()
        else:
            map_data["path"] = str(resolved)
    return result


class MaterialRepository:
    """SQLite repository with compare-and-swap revisions and portable app paths."""

    def __init__(self, database_path: Optional[Path] = None, base_dir: Path = BASE_DIR):
        self.base_dir = Path(base_dir).resolve()
        self.database_path = Path(database_path) if database_path else DATA_DIR / "material_studio.sqlite3"
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS material_documents (
                    id TEXT PRIMARY KEY,
                    revision INTEGER NOT NULL,
                    document_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
            """)
            connection.commit()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.database_path), timeout=10.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    def save(self, document: Dict[str, Any], expected_revision: int) -> Dict[str, Any]:
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int) or expected_revision < 0:
            raise MaterialDocumentError("Revision mong đợi không hợp lệ.")
        normalized = normalize_material_document(document, self.base_dir)
        storage_document = _rewrite_portable_paths(normalized, self.base_dir, store=True)
        material_id = storage_document["id"]
        now = datetime.now(timezone.utc).isoformat()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT revision FROM material_documents WHERE id = ?", (material_id,)
            ).fetchone()
            current_revision = int(row["revision"]) if row else 0
            if expected_revision != current_revision:
                connection.rollback()
                raise MaterialRevisionConflict(current_revision)
            new_revision = current_revision + 1
            storage_document["revision"] = new_revision
            encoded = json.dumps(storage_document, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            if row:
                connection.execute(
                    "UPDATE material_documents SET revision = ?, document_json = ?, updated_at = ? WHERE id = ?",
                    (new_revision, encoded, now, material_id),
                )
            else:
                connection.execute(
                    "INSERT INTO material_documents (id, revision, document_json, updated_at) VALUES (?, ?, ?, ?)",
                    (material_id, new_revision, encoded, now),
                )
            connection.commit()
        return self._public_document(storage_document)

    def get(self, material_id: str) -> Optional[Dict[str, Any]]:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT document_json FROM material_documents WHERE id = ?", (material_id,)
            ).fetchone()
        if row is None:
            return None
        return self._public_document(json.loads(row["document_json"]))

    def list_documents(self) -> List[Dict[str, Any]]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT document_json FROM material_documents ORDER BY updated_at DESC, id"
            ).fetchall()
        return [self._public_document(json.loads(row["document_json"])) for row in rows]

    def _public_document(self, storage_document: Dict[str, Any]) -> Dict[str, Any]:
        return _rewrite_portable_paths(storage_document, self.base_dir, store=False)
