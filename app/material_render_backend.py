"""Runtime discovery and dispatch helpers for offline material renderers."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any

from app.config import BASE_DIR


_MAX_VERSION = re.compile(r"3ds\s*Max\s*(20\d{2})", re.IGNORECASE)


def find_3dsmaxbatch_executable() -> Path | None:
    """Find 3ds Max Batch without launching an untrusted or interactive shell."""
    override = os.environ.get("UPGRADE4K_3DSMAX_BATCH_PATH", "").strip().strip('"')
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_dir():
            candidate = candidate / "3dsmaxbatch.exe"
        if candidate.name.lower() != "3dsmaxbatch.exe":
            return None
        return candidate.resolve() if candidate.is_file() else None

    program_files = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
        Path(os.environ.get("ProgramW6432", r"C:\Program Files")),
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
    ]
    candidates: list[Path] = []
    for root in dict.fromkeys(program_files):
        candidates.extend(root.glob("Autodesk/3ds Max */3dsmaxbatch.exe"))
    located = shutil.which("3dsmaxbatch.exe") or shutil.which("3dsmaxbatch")
    if located:
        candidates.append(Path(located))
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate.resolve()
        except OSError:
            continue
    return None


def find_corona_plugin(max_batch: Path | None = None) -> Path | None:
    """Locate a Corona Max plugin in common install locations or an explicit override.

    Presence of the plugin is only a filesystem preflight. Corona licensing is
    checked by the actual batch render because licensing services can change.
    """
    override = os.environ.get("UPGRADE4K_CORONA_PLUGIN_PATH", "").strip().strip('"')
    roots: list[Path] = []
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file():
            return candidate.resolve()
        if candidate.is_dir():
            roots.append(candidate)

    if max_batch:
        max_root = max_batch.parent
        roots.extend((max_root / "plugins", max_root / "Plugins", max_root / "plug-ins"))
    program_files = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
        Path(os.environ.get("ProgramW6432", r"C:\Program Files")),
    ]
    roots.extend(root / "Chaos" / "Corona" for root in dict.fromkeys(program_files))
    roots.extend((BASE_DIR / "render_runtime" / "corona", BASE_DIR / "Upgrade4K_Portable" / "render_runtime" / "corona"))

    for root in dict.fromkeys(roots):
        try:
            if not root.is_dir():
                continue
            for pattern in (
                "CoronaRenderer.dlr", "CoronaRenderer.dll", "CoronaRenderer*.dlr",
                "Corona/CoronaRenderer.dlr", "CoronaRenderer/CoronaRenderer.dlr",
            ):
                matches = list(root.glob(pattern))
                for candidate in matches:
                    if candidate.is_file():
                        return candidate.resolve()
        except OSError:
            continue
    return None


def probe_corona_runtime() -> dict[str, Any]:
    """Report whether local 3ds Max Batch and a Corona plugin file are discoverable."""
    max_batch = find_3dsmaxbatch_executable()
    if max_batch is None:
        return {
            "engine": "corona_max",
            "available": False,
            "status": "missing_3dsmax",
            "reason": "Không tìm thấy 3dsmaxbatch.exe. Hãy cài 3ds Max hoặc đặt UPGRADE4K_3DSMAX_BATCH_PATH.",
            "max_version": None,
            "corona_version": None,
            "license": "not_checked",
        }

    match = _MAX_VERSION.search(str(max_batch.parent))
    max_version = match.group(1) if match else None
    plugin = find_corona_plugin(max_batch)
    if plugin is None:
        return {
            "engine": "corona_max",
            "available": False,
            "status": "missing_corona",
            "reason": "Đã thấy 3ds Max nhưng chưa tìm thấy plugin Corona trong các vị trí cài đặt phổ biến. Có thể đặt UPGRADE4K_CORONA_PLUGIN_PATH.",
            "executable": str(max_batch),
            "max_version": max_version,
            "corona_version": None,
            "license": "not_checked",
        }
    return {
        "engine": "corona_max",
        "available": True,
        "status": "ready_to_test",
        "reason": "Đã tìm thấy 3ds Max Batch và plugin Corona; license sẽ được xác nhận khi render.",
        "executable": str(max_batch),
        "plugin_path": str(plugin),
        "max_version": max_version,
        "corona_version": None,
        "license": "not_checked",
    }
