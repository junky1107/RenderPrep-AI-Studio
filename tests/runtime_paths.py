"""Choose source or portable runtime consistently for isolated test processes."""

import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RUNTIME_ROOT = PROJECT_ROOT / "Upgrade4K_Portable"


def get_runtime_root() -> Path:
    configured = os.environ.get("UPGRADE4K_TEST_ROOT")
    root = Path(configured).expanduser().resolve() if configured else DEFAULT_RUNTIME_ROOT.resolve()
    if not (root / "app").is_dir():
        raise RuntimeError(f"Material Studio test runtime does not exist: {root}")
    return root
