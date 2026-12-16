"""Validated scene presets shared by the browser and Cycles render paths."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from app.config import BASE_DIR
from app.material_render_settings import RenderSettingsError, normalize_render_settings


SCENE_PRESETS_PATH = BASE_DIR / "app" / "static" / "studio" / "scene-presets.json"
_MANIFEST: dict[str, Any] | None = None


class SceneSpecError(ValueError):
    """Raised when a scene preset or override is invalid."""


def _manifest() -> dict[str, Any]:
    global _MANIFEST
    if _MANIFEST is None:
        try:
            loaded = json.loads(SCENE_PRESETS_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SceneSpecError("Không đọc được danh sách cảnh render.") from exc
        if loaded.get("schema_version") != 1 or not isinstance(loaded.get("presets"), dict):
            raise SceneSpecError("Phiên bản cấu hình cảnh render không được hỗ trợ.")
        _MANIFEST = loaded
    return _MANIFEST


def available_scene_presets() -> dict[str, str]:
    """Return allowed preset IDs and their display labels."""
    return {key: value["label"] for key, value in _manifest()["presets"].items()}


def _expand_preset(presets: dict[str, Any], preset_id: str) -> dict[str, Any]:
    source = presets.get(preset_id)
    if source is None:
        raise SceneSpecError("Cảnh render không hợp lệ.")
    parent_id = source.get("extends") if isinstance(source, dict) else None
    if not parent_id:
        return source
    parent = _expand_preset(presets, parent_id)
    result = json.loads(json.dumps(parent))
    for key, value in source.items():
        if key == "extends":
            continue
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key].update(value)
        else:
            result[key] = value
    return result


def _frame_camera(camera: dict[str, Any], sphere: dict[str, Any], aspect: float) -> dict[str, Any]:
    """Translate a preset camera so its focus object remains in frame at this aspect."""
    framing = camera.get("aspect_fit")
    if not isinstance(framing, dict):
        return camera

    position = [float(value) for value in camera["position"]]
    target = [float(value) for value in camera["target"]]
    if framing.get("focus") == "sphere":
        focus = [float(value) for value in sphere["position"]]
        radius = float(sphere["radius"])
    elif framing.get("focus") == "model":
        focus = [float(value) for value in framing["position"]]
        radius = float(framing["radius"])
    else:
        return camera
    direction = [b - a for a, b in zip(position, target)]

    def dot(left: list[float], right: list[float]) -> float:
        return sum(a * b for a, b in zip(left, right))

    def normalize(vector: list[float]) -> list[float]:
        length = math.sqrt(dot(vector, vector))
        if length <= 1e-9:
            raise SceneSpecError("Hướng camera trong preset không hợp lệ.")
        return [component / length for component in vector]

    def cross(left: list[float], right: list[float]) -> list[float]:
        return [
            left[1] * right[2] - left[2] * right[1],
            left[2] * right[0] - left[0] * right[2],
            left[0] * right[1] - left[1] * right[0],
        ]

    forward = normalize(direction)
    right = normalize(cross(forward, [0.0, 1.0, 0.0]))
    up = normalize(cross(right, forward))
    to_focus = [focus[index] - position[index] for index in range(3)]
    depth = dot(to_focus, forward)
    if not math.isfinite(radius) or radius <= 0.0 or depth <= radius:
        raise SceneSpecError("Đối tượng cần căn khung không hợp lệ.")

    fov = max(10.0, min(100.0, float(camera.get("fov", 32.0))))
    tan_vertical = math.tan(math.radians(fov) / 2.0)
    tan_horizontal = tan_vertical * aspect
    margin = max(0.0, min(0.25, float(framing.get("margin", 0.08))))
    screen_position = framing.get("screen_position", (0.0, 0.0))
    if not isinstance(screen_position, (list, tuple)) or len(screen_position) != 2:
        raise SceneSpecError("Vị trí đối tượng trong preset không hợp lệ.")
    desired_x, desired_y = (float(value) for value in screen_position)
    if not all(math.isfinite(value) for value in (desired_x, desired_y, margin)):
        raise SceneSpecError("Cấu hình căn khung chứa số không hợp lệ.")

    tangent_radius = radius / math.sqrt(depth * depth - radius * radius)
    radius_x = tangent_radius / tan_horizontal
    radius_y = tangent_radius / tan_vertical
    max_center_x = max(0.0, 1.0 - margin - radius_x)
    max_center_y = max(0.0, 1.0 - margin - radius_y)
    screen_x = max(-max_center_x, min(max_center_x, desired_x))
    screen_y = max(-max_center_y, min(max_center_y, desired_y))

    available_x = max(1e-6, 1.0 - margin - abs(screen_x))
    available_y = max(1e-6, 1.0 - margin - abs(screen_y))
    required_depth_x = math.sqrt(radius * radius + (radius / (tan_horizontal * available_x)) ** 2)
    required_depth_y = math.sqrt(radius * radius + (radius / (tan_vertical * available_y)) ** 2)
    fitted_depth = max(depth, required_depth_x, required_depth_y)

    framed_target = [
        focus[index]
        - right[index] * (screen_x * fitted_depth * tan_horizontal)
        - up[index] * (screen_y * fitted_depth * tan_vertical)
        for index in range(3)
    ]
    framed_position = [framed_target[index] - forward[index] * fitted_depth for index in range(3)]
    return {**camera, "position": framed_position, "target": framed_target, "fov": fov}


def resolve_scene_spec(
    preset_id: str | None,
    aspect: float = 1.0,
    overrides: dict[str, Any] | None = None,
    render_settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve a whitelisted preset with a checked output aspect and camera override."""
    manifest = _manifest()
    selected = str(preset_id or manifest["default_preset"])
    source = _expand_preset(manifest["presets"], selected)
    try:
        aspect_value = float(aspect)
    except (TypeError, ValueError, OverflowError) as exc:
        raise SceneSpecError("Tỉ lệ ảnh không hợp lệ.") from exc
    if not math.isfinite(aspect_value) or not 0.25 <= aspect_value <= 4.0:
        raise SceneSpecError("Tỉ lệ ảnh phải nằm trong khoảng 0.25–4.0.")

    result = json.loads(json.dumps(source))
    result["preset_id"] = selected
    result["aspect"] = aspect_value
    camera_locked = result.get("camera", {}).get("locked") is True
    if overrides:
        if set(overrides) - {"camera"}:
            raise SceneSpecError("Chỉ cho phép ghi đè camera trong scene snapshot.")
        camera = overrides.get("camera")
        if camera is not None and not camera_locked:
            if not isinstance(camera, dict):
                raise SceneSpecError("Camera snapshot không hợp lệ.")
            position = camera.get("position")
            quaternion = camera.get("quaternion")
            if not isinstance(position, (list, tuple)) or len(position) != 3:
                raise SceneSpecError("Vị trí camera không hợp lệ.")
            if not isinstance(quaternion, (list, tuple)) or len(quaternion) != 4:
                raise SceneSpecError("Hướng camera không hợp lệ.")
            numbers = [*position, *quaternion, camera.get("fov", result["camera"]["fov"])]
            try:
                normalized = [float(value) for value in numbers]
            except (TypeError, ValueError, OverflowError) as exc:
                raise SceneSpecError("Camera snapshot chứa thông số không hợp lệ.") from exc
            if not all(math.isfinite(value) for value in normalized):
                raise SceneSpecError("Camera snapshot phải chứa số hữu hạn.")
            if not 10.0 <= normalized[-1] <= 100.0:
                raise SceneSpecError("Góc nhìn camera nằm ngoài miền hỗ trợ.")
            result["camera"] = {
                "position": normalized[:3],
                "target": result["camera"]["target"],
                "quaternion": normalized[3:7],
                "fov": normalized[7],
            }
    if not overrides or camera_locked:
        result["camera"] = _frame_camera(result["camera"], result["sphere"], aspect_value)
    try:
        normalized = normalize_render_settings(render_settings, selected)
    except RenderSettingsError as exc:
        raise SceneSpecError(str(exc)) from exc
    result["render_settings"] = normalized
    lights = result.setdefault("lights", {})
    for key in (
        "key_power", "key_size", "key_color", "fill_power", "fill_size", "fill_color",
        "rim_power", "rim_size", "rim_color", "world_color", "world_strength",
    ):
        lights[key] = normalized["lighting"][key]
    result.setdefault("room", {}).update({
        "room_repeat_u": normalized["room_uv"]["repeat_u"],
        "room_repeat_v": normalized["room_uv"]["repeat_v"],
    })
    result["color_management"] = normalized["color_management"]
    return result


def scene_spec_hash(spec: dict[str, Any]) -> str:
    canonical = json.dumps(spec, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
