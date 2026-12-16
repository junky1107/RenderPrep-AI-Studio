"""Local 3ds Max Batch + Corona rendering adapter for the material studio."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from app.config import BASE_DIR, OUTPUTS_DIR, TEMP_DIR
from app.material_exporter import _maxscript_literal
from app.material_output_paths import OutputPathError, plan_render_outputs
from app.material_renderer import _resolve_surface_map_uvs
from app.material_render_backend import probe_corona_runtime
from app.material_render_settings import RenderSettingsError, normalize_render_settings
from app.material_scene_spec import SceneSpecError, resolve_scene_spec, scene_spec_hash
from app.material_surface import MaterialSurfaceError, resolve_surface


RENDER_OUTPUT_DIR = OUTPUTS_DIR / "material_renders"
CORONA_JOB_DIR = TEMP_DIR / "corona_jobs"
CORONA_SCRIPT_TEMPLATE = BASE_DIR / "tools" / "host_validation" / "corona_render_job.ms"
MAX_RENDER_SECONDS = 2 * 60 * 60
MAX_MAP_BYTES = 2 * 1024 * 1024 * 1024
MAX_PIXEL_COUNT = 16_777_216
MAX_RENDER_EDGE = 4096
_NEUTRAL_LIGHT_LUMENS_PER_WATT = 175.0
_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp"}
_LICENSE_MARKERS = ("license checkout failed", "no license", "license not found", "licensing error", "unable to obtain license")
logger = logging.getLogger(__name__)


class CoronaBackendError(RuntimeError):
    def __init__(self, message: str, status_code: int = 500):
        super().__init__(message)
        self.status_code = status_code


class CoronaRenderCancelled(CoronaBackendError):
    def __init__(self, message: str = "Render Corona đã được hủy."):
        super().__init__(message, 409)


class CoronaRenderTimeout(CoronaBackendError):
    def __init__(self, message: str = "Render Corona vượt quá thời gian tối đa 2 giờ."):
        super().__init__(message, 504)


def _emit(progress_callback, stage: str, message: str, percent: int) -> None:
    if not progress_callback:
        return
    try:
        progress_callback({
            "stage": stage,
            "message": message,
            "progress": {"percent": max(0, min(100, int(percent)))},
        })
    except Exception:
        logger.warning("Corona render progress callback failed.", exc_info=True)


def _stop_process_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
        try:
            if not taskkill.is_file():
                raise OSError("Windows taskkill.exe is unavailable")
            subprocess.run(
                [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired):
            process.terminate()
    else:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _run_max_process(
    command: list[str],
    cwd: Path,
    timeout_seconds: int,
    cancel_event: threading.Event | None,
    progress_callback=None,
) -> tuple[int, str]:
    if cancel_event is not None and cancel_event.is_set():
        raise CoronaRenderCancelled()
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            cwd=str(cwd),
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0,
        )
    except OSError as exc:
        raise CoronaBackendError(f"Không khởi chạy được 3ds Max Batch: {exc}", 503) from exc

    lines: deque[str] = deque(maxlen=500)
    output_queue: queue.Queue[str | None] = queue.Queue()

    def collect_output() -> None:
        try:
            if process.stdout is not None:
                for line in process.stdout:
                    output_queue.put(line)
        finally:
            if process.stdout is not None:
                process.stdout.close()
            output_queue.put(None)

    reader = threading.Thread(target=collect_output, name="CoronaBatchOutputReader", daemon=True)
    reader.start()
    _emit(progress_callback, "rendering", "3ds Max Batch đang dựng scene Corona.", 5)
    started = time.monotonic()
    reached_eof = False
    last_progress = 5
    last_stage = "preparing"
    while True:
        if cancel_event is not None and cancel_event.is_set():
            _stop_process_tree(process)
            reader.join(timeout=1)
            raise CoronaRenderCancelled()
        if time.monotonic() - started > timeout_seconds:
            _stop_process_tree(process)
            reader.join(timeout=1)
            raise CoronaRenderTimeout()
        try:
            line = output_queue.get(timeout=0.1)
        except queue.Empty:
            line = ""
        if line is None:
            reached_eof = True
        elif line:
            lines.append(line)
            stage_match = re.search(r"\[AI4K_STAGE\]\s+([a-z_]+)(?:\s+(\d+))?", line, re.IGNORECASE)
            if stage_match:
                last_stage = stage_match.group(1).lower()
                if stage_match.group(2):
                    last_progress = max(last_progress, min(90, int(stage_match.group(2))))
                _emit(progress_callback, last_stage, line.strip()[:300], last_progress)
            elif "license" in line.lower() or "licensing" in line.lower():
                logger.warning("Corona license output: %s", line.strip()[:400])
        if process.poll() is not None and reached_eof:
            break
    reader.join(timeout=1)
    return int(process.returncode or 0), "".join(lines)


def _maxscript_value(value: Any) -> str:
    """Serialize a narrow JSON-compatible value set into safe MAXScript literals."""
    if value is None:
        return "undefined"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CoronaBackendError("Job Corona chứa số không hữu hạn.", 422)
        return format(value, ".10g")
    if isinstance(value, str):
        return f'"{_maxscript_literal(value)}"'
    if isinstance(value, (list, tuple)):
        return "#(" + ", ".join(_maxscript_value(item) for item in value) + ")"
    raise CoronaBackendError("Job Corona chứa kiểu dữ liệu không hỗ trợ.", 422)


def _app_to_max_point(point: Any, label: str) -> list[float]:
    if not isinstance(point, (list, tuple)) or len(point) != 3:
        raise CoronaBackendError(f"{label} không hợp lệ.", 422)
    try:
        x, y, z = (float(component) for component in point)
    except (TypeError, ValueError, OverflowError) as exc:
        raise CoronaBackendError(f"{label} không hợp lệ.", 422) from exc
    if not all(math.isfinite(component) and abs(component) <= 100_000 for component in (x, y, z)):
        raise CoronaBackendError(f"{label} vượt miền tọa độ hỗ trợ.", 422)
    # Material Studio uses Y-up vectors. 3ds Max uses Z-up.
    return [x, -z, y]


def _camera_from_snapshot(snapshot: dict, scene_spec: dict, aspect: float) -> tuple[list[float], list[float], float]:
    """Convert the app's vertical FOV to classic 3ds Max's horizontal FOV."""
    raw = snapshot.get("camera_state")
    if raw is None or scene_spec.get("camera", {}).get("locked") is True:
        camera = scene_spec["camera"]
        vertical_fov = float(camera["fov"])
        horizontal_fov = math.degrees(2.0 * math.atan(math.tan(math.radians(vertical_fov) / 2.0) * aspect))
        return (
            _app_to_max_point(camera["position"], "camera position"),
            _app_to_max_point(camera["target"], "camera target"),
            horizontal_fov,
        )
    try:
        position = [float(value) for value in raw["position"]]
        quaternion = [float(value) for value in raw["quaternion"]]
        fov = float(raw["fov"])
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise CoronaBackendError("Camera snapshot không hợp lệ.", 422) from exc
    if len(position) != 3 or len(quaternion) != 4 or not all(math.isfinite(value) for value in (*position, *quaternion, fov)):
        raise CoronaBackendError("Camera snapshot không hợp lệ.", 422)
    if not 10.0 <= fov <= 100.0 or sum(value * value for value in quaternion) < 1e-12:
        raise CoronaBackendError("Camera snapshot nằm ngoài miền hỗ trợ.", 422)
    qx, qy, qz, qw = quaternion
    length = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    qx, qy, qz, qw = (value / length for value in quaternion)
    forward = [
        -2.0 * (qx * qz + qy * qw),
        -2.0 * (qy * qz - qx * qw),
        -1.0 + 2.0 * (qx * qx + qy * qy),
    ]
    target = [position[index] + forward[index] for index in range(3)]
    horizontal_fov = math.degrees(2.0 * math.atan(math.tan(math.radians(fov) / 2.0) * aspect))
    return _app_to_max_point(position, "camera position"), _app_to_max_point(target, "camera target"), horizontal_fov


def _image_asset_path(asset: Any, role: str) -> Path:
    raw = asset.get("path") if isinstance(asset, dict) else None
    if not isinstance(raw, str) or not raw.strip():
        raise CoronaBackendError(f"Map {role} đang bật nhưng thiếu đường dẫn file.", 422)
    try:
        path = Path(raw).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise CoronaBackendError(f"Không tìm thấy map {role}.", 422) from exc
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise CoronaBackendError(f"Không đọc được map {role}.", 422) from exc
    if not path.is_file() or path.suffix.lower() not in _IMAGE_EXTENSIONS:
        raise CoronaBackendError(f"Map {role} phải là một file ảnh được hỗ trợ.", 422)
    if size <= 0 or size > MAX_MAP_BYTES:
        raise CoronaBackendError(f"Map {role} phải nhỏ hơn 2 GB và không được rỗng.", 413)
    return path


def _map_specs(surface: dict, uv_groups: dict, job_root: Path) -> dict[str, list[dict[str, Any]]]:
    copied: dict[str, str] = {}
    for role, setting in surface["maps"].items():
        if setting.get("requested_enabled") and not setting.get("available"):
            raise CoronaBackendError(f"Map {role} đang bật nhưng không có trong máy.", 422)
        if not setting.get("enabled"):
            continue
        source = _image_asset_path(setting.get("asset"), role)
        target_dir = job_root / "textures"
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{role}{source.suffix.lower()}"
        try:
            shutil.copy2(source, target)
        except OSError as exc:
            raise CoronaBackendError(f"Không thể chép map {role} vào workspace render.", 500) from exc
        try:
            with Image.open(target) as image:
                image.verify()
        except Exception as exc:
            raise CoronaBackendError(
                f"Map {role} không phải ảnh mà ứng dụng có thể xác minh ({source.suffix}).", 422
            ) from exc
        copied[role] = str(target.resolve())

    result: dict[str, list[dict[str, Any]]] = {}
    for geometry in ("material", "room_floor", "room_wall"):
        maps = []
        for role, setting in surface["maps"].items():
            if not setting.get("enabled"):
                continue
            uv = uv_groups[geometry][role]
            maps.append({
                "role": role,
                "path": copied[role],
                "color_space": setting["color_space"],
                "normal_convention": setting.get("normal_convention") or "unknown",
                "map_kind": str((setting.get("asset") or {}).get("map_kind") or "scalar").lower(),
                **uv,
            })
        result[geometry] = maps
    return result


def _material_parameters(material: dict, surface: dict) -> list[Any]:
    params = material.get("params") if isinstance(material.get("params"), dict) else {}

    def bounded(key: str, default: float, minimum: float, maximum: float) -> float:
        try:
            value = float(params.get(key, default))
        except (TypeError, ValueError, OverflowError):
            value = default
        if not math.isfinite(value):
            value = default
        return max(minimum, min(maximum, value))

    noise_target = str(params.get("noise_target") or "refraction")
    if noise_target not in {"refraction", "roughness", "ior", "displacement", "opacity", "none"}:
        raise CoronaBackendError("Noise target của vật liệu không được hỗ trợ bởi Corona.", 422)

    def strict_bool(key: str, default: bool = False) -> bool:
        value = params.get(key, default)
        if not isinstance(value, bool):
            raise CoronaBackendError(f"{key} của vật liệu phải là true hoặc false.", 422)
        return value

    return [
        bounded("level", 1.0, 0.0, 1.0),
        bounded("roughness", 0.3, 0.0, 1.0),
        bounded("bump", 0.35, 0.0, 1.0),
        bounded("ior", 1.52, 1.0, 3.0),
        float(surface["normal_strength"]),
        float(surface["height_amount"]),
        float(surface["height_distance_mm"]),
        str(surface["mode"]),
        bounded("refract_amount", 0.0, 0.0, 1.0),
        bounded("opacity", 1.0, 0.0, 1.0),
        bounded("metalness", 0.0, 0.0, 1.0),
        bounded("anisotropy", 0.0, 0.0, 1.0),
        bounded("aniso_rot", 0.0, 0.0, 360.0),
        bounded("translucency", 0.0, 0.0, 1.0),
        bounded("clearcoat", 0.0, 0.0, 1.0),
        bounded("clearcoat_rough", 0.2, 0.0, 1.0),
        bounded("clearcoat_ior", 1.52, 1.0, 3.0),
        strict_bool("caustics"),
        bounded("dispersion", 40.0, 10.0, 100.0),
        strict_bool("thin_shell"),
        noise_target,
    ]


def _maxscript_job_expression(
    material: dict,
    surface: dict,
    scene: dict,
    geometry_maps: dict[str, list[dict[str, Any]]],
    camera_position: list[float],
    camera_target: list[float],
    camera_fov: float,
    width: int,
    height: int,
    samples: int,
    denoise: bool,
    output_path: Path,
    reference_scene_id: str,
) -> str:
    room = scene["room"]
    sphere = scene["sphere"]
    lights = scene["lights"]
    app_sphere = sphere["position"]
    mapped_sphere = _app_to_max_point(app_sphere, "sphere position")
    light_specs = []
    for role in ("key", "fill", "rim"):
        position = lights.get(f"{role}_position")
        target = lights.get(f"{role}_target")
        power = float(lights.get(f"{role}_power", 0.0))
        if position is None or target is None or power <= 0.0:
            continue
        color = lights.get(f"{role}_color", [1.0, 1.0, 1.0])
        # The source light preset stores radiometric watts (Cycles); a native
        # 3ds Max photometric area light stores luminous flux in lumens. This is
        # an explicit neutral-white approximation and remains a calibration item.
        light_specs.append([
            role,
            _app_to_max_point(position, f"{role} light position"),
            _app_to_max_point(target, f"{role} light target"),
            power * _NEUTRAL_LIGHT_LUMENS_PER_WATT,
            float(lights.get(f"{role}_size", 2.5)),
            [float(value) for value in color],
        ])

    geometry_payload = []
    for role in ("material", "room_floor", "room_wall"):
        role_maps = []
        for item in geometry_maps[role]:
            role_maps.append([
                item["role"], item["path"], item["color_space"], item["normal_convention"],
                float(item["repeat_u"]), float(item["repeat_v"]), float(item["rotation_degrees"]),
                float(item["crop_center_u"]), float(item["crop_center_v"]),
                float(item["crop_size_u"]), float(item["crop_size_v"]), int(item["uv_channel"]), item["map_kind"],
            ])
        geometry_payload.append(role_maps)

    payload = [
        str(material.get("custom_name") or material.get("name") or material.get("id") or "Material")[:120],
        str(material.get("id") or "material")[:128],
        width, height, samples, bool(denoise), str(output_path.resolve()), reference_scene_id,
        camera_position, camera_target, float(camera_fov),
        mapped_sphere, float(sphere["radius"]),
        float(room["floor_y"]), float(room["floor_size"]),
        float(room["wall_z"]), float(room["wall_width"]), float(room["wall_height"]), float(room["wall_center_y"]),
        float(room.get("baseboard_width", 0.0)), float(room.get("baseboard_height", 0.0)),
        float(room.get("baseboard_depth", 0.06)), float(room.get("baseboard_z", room["wall_z"])),
        [float(value) * float(lights.get("world_strength", 0.0)) for value in lights["world_color"]],
        light_specs,
        _material_parameters(material, surface),
        geometry_payload,
    ]
    if len(payload) != 27:
        raise CoronaBackendError("Dữ liệu scene Corona không hợp lệ.", 500)
    return "AI4KRenderJob " + " ".join(_maxscript_value(value) for value in payload)


def _render_manifest(
    material: dict,
    surface: dict,
    scene: dict,
    geometry_maps: dict[str, list[dict[str, Any]]],
    width: int,
    height: int,
    samples: int,
    denoise: bool,
    max_version: str | None,
) -> dict[str, Any]:
    map_records = {}
    material_maps = {item["role"]: item for item in geometry_maps.get("material", [])}
    for role, map_spec in material_maps.items():
        # Hash the copied bitmap actually passed to Max, not its source path: the
        # user could replace the source file while a long render is running.
        path = Path(map_spec["path"]).resolve(strict=True)
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        try:
            with Image.open(path) as image:
                dimensions = [image.width, image.height]
        except Exception as exc:
            raise CoronaBackendError(f"Không đọc được map {role} sau render để ghi provenance.", 500) from exc
        map_records[role] = {
            "sha256": digest.hexdigest(),
            "size": dimensions,
            "color_space": map_spec["color_space"],
            "normal_convention": map_spec.get("normal_convention"),
            "map_kind": map_spec.get("map_kind", "scalar"),
            "uv_by_geometry": {
                geometry: {
                    "repeat_u": item["repeat_u"],
                    "repeat_v": item["repeat_v"],
                    "rotation_degrees": item["rotation_degrees"],
                    "crop_center_u": item["crop_center_u"],
                    "crop_center_v": item["crop_center_v"],
                    "crop_size_u": item["crop_size_u"],
                    "crop_size_v": item["crop_size_v"],
                    "uv_channel": item["uv_channel"],
                }
                for geometry, items in geometry_maps.items()
                for item in items
                if item["role"] == role
            },
        }
    record = {
        "schema_version": 1,
        "engine": "corona_max",
        "worker": {"max_version": max_version or "unknown", "corona_version": "unknown"},
        "reference_scene_id": "studio-generated-v1",
        "scene_preset": scene["preset_id"],
        "scene_hash": scene_spec_hash(scene),
        "tone_mapping": {"enabled": False, "verified_in_host": True},
        "scene_transfer": {
            "light_source_units": "Cycles radiometric watts",
            "light_target_units": "3ds Max photometric lumens",
            "neutral_white_lumens_per_watt": _NEUTRAL_LIGHT_LUMENS_PER_WATT,
            "status": "approximate; calibrate against the direct Corona reference scene",
        },
        "material": {
            "id": str(material.get("id") or "")[:128],
            "name": str(material.get("custom_name") or material.get("name") or "Material")[:120],
            "mode": surface["mode"],
            "params": _material_parameters(material, surface),
            "maps": map_records,
        },
        "quality": {"width": width, "height": height, "pass_limit": samples, "denoise": denoise},
        "host_log_summary": "3ds Max Batch completed and the output was validated.",
        "parity_status": "not_verified",
    }
    canonical = json.dumps(record, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    record["snapshot_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return record


def _checked_directory(path: Path, root: Path) -> Path:
    if root.exists() and root.is_symlink():
        raise CoronaBackendError("Thư mục job Corona không được là symlink.", 500)
    root = root.resolve()
    path.mkdir(parents=True, exist_ok=True)
    resolved = path.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise CoronaBackendError("Workspace Corona vượt khỏi thư mục tạm của ứng dụng.", 500) from exc
    return resolved


def render_corona(
    snapshot: dict,
    progress_callback: Callable[[dict], None] | None = None,
    cancel_event: threading.Event | None = None,
    *,
    process_runner: Callable[..., tuple[int, str]] | None = None,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Render one frozen scene snapshot using local 3ds Max Batch + Corona."""
    if cancel_event is None:
        cancel_event = threading.Event()
    if cancel_event.is_set():
        raise CoronaRenderCancelled("Render Corona đã bị hủy trước khi chạy.")
    if not isinstance(snapshot, dict) or snapshot.get("engine", "corona_max") != "corona_max":
        raise CoronaBackendError("SceneSnapshot không chọn engine Corona.", 422)
    runtime = probe_corona_runtime()
    if not runtime.get("available"):
        raise CoronaBackendError(str(runtime.get("reason") or "Corona/3ds Max chưa sẵn sàng."), 503)
    executable = Path(runtime["executable"]).resolve(strict=True)

    material = snapshot.get("material")
    if not isinstance(material, dict):
        raise CoronaBackendError("SceneSnapshot thiếu dữ liệu vật liệu.", 400)
    material_params = material.get("params") if isinstance(material.get("params"), dict) else {}
    corona_model = str(material_params.get("corona_model") or "physical").lower()
    if corona_model not in {"physical", "legacy"}:
        raise CoronaBackendError("Loại material Corona không hợp lệ.", 422)
    if corona_model == "legacy":
        raise CoronaBackendError(
            "Render Corona native hiện chỉ hỗ trợ Corona Physical Material; vật liệu Legacy cần được chuyển đổi rõ ràng trước khi render.",
            422,
        )
    reference_scene_id = str(snapshot.get("reference_scene_id") or "studio-generated-v1")
    if reference_scene_id != "studio-generated-v1":
        raise CoronaBackendError("Scene Corona được yêu cầu chưa được đăng ký trên máy này.", 422)
    scene_preset = str(snapshot.get("scene_preset") or "wood_product_v1")
    preview_model = str(snapshot.get("preview_model") or "sphere")
    if preview_model != "sphere":
        raise CoronaBackendError("Corona hiện chỉ hỗ trợ preview vật liệu dạng cầu.", 422)
    def positive_integer(key: str, default: int) -> int:
        value = snapshot.get(key, default)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(float(value))
            or not float(value).is_integer()
        ):
            raise CoronaBackendError(f"{key} của render Corona phải là số nguyên.", 422)
        return int(value)

    width = positive_integer("width", 2048)
    height = positive_integer("height", 2048)
    samples = positive_integer("samples", 256)
    if not (256 <= width <= MAX_RENDER_EDGE and 256 <= height <= MAX_RENDER_EDGE):
        raise CoronaBackendError("Chiều rộng và chiều cao Corona phải nằm trong khoảng 256–4096 px.", 422)
    if width * height > MAX_PIXEL_COUNT:
        raise CoronaBackendError("Kích thước render Corona vượt giới hạn 16.7 triệu pixel.", 413)
    if not 1 <= samples <= 2048:
        raise CoronaBackendError("Pass limit Corona phải nằm trong khoảng 1–2048.", 422)
    denoise = snapshot.get("denoise", True)
    if not isinstance(denoise, bool):
        raise CoronaBackendError("Denoise Corona phải là true hoặc false.", 422)
    camera_state = snapshot.get("camera_state")
    camera_override = {"camera": camera_state} if camera_state is not None else None
    render_settings = snapshot.get("render_settings")
    try:
        scene = resolve_scene_spec(
            scene_preset,
            aspect=width / height,
            overrides=camera_override,
            render_settings=render_settings,
        )
        surface = resolve_surface(material)
    except (SceneSpecError, RenderSettingsError, MaterialSurfaceError) as exc:
        raise CoronaBackendError(str(exc), 422) from exc

    try:
        uv_groups = _resolve_surface_map_uvs(surface, scene)
        camera_position, camera_target, camera_fov = _camera_from_snapshot(snapshot, scene, width / height)
        if output_path is None:
            output_plan = plan_render_outputs([material], RENDER_OUTPUT_DIR)[0]
            output_path = Path(output_plan["resolved_path"])
        else:
            output_path = Path(output_path).expanduser().resolve()
            try:
                output_path.relative_to(RENDER_OUTPUT_DIR.resolve())
            except ValueError as exc:
                raise CoronaBackendError("Đường dẫn ảnh Corona nằm ngoài thư mục render.", 422) from exc
            if output_path.suffix.lower() != ".png":
                raise CoronaBackendError("Ảnh render Corona hiện chỉ hỗ trợ PNG.", 422)
    except (SceneSpecError, MaterialSurfaceError, OutputPathError) as exc:
        raise CoronaBackendError(str(exc), 422) from exc

    job_root = None
    temp_output = None
    publication_temp = None
    metadata_temp = None
    published_output = False
    published_metadata = False
    try:
        CORONA_JOB_DIR.mkdir(parents=True, exist_ok=True)
        job_root = _checked_directory(CORONA_JOB_DIR / uuid.uuid4().hex, CORONA_JOB_DIR)
        output_path = Path(output_path).resolve()
        try:
            output_path.relative_to(RENDER_OUTPUT_DIR.resolve())
        except ValueError as exc:
            raise CoronaBackendError("Đường dẫn ảnh Corona nằm ngoài thư mục render.", 500) from exc
        if output_path.exists():
            raise CoronaBackendError("Đường dẫn ảnh render đã tồn tại; tạo job mới để tránh ghi đè.", 409)

        geometry_maps = _map_specs(surface, uv_groups, job_root)
        expression = _maxscript_job_expression(
            material, surface, scene, geometry_maps,
            camera_position, camera_target, camera_fov, width, height, samples, denoise,
            job_root / "render.png", reference_scene_id,
        )
        try:
            template = CORONA_SCRIPT_TEMPLATE.read_text(encoding="utf-8")
        except OSError as exc:
            raise CoronaBackendError("Thiếu MAXScript worker Corona trong gói ứng dụng.", 500) from exc
        marker = "__AI4K_JOB_CONFIG__"
        if template.count(marker) != 1:
            raise CoronaBackendError("MAXScript worker Corona có template không hợp lệ.", 500)
        job_script = job_root / "job.ms"
        job_script.write_text(template.replace(marker, expression), encoding="utf-8-sig", newline="\r\n")
        command = [str(executable), str(job_script.resolve())]
        runner = process_runner or _run_max_process
        _emit(progress_callback, "preparing", "Đang kiểm tra map và dựng scene 3ds Max.", 2)
        expected_output = job_root / "render.png"
        if expected_output.exists():
            raise CoronaBackendError("Workspace Corona chứa sẵn ảnh output trước khi render.", 500)
        try:
            return_code, log_text = runner(
                command,
                job_root,
                MAX_RENDER_SECONDS,
                cancel_event,
                progress_callback,
            )
        except (CoronaRenderCancelled, CoronaRenderTimeout):
            raise
        except CoronaBackendError:
            raise
        except Exception as exc:
            raise CoronaBackendError(f"Tiến trình 3ds Max Batch gặp lỗi: {exc}", 500) from exc

        lower_log = log_text.lower()
        if any(marker in lower_log for marker in _LICENSE_MARKERS):
            raise CoronaBackendError("Corona không render được vì không lấy được license. Kiểm tra trạng thái đăng nhập/license Chaos.", 503)
        if return_code != 0:
            detail = log_text[-1800:].strip() or f"3ds Max Batch thoát với mã {return_code}."
            detail = detail.replace(str(job_root), "<job>").replace(str(BASE_DIR), "<app>")
            raise CoronaBackendError(f"Render Corona thất bại: {detail}", 500)
        if "[AI4K_RENDER_COMPLETE]" not in log_text:
            raise CoronaBackendError("3ds Max Batch thoát nhưng không xác nhận hoàn tất render Corona.", 500)
        if "[AI4K_TONE_MAPPING] disabled" not in log_text:
            raise CoronaBackendError("3ds Max Batch không xác nhận đã tắt toàn bộ tone mapping Corona.", 500)
        if cancel_event.is_set():
            raise CoronaRenderCancelled()

        temp_output = job_root / "render.png"
        if not temp_output.is_file():
            raise CoronaBackendError("Corona không tạo ảnh output mới cho job này.", 500)
        try:
            with Image.open(temp_output) as image:
                image.verify()
            with Image.open(temp_output) as image:
                if image.format != "PNG" or image.size != (width, height):
                    raise CoronaBackendError("Ảnh Corona không phải PNG hoặc không đúng kích thước yêu cầu.", 500)
        except CoronaBackendError:
            raise
        except Exception as exc:
            raise CoronaBackendError("Ảnh output Corona không mở được hoặc bị lỗi.", 500) from exc

        output_path.parent.mkdir(parents=True, exist_ok=True)
        metadata_path = output_path.with_suffix(".json")
        if metadata_path.exists():
            raise CoronaBackendError("Metadata render đã tồn tại; job này không ghi đè lên dữ liệu cũ.", 409)
        publication_temp = output_path.with_name(f".{output_path.stem}.{uuid.uuid4().hex}.tmp.png")
        shutil.copy2(temp_output, publication_temp)
        if output_path.exists():
            publication_temp.unlink(missing_ok=True)
            publication_temp = None
            raise CoronaBackendError("Ảnh đích đã được tạo bởi một job khác; ảnh này không ghi đè lên nó.", 409)
        metadata = _render_manifest(
            material, surface, scene, geometry_maps, width, height, samples, denoise,
            runtime.get("max_version"),
        )
        metadata_temp = metadata_path.with_name(f".{metadata_path.stem}.{uuid.uuid4().hex}.tmp")
        metadata_temp.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        os.link(publication_temp, output_path)
        publication_temp.unlink()
        publication_temp = None
        published_output = True
        os.link(metadata_temp, metadata_path)
        metadata_temp.unlink()
        metadata_temp = None
        published_metadata = True

        relative = output_path.relative_to(RENDER_OUTPUT_DIR.resolve()).as_posix()
        _emit(progress_callback, "finalizing", "Đang xác nhận ảnh và ghi metadata render.", 98)
        return {
            "success": True,
            "engine": "corona_max",
            "engine_label": "Corona Renderer • 3ds Max Batch",
            "engine_version": runtime.get("corona_version") or "unknown",
            "max_version": runtime.get("max_version") or "unknown",
            "parity_status": "not_verified",
            "image_path": str(output_path),
            "image_url": f"/files/outputs/material_renders/{relative}",
            "metadata_path": str(metadata_path),
            "width": width,
            "height": height,
            "samples": samples,
            "tone_mapping": "disabled",
            "warnings": [
                f"Cường độ đèn preset được ánh xạ xấp xỉ {int(_NEUTRAL_LIGHT_LUMENS_PER_WATT)} lm/W; cần hiệu chuẩn với scene Corona tham chiếu.",
            ],
        }
    except CoronaBackendError:
        raise
    except OSError as exc:
        raise CoronaBackendError(f"Lỗi file khi hoàn tất job Corona: {exc}", 500) from exc
    finally:
        if publication_temp:
            publication_temp.unlink(missing_ok=True)
        if metadata_temp:
            metadata_temp.unlink(missing_ok=True)
        if published_output and not published_metadata:
            output_path.unlink(missing_ok=True)
        if temp_output and temp_output.is_file():
            temp_output.unlink(missing_ok=True)
        if job_root and job_root.exists() and not job_root.is_symlink():
            try:
                job_root.relative_to(CORONA_JOB_DIR.resolve())
            except ValueError:
                logger.error("Refusing to clean Corona job directory outside its root: %s", job_root)
            else:
                shutil.rmtree(job_root, ignore_errors=True)


