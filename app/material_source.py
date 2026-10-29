"""Stable, portable provenance identifiers for scanned material libraries."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Dict

from app.config import BASE_DIR


_SAFE_COMPONENT = re.compile(r"[^\w.-]+", re.UNICODE)


def _normalized_root_identity(root: Path, application_root: Path) -> str:
    resolved_root = root.expanduser().resolve()
    resolved_application_root = application_root.resolve()
    try:
        relative = resolved_root.relative_to(resolved_application_root)
    except ValueError:
        return "external:" + str(resolved_root).casefold()
    return "portable:" + relative.as_posix().casefold()


def make_source_info(
    scan_root: Path,
    material_dir: Path,
    display_code: str,
    *,
    application_root: Path = BASE_DIR,
    origin_status: str = "known",
) -> Dict[str, Any]:
    """Return source-relative metadata and an internal ID without serializing a drive path."""
    root = Path(scan_root).expanduser().resolve()
    directory = Path(material_dir).expanduser().resolve()
    try:
        relative_dir = directory.relative_to(root).as_posix() or "."
    except ValueError as exc:
        raise ValueError("Thư mục vật liệu phải nằm bên trong thư mục nguồn đã quét.") from exc

    root_identity = _normalized_root_identity(root, application_root)
    relative_identity = relative_dir.casefold()
    code = str(display_code or "Material").strip() or "Material"
    collection_id = hashlib.sha256(root_identity.encode("utf-8")).hexdigest()[:16]
    material_identity = "\0".join((root_identity, relative_identity, code.casefold()))
    digest = hashlib.sha256(material_identity.encode("utf-8")).hexdigest()[:16]
    safe_code = _SAFE_COMPONENT.sub("_", code).strip("._-")[:80] or "Material"

    return {
        "version": 1,
        "collection_id": collection_id,
        "material_key": f"{safe_code}--{digest}",
        "root_name": root.name or "MaterialLibrary",
        "relative_dir": relative_dir,
        "display_code": code[:120],
        "origin_status": origin_status if origin_status in {"known", "unknown"} else "unknown",
    }
