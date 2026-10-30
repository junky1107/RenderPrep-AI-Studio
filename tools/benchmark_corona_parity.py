"""Check whether two saved render manifests form a controlled comparison."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.material_reference import validate_comparison_pair  # noqa: E402


def _load_manifest(path: Path) -> dict:
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError(f"Manifest too large: {path.name}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Manifest must contain a JSON object: {path.name}")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Corona reference manifest JSON")
    parser.add_argument("candidate", type=Path, help="App render manifest JSON")
    args = parser.parse_args(argv)
    try:
        reasons = validate_comparison_pair(_load_manifest(args.reference), _load_manifest(args.candidate))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"Comparison unavailable: {exc}", file=sys.stderr)
        return 2
    if reasons:
        print("Comparison not eligible:")
        for reason in reasons:
            print(f"- {reason}")
        return 1
    print("Comparison eligible for final-image measurement. Review engine and display transforms from each manifest.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