def render_corona_batch(
    snapshot: dict,
    progress_callback: Callable[[dict], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Render a batch serially through Corona and retain completed outputs on cancel."""
    materials = snapshot.get("materials") if isinstance(snapshot, dict) else None
    if not isinstance(materials, list) or not materials:
        raise CoronaBackendError("SceneSnapshot thiếu danh sách vật liệu Corona.", 422)
    if len(materials) > 100:
        raise CoronaBackendError("Một lượt render Corona hỗ trợ tối đa 100 vật liệu.", 422)
    try:
        output_plans = plan_render_outputs(materials, RENDER_OUTPUT_DIR)
    except OutputPathError as exc:
        raise CoronaBackendError(str(exc), 422) from exc

    results: list[dict[str, Any]] = []
    total = len(materials)
    for index, (material, output_plan) in enumerate(zip(materials, output_plans), start=1):
        if cancel_event is not None and cancel_event.is_set():
            raise CoronaRenderCancelled(f"Đã hủy batch Corona sau {len(results)}/{total} vật liệu.")
        material_id = str(material.get("id") or f"material-{index}")[:128]
        display_name = str(material.get("custom_name") or material.get("name") or material_id)[:120]
        item = {
            "id": material_id,
            "name": display_name,
            "status": "rendering",
            "message": "Đang chuẩn bị scene Corona.",
            "output_folder": Path(output_plan["relative_path"]).parent.as_posix(),
        }
        completed = sum(result["status"] == "completed" for result in results)
        failed = len(results) - completed
        _emit(progress_callback, "preparing", f"Đang chuẩn bị {index}/{total}: {display_name}", round((index - 1) * 100 / total))
        try:
            child = dict(snapshot)
            child["kind"] = "final"
            child["material"] = material
            rendered = render_corona(child, None, cancel_event, output_path=Path(output_plan["resolved_path"]))
            item.update({
                "status": "completed",
                "message": "Render Corona hoàn tất.",
                "image_url": rendered["image_url"],
                "engine": rendered["engine"],
            })
        except CoronaRenderCancelled:
            raise
        except CoronaBackendError as exc:
            item.update({"status": "failed", "message": str(exc)[:500]})
        results.append(item)
        completed = sum(result["status"] == "completed" for result in results)
        failed = len(results) - completed
        _emit(progress_callback, "rendering", f"Corona: {completed}/{total} hoàn tất, {failed} lỗi.", round(len(results) * 100 / total))

    output_root = Path(RENDER_OUTPUT_DIR).resolve()
    try:
        relative_output_dir = Path(output_plans[0]["resolved_path"]).resolve().parent.relative_to(output_root).as_posix()
    except ValueError:
        relative_output_dir = ""
    completed_count = sum(item["status"] == "completed" for item in results)
    failed_count = len(results) - completed_count
    return {
        "success": completed_count > 0,
        "engine": "corona_max",
        "engine_label": "Corona Renderer • 3ds Max Batch",
        "parity_status": "not_verified",
        "items": results,
        "completed_count": completed_count,
        "failed_count": failed_count,
        "total_count": total,
        "output_dir_relative": relative_output_dir,
        "width": snapshot.get("width"),
        "height": snapshot.get("height"),
        "samples": snapshot.get("samples"),
    }
