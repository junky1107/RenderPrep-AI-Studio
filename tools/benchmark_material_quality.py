"""Repeatable Cycles quality benchmark using synthetic, non-user material maps."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sys
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageStat


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import material_renderer
from app.material_scene_spec import resolve_scene_spec, scene_spec_hash


FIXTURE_PATH = PROJECT_ROOT / "tests" / "fixtures" / "material_quality" / "cases.json"
PROFILES = {
    "baseline": {"width": 1280, "height": 720, "samples": 128, "noise_threshold": 0.01},
    "candidate": {"width": 1920, "height": 1080, "samples": 256, "noise_threshold": 0.005},
    "reference": {"width": 1920, "height": 1080, "samples": 1024, "noise_threshold": 0.0025},
}
MAP_SIZE = 512


def load_cases(path: Path = FIXTURE_PATH) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = data.get("cases")
    if data.get("schema_version") != 1 or not isinstance(cases, list) or len(cases) != 6:
        raise ValueError("Benchmark fixture must contain exactly six material cases.")
    return cases


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _make_base_map(path: Path, dark: bool) -> None:
    image = Image.new("RGB", (MAP_SIZE, MAP_SIZE))
    pixels = image.load()
    base = (70, 38, 22) if dark else (184, 135, 88)
    amplitude = (26, 17, 12) if dark else (38, 27, 17)
    for y in range(MAP_SIZE):
        for x in range(MAP_SIZE):
            grain = math.sin(y * 0.16 + math.sin(x * 0.026) * 2.4) * 0.62
            fine = math.sin(y * 0.79 + x * 0.011) * 0.13
            knot = math.exp(-(((x - 355) / 42) ** 2 + ((y - 196) / 24) ** 2))
            factor = max(0.38, min(1.42, 1.0 + grain * 0.24 + fine - knot * 0.28))
            pixels[x, y] = tuple(max(0, min(255, round((channel + amplitude[index] * grain) * factor)))
                                 for index, channel in enumerate(base))
    image.save(path, format="PNG", optimize=False)


def _make_height_map(path: Path) -> None:
    image = Image.new("L", (MAP_SIZE, MAP_SIZE))
    pixels = image.load()
    for y in range(MAP_SIZE):
        for x in range(MAP_SIZE):
            fiber = math.sin(y * 0.21 + math.sin(x * 0.018) * 2.0)
            pore = math.sin(x * 0.43 + y * 0.31) * 0.12
            pixels[x, y] = max(0, min(255, round(128 + 82 * fiber + 20 * pore)))
    image.save(path, format="PNG", optimize=False)


def _make_normal_map(height_path: Path, path: Path) -> None:
    height = Image.open(height_path).convert("L")
    source = height.load()
    normal = Image.new("RGB", height.size)
    pixels = normal.load()
    width, height_px = height.size
    for y in range(height_px):
        y0, y1 = max(0, y - 1), min(height_px - 1, y + 1)
        for x in range(width):
            x0, x1 = max(0, x - 1), min(width - 1, x + 1)
            dx = (source[x1, y] - source[x0, y]) / 255.0 * 1.4
            dy = (source[x, y1] - source[x, y0]) / 255.0 * 1.4
            nx, ny, nz = -dx, -dy, 1.0
            length = math.sqrt(nx * nx + ny * ny + nz * nz)
            pixels[x, y] = tuple(round((component / length * 0.5 + 0.5) * 255) for component in (nx, ny, nz))
    normal.save(path, format="PNG", optimize=False)
    height.close()


def _make_noise_map(path: Path) -> None:
    randomizer = random.Random(21386)
    image = Image.new("L", (MAP_SIZE, MAP_SIZE))
    noise = [randomizer.randrange(0, 256) for _ in range(MAP_SIZE * MAP_SIZE)]
    image.putdata(noise)
    image = image.filter(ImageFilter.GaussianBlur(radius=2.0))
    image.save(path, format="PNG", optimize=False)


def generate_maps(asset_dir: Path) -> dict[str, Path]:
    asset_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "wood_light": asset_dir / "fixture_wood_light_basecolor.png",
        "wood_dark": asset_dir / "fixture_wood_dark_basecolor.png",
        "height": asset_dir / "fixture_height_bump.png",
        "normal": asset_dir / "fixture_tangent_normal.png",
        "noise": asset_dir / "fixture_noise.png",
    }
    if not paths["wood_light"].is_file():
        _make_base_map(paths["wood_light"], dark=False)
    if not paths["wood_dark"].is_file():
        _make_base_map(paths["wood_dark"], dark=True)
    if not paths["height"].is_file():
        _make_height_map(paths["height"])
    if not paths["normal"].is_file():
        _make_normal_map(paths["height"], paths["normal"])
    if not paths["noise"].is_file():
        _make_noise_map(paths["noise"])
    return paths


def expand_cases(cases: list[dict[str, Any]], maps: dict[str, Path]) -> list[dict[str, Any]]:
    expanded: list[dict[str, Any]] = []
    for case in cases:
        targets = case.get("noise_targets") or [case.get("noise_target", "none")]
        for target in targets:
            identifier = case["id"] if len(targets) == 1 else f"{case['id']}_{target}"
            map_bindings = {"base_color": case["base_color"]}
            if case.get("bump_map"):
                map_bindings["bump"] = case["bump_map"]
            if case.get("normal_map"):
                map_bindings["normal"] = case["normal_map"]
            if case.get("noise_map"):
                map_bindings["noise"] = case["noise_map"]
            material = {
                "id": identifier,
                "custom_name": identifier,
                "params": {
                    "corona_model": "physical",
                    "level": 1.0,
                    "roughness": float(case["roughness"]),
                    "bump": float(case["bump"]),
                    "ior": 1.52,
                    "metalness": 0.0,
                    "texture_scale": float(case["texture_scale"]),
                    "noise_target": target,
                    "refract_amount": 0.35 if target == "refraction" else 0.0,
                },
                "base_color": {}, "bump": {}, "normal": {}, "noise": {},
            }
            for slot, map_key in map_bindings.items():
                map_path = maps[map_key]
                material[slot] = {
                    "name": map_path.name,
                    "path": str(map_path.resolve()),
                    "map_kind": "height" if slot == "bump" else "normal" if slot == "normal" else "scalar" if slot == "noise" else "color",
                }
            expanded.append({"id": identifier, "source_case_id": case["id"], "noise_target": target,
                             "material": material, "map_keys": list(map_bindings.values())})
    return expanded


def image_metrics(path: Path) -> dict[str, Any]:
    with Image.open(path) as image:
        rgb = image.convert("RGB")
        gray = rgb.convert("L")
        edge = gray.filter(ImageFilter.FIND_EDGES)
        return {
            "width": image.width,
            "height": image.height,
            "mode": image.mode,
            "format": image.format,
            "mean_luminance": round(ImageStat.Stat(gray).mean[0] / 255.0, 6),
            "luminance_stddev": round(ImageStat.Stat(gray).stddev[0] / 255.0, 6),
            "edge_mean": round(ImageStat.Stat(edge).mean[0] / 255.0, 6),
            "sha256": _hash(path),
        }


def run_benchmark(args: argparse.Namespace) -> dict[str, Any]:
    output_dir = Path(args.output).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    profile = PROFILES[args.profile].copy()
    for key in ("width", "height", "samples"):
        override = getattr(args, key)
        if override is not None:
            profile[key] = int(override)
    if profile["width"] < 256 or profile["height"] < 256 or profile["samples"] < 16:
        raise ValueError("Benchmark dimensions must be at least 256 px and 16 samples.")

    scene = resolve_scene_spec("wood_corner", aspect=profile["width"] / profile["height"])
    maps = generate_maps(output_dir / "assets")
    cases = expand_cases(load_cases(), maps)
    started = time.perf_counter()
    results = []
    blender = material_renderer.find_blender_executable()
    render_root = output_dir / "renders"
    material_renderer.RENDER_OUTPUT_DIR = render_root
    for case in cases:
        image_path = render_root / f"{case['id']}.png"
        image_path.parent.mkdir(parents=True, exist_ok=True)
        case_started = time.perf_counter()
        rendered = material_renderer.render_material_cycles(
            case["material"],
            width=profile["width"],
            height=profile["height"],
            samples=profile["samples"],
            denoise=True,
            scene_preset="wood_corner",
            environment_preset="window_sun",
            timeout_seconds=args.timeout,
            output_path=image_path,
            quality_profile="final",
            output_depth=8,
            noise_threshold=profile["noise_threshold"],
        )
        elapsed = time.perf_counter() - case_started
        metrics = image_metrics(image_path)
        results.append({
            "case_id": case["id"],
            "source_case_id": case["source_case_id"],
            "noise_target": case["noise_target"],
            "scene_hash": rendered.get("scene_hash") or scene_spec_hash(scene),
            "elapsed_seconds": round(elapsed, 3),
            "device": rendered.get("device_name") or rendered.get("device") or "not reported",
            "peak_vram_mb": rendered.get("peak_vram_mb"),
            "maps": {key: {"name": maps[key].name, "sha256": _hash(maps[key])} for key in case["map_keys"]},
            "image": {"path": image_path.relative_to(output_dir).as_posix(), **metrics},
        })

    manifest = {
        "schema_version": 1,
        "profile": args.profile,
        "settings": profile,
        "renderer": "Blender Cycles portable",
        "blender_executable": str(blender) if blender else None,
        "scene_preset": "wood_corner",
        "scene_hash": scene_spec_hash(scene),
        "input_fixture": FIXTURE_PATH.relative_to(PROJECT_ROOT).as_posix(),
        "synthetic_maps_only": True,
        "case_count": len(results),
        "total_elapsed_seconds": round(time.perf_counter() - started, 3),
        "results": results,
        "metric_note": "Luminance and edge energy are comparison signals only; they are not a perceptual quality percentage.",
    }
    manifest_path = output_dir / "benchmark_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    return manifest


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=sorted(PROFILES), default="candidate")
    parser.add_argument("--output", default="temp/material_quality_benchmark")
    parser.add_argument("--width", type=int)
    parser.add_argument("--height", type=int)
    parser.add_argument("--samples", type=int)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--dry-run", action="store_true", help="Validate fixture/profile and print planned case IDs without rendering.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.dry_run:
        cases = load_cases()
        settings = PROFILES[args.profile].copy()
        for key in ("width", "height", "samples"):
            value = getattr(args, key)
            if value is not None:
                settings[key] = int(value)
        expanded_count = len(cases) + max(0, len(cases[-1].get("noise_targets", [])) - 1)
        print(json.dumps({"profile": args.profile, "settings": settings, "source_cases": len(cases), "renders": expanded_count,
                          "case_ids": [case["id"] for case in cases]}, ensure_ascii=False, indent=2))
        return 0
    manifest = run_benchmark(args)
    print(f"Benchmark complete: {manifest['case_count']} renders, {manifest['total_elapsed_seconds']} s; {Path(args.output).resolve() / 'benchmark_manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
