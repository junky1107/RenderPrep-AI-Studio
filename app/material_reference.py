"""Build portable render provenance manifests and gate image comparisons."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError


SCHEMA_VERSION = 1
MAX_MAP_BYTES = 2 * 1024 * 1024 * 1024
REQUIRED_SCENE_FIELDS = (
    "geometry",
    "camera",
    "lights",
    "environment",
    "resolution",
    "crop",
    "color_management",
)


class ReferenceManifestError(ValueError):
    """Raised when a render snapshot cannot be recorded safely."""


def _json_value(value: Any, path: str = "$", depth: int = 0) -> Any:
    if depth > 32:
        raise ReferenceManifestError(f"Manifest data is too deeply nested at {path}.")
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ReferenceManifestError(f"Manifest contains a non-finite number at {path}.")
        return value
    if isinstance(value, Path):
        raise ReferenceManifestError(f"Filesystem paths must not be stored in manifests at {path}.")
    if isinstance(value, (list, tuple)):
        return [_json_value(item, f"{path}[{index}]", depth + 1) for index, item in enumerate(value)]
    if isinstance(value, dict):
        result = {}
        for key, child in value.items():
            if not isinstance(key, str) or len(key) > 256:
                raise ReferenceManifestError(f"Manifest field name is invalid at {path}.")
            result[key] = _json_value(child, f"{path}.{key}", depth + 1)
        return result
    raise ReferenceManifestError(f"Manifest contains a non-JSON value at {path}.")


def _canonical_hash(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _map_metadata(role: str, source: dict[str, Any]) -> dict[str, Any]:
    raw_path = source.get("path")
    if not isinstance(raw_path, (str, Path)) or not str(raw_path).strip():
        raise ReferenceManifestError(f"Map {role} has no readable file path.")
    path = Path(raw_path).expanduser()
    try:
        resolved = path.resolve(strict=True)
        size = resolved.stat().st_size
        if not resolved.is_file() or size <= 0 or size > MAX_MAP_BYTES:
            raise ReferenceManifestError(f"Map {role} is empty, too large, or is not a regular file.")
        digest = hashlib.sha256()
        with resolved.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        with Image.open(resolved) as image:
            dimensions = [int(image.width), int(image.height)]
            image_format = str(image.format or "unknown").lower()
    except FileNotFoundError as exc:
        raise ReferenceManifestError(f"Map {role} file is missing.") from exc
    except (OSError, UnidentifiedImageError) as exc:
        raise ReferenceManifestError(f"Map {role} cannot be read as an image.") from exc

    return {
        "name": str(source.get("name") or path.name)[:256],
        "sha256": digest.hexdigest(),
        "dimensions": dimensions,
        "format": image_format,
        "color_space": str(source.get("color_space") or "unspecified"),
        "enabled": bool(source.get("enabled", True)),
        "uv": _json_value(source.get("uv", {}), f"$.material.maps.{role}.uv"),
        "normal_convention": _json_value(source.get("normal_convention"), f"$.material.maps.{role}.normal_convention"),
    }


def build_reference_manifest(material: dict, scene: dict, engine: dict) -> dict:
    """Build a deterministic manifest without persisting machine-local paths."""
    if not isinstance(material, dict) or not isinstance(scene, dict) or not isinstance(engine, dict):
        raise ReferenceManifestError("Material, scene, and engine must be objects.")
    engine_name = engine.get("name")
    if not isinstance(engine_name, str) or not engine_name.strip() or len(engine_name) > 80:
        raise ReferenceManifestError("Engine name is required.")
    maps = material.get("maps", {})
    if not isinstance(maps, dict):
        raise ReferenceManifestError("Material maps must be an object keyed by map role.")

    normalized_maps = {}
    for role, source in sorted(maps.items()):
        if not isinstance(role, str) or not role or len(role) > 80 or not isinstance(source, dict):
            raise ReferenceManifestError("Material map entry is invalid.")
        normalized_maps[role] = _map_metadata(role, source)

    normalized_material = {
        "id": str(material.get("id") or "unknown")[:128],
        "surface_mode": str(material.get("surface_mode") or "legacy")[:32],
        "parameters": _json_value(material.get("parameters", {}), "$.material.parameters"),
        "maps": normalized_maps,
    }
    normalized_scene = _json_value(scene, "$.scene")
    normalized_engine = _json_value(engine, "$.engine")
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "material": normalized_material,
        "scene": normalized_scene,
        "engine": normalized_engine,
        "scene_hash": _canonical_hash(normalized_scene),
    }
    manifest["manifest_hash"] = _canonical_hash(manifest)
    return manifest


def verify_reference_manifest(manifest: dict) -> bool:
    """Check the content fingerprint before a saved manifest is reused."""
    if not isinstance(manifest, dict) or manifest.get("schema_version") != SCHEMA_VERSION:
        return False
    supplied_hash = manifest.get("manifest_hash")
    if not isinstance(supplied_hash, str) or len(supplied_hash) != 64:
        return False
    content = {key: value for key, value in manifest.items() if key != "manifest_hash"}
    return hmac.compare_digest(supplied_hash, _canonical_hash(content))


def validate_comparison_pair(reference: dict, candidate: dict) -> list[str]:
    """Return reasons a pair is not controlled enough for a parity comparison."""
    reasons: list[str] = []
    for label, manifest in (("reference", reference), ("candidate", candidate)):
        if not verify_reference_manifest(manifest):
            return [f"{label} manifest is missing or has an unsupported schema."]
        for section in ("material", "scene", "engine"):
            if not isinstance(manifest.get(section), dict):
                reasons.append(f"{label} manifest is missing {section} metadata.")
        if reasons:
            return reasons
        scene = manifest["scene"]
        for field in REQUIRED_SCENE_FIELDS:
            if scene.get(field) is None:
                reasons.append(f"{label} scene is missing {field} metadata.")

    left_material = reference["material"]
    right_material = candidate["material"]
    if left_material.get("surface_mode") != right_material.get("surface_mode"):
        reasons.append("Effective material map mode differs.")
    if left_material.get("parameters") != right_material.get("parameters"):
        reasons.append("Effective material parameters differ.")
    left_maps = left_material.get("maps", {})
    right_maps = right_material.get("maps", {})
    if set(left_maps) != set(right_maps):
        reasons.append("Material map roles differ or a map is missing.")
    else:
        for role in sorted(left_maps):
            parity_fields = (
                "sha256", "dimensions", "format", "color_space", "enabled", "uv", "normal_convention",
            )
            if any(left_maps[role].get(field) != right_maps[role].get(field) for field in parity_fields):
                reasons.append(f"Material map content or settings differ for {role}.")

    for field in REQUIRED_SCENE_FIELDS:
        if field == "color_management":
            # Record both pipelines, but compare their final images: the
            # display transform is one of the variables being calibrated.
            continue
        if reference["scene"].get(field) != candidate["scene"].get(field):
            reasons.append(f"Scene {field} differs.")
    return reasons
