"""Resolve safe, human-readable render paths from source-folder provenance."""

from __future__ import annotations

import re
import threading
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List


class OutputPathError(ValueError):
    """A material batch cannot be mapped safely to distinct output files."""


_INVALID_COMPONENT = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?$", re.IGNORECASE)
_RESERVATION_LOCK = threading.Lock()


def _safe_component(value: Any, fallback: str, max_length: int = 100) -> str:
    text = _INVALID_COMPONENT.sub("_", str(value or "")).strip(" .")
    if not text or text in {".", ".."}:
        text = fallback
    if _WINDOWS_RESERVED.fullmatch(text):
        text = f"_{text}"
    return text[:max_length].rstrip(" .") or fallback


def _material_relative_parts(material: Dict[str, Any]) -> tuple[str, ...]:
    source = material.get("source") if isinstance(material.get("source"), dict) else {}
    status = source.get("origin_status")
    if status != "known":
        unknown_name = _safe_component(material.get("id"), "Material")
        return ("Chua_xac_dinh_nguon", unknown_name)

    root_name = _safe_component(source.get("root_name"), "Thu_vien")
    relative_dir = source.get("relative_dir")
    if not isinstance(relative_dir, str) or "\\" in relative_dir:
        raise OutputPathError("Đường dẫn nguồn của vật liệu không hợp lệ.")
    relative = PurePosixPath(relative_dir)
    if relative.is_absolute() or ".." in relative.parts:
        raise OutputPathError("Thư mục nguồn phải nằm bên trong thư viện đã quét.")
    child_parts = tuple(_safe_component(part, "Material") for part in relative.parts if part not in {"", "."})
    return (root_name, *child_parts)


def plan_render_outputs(
    materials: List[Dict[str, Any]],
    output_root: Path,
    existing_policy: str = "keep",
) -> List[Dict[str, Any]]:
    """Plan one collision-free output tree for a frozen render request.

    Existing files trigger an incremented ``Lan_NNN`` run folder. Duplicate
    filenames inside the same source directory are rejected before rendering.
    """
    if existing_policy != "keep":
        raise OutputPathError("Chỉ hỗ trợ giữ nguyên ảnh render đã có.")
    if not isinstance(materials, list) or not materials:
        raise OutputPathError("Cần ít nhất một vật liệu để tạo đường dẫn ảnh.")

    root = Path(output_root).expanduser().resolve()
    planned = []
    seen = set()
    for index, material in enumerate(materials, start=1):
        if not isinstance(material, dict):
            raise OutputPathError(f"Dữ liệu vật liệu thứ {index} không hợp lệ.")
        material_id = str(material.get("id") or f"material-{index}")[:128]
        output_name = _safe_component(
            material.get("custom_name") or material.get("name") or material_id,
            f"Material_{index:03d}",
        ) + ".png"
        relative = PurePosixPath(*_material_relative_parts(material), output_name)
        path_key = relative.as_posix().casefold()
        if path_key in seen:
            raise OutputPathError(
                f"Hai vật liệu cùng tạo tên ảnh '{output_name}' trong một thư mục nguồn. "
                "Hãy đặt tên vật liệu khác nhau trước khi render."
            )
        seen.add(path_key)
        planned.append((material_id, relative))

    with _RESERVATION_LOCK:
        run_directory = None
        def targets_for(prefix: str | None):
            return [root / prefix / relative if prefix else root / relative for _, relative in planned]

        candidates = targets_for(None)
        if any(path.exists() for path in candidates):
            run_number = 2
            while True:
                candidate_prefix = f"Lan_{run_number:03d}"
                candidate_targets = targets_for(candidate_prefix)
                if not any(path.exists() for path in candidate_targets):
                    run_directory = candidate_prefix
                    candidates = candidate_targets
                    break
                run_number += 1
                if run_number > 99999:
                    raise OutputPathError("Đã vượt số lượt render có thể tạo an toàn.")

        result = []
        for (material_id, relative), path in zip(planned, candidates):
            resolved = path.resolve()
            try:
                resolved.relative_to(root)
            except ValueError as exc:
                raise OutputPathError("Đường dẫn ảnh vượt ra ngoài thư mục render.") from exc
            final_relative = resolved.relative_to(root).as_posix()
            result.append({
                "material_id": material_id,
                "relative_path": final_relative,
                "resolved_path": str(resolved),
                "run_directory": run_directory,
            })
        return result
