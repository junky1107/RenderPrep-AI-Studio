"""Render a repeatable 21006 material comparison without touching reference renders."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.material_renderer import MaterialRenderError, RENDER_OUTPUT_DIR, render_material_cycles
from app.material_render_settings import normalize_render_settings


FIXTURE = ROOT / "tests" / "fixtures" / "material_render" / "21006-reference.json"
DEFAULT_OUTPUT = RENDER_OUTPUT_DIR / "render_quality_checks" / "21006"
SCENARIOS = (
    ("01-legacy-baseline", "wood_corner", 0.8, False),
    ("02-product-lighting", "wood_product_v1", 0.8, False),
    ("03-product-lighting-bump", "wood_product_v1", 0.4, False),
    ("04-product-default", "wood_product_v1", 0.4, True),
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _load_fixture(path: Path, width: int, height: int, samples: int) -> dict:
    fixture = json.loads(path.read_text(encoding="utf-8"))
    if fixture.get("schema_version") != 1:
        raise ValueError("Unsupported comparison fixture version.")
    material = dict(fixture["material"])
    for key in ("base_color", "bump", "normal", "noise"):
        value = material.get(key)
        if not value:
            continue
        resolved = (ROOT / value).resolve(strict=True)
        if not resolved.is_file() or not resolved.is_relative_to(ROOT):
            raise ValueError(f"Fixture map is not a workspace file: {key}.")
        material[key] = {"path": str(resolved), "name": resolved.name, "map_kind": "height" if key == "bump" else "color"}
    return {
        "material": material,
        "camera_state": fixture.get("camera"),
        "width": width,
        "height": height,
        "samples": samples,
        "denoise": bool(fixture.get("denoise", True)),
        "output_depth": int(fixture.get("output_depth", 16)),
    }


def _image_metrics(path: Path) -> dict:
    with Image.open(path) as source:
        image = source.convert("RGB")
        width, height = image.size
        pixels = image.load()
        regions = {
            "sphere": {"kind": "circle", "center": (0.70, 0.56), "radius": 0.24},
            "wall": {"kind": "rect", "bounds": (0.02, 0.02, 0.98, 0.38)},
            "floor": {"kind": "rect", "bounds": (0.02, 0.76, 0.98, 0.98)},
        }
        result = {"size": [width, height], "mode": source.mode, "sha256": _sha256(path), "regions": {}}
        for name, region in regions.items():
            if region["kind"] == "circle":
                center_x, center_y = region["center"]
                radius = region["radius"]
                x0, y0, x1, y1 = center_x - radius, center_y - radius, center_x + radius, center_y + radius
            else:
                x0, y0, x1, y1 = region["bounds"]
            left, top = int(width * x0), int(height * y0)
            right, bottom = int(width * x1), int(height * y1)
            count = 0
            luminance = 0.0
            clipped = 0
            for y in range(top, bottom):
                for x in range(left, right):
                    if region["kind"] == "circle":
                        normalized_x = (x + 0.5) / width - center_x
                        normalized_y = (y + 0.5) / height - center_y
                        if normalized_x * normalized_x + normalized_y * normalized_y > radius * radius:
                            continue
                    channels = pixels[x, y]
                    linear = []
                    for channel in channels:
                        normalized = channel / 255.0
                        linear.append(normalized / 12.92 if normalized <= 0.04045 else ((normalized + 0.055) / 1.055) ** 2.4)
                    luminance += 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
                    clipped += int(max(channels) >= 254)
                    count += 1
            result["regions"][name] = {
                "mean_linear_luminance": round(luminance / max(1, count), 5),
                "clipped_pixel_percent": round(100 * clipped / max(1, count), 4),
            }
        return result


def _make_contact_sheet(outputs: list[dict], destination: Path) -> None:
    tile_width, tile_height = 480, 520
    sheet = Image.new("RGB", (tile_width * 2, tile_height * 2), (24, 29, 38))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("arial.ttf", 18)
    except OSError:
        font = ImageFont.load_default()
    for index, item in enumerate(outputs):
        with Image.open(destination.parent / item["image"]) as source:
            preview = source.convert("RGB")
            preview.thumbnail((tile_width - 24, tile_height - 56), Image.Resampling.LANCZOS)
            x = (index % 2) * tile_width + (tile_width - preview.width) // 2
            y = (index // 2) * tile_height + 38
            sheet.paste(preview, (x, y))
        draw.text(((index % 2) * tile_width + 12, (index // 2) * tile_height + 10), item["scenario"], fill=(245, 248, 255), font=font)
    sheet.save(destination, format="PNG", optimize=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--size", type=int, default=1024)
    parser.add_argument("--samples", type=int, default=64)
    parser.add_argument("--final", action="store_true", help="Render only the selected final scenario at 2048 square, 512 samples.")
    parser.add_argument("--resume", action="store_true", help="Reuse existing images only when their sidecar settings match this comparison.")
    args = parser.parse_args()
    if args.size < 256 or args.size > 4096 or args.samples < 16 or args.samples > 2048:
        parser.error("size must be 256–4096 and samples 16–2048")
    output_dir = args.output_dir.resolve()
    if not output_dir.is_relative_to(RENDER_OUTPUT_DIR.resolve()) or output_dir == RENDER_OUTPUT_DIR.resolve():
        parser.error("output-dir must be a dedicated subdirectory of outputs/material_renders")
    if output_dir.exists():
        existing = [path for path in output_dir.iterdir() if path.name != ".gitkeep"]
        if existing and not args.resume:
            parser.error(f"Refusing to overwrite existing comparison output: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)

    width = height = 2048 if args.final else args.size
    samples = 512 if args.final else args.samples
    fixture = _load_fixture(args.fixture.resolve(strict=True), width, height, samples)
    scenarios = SCENARIOS[-1:] if args.final else SCENARIOS
    results = []
    for scenario, preset_id, bump_distance_mm, explicit_full_default in scenarios:
        settings = normalize_render_settings(None, preset_id)
        material = json.loads(json.dumps(fixture["material"]))
        material["params"]["bump_distance_mm"] = bump_distance_mm
        destination = output_dir / f"{scenario}.png"
        sidecar_path = destination.with_suffix(".render.json")
        if destination.exists() or sidecar_path.exists():
            if not args.resume or not destination.is_file() or not sidecar_path.is_file():
                raise ValueError(f"Incomplete existing comparison output needs manual inspection: {scenario}")
            provenance = json.loads(sidecar_path.read_text(encoding="utf-8"))
            if (
                provenance.get("scene_preset") != preset_id
                or provenance.get("scene", {}).get("render_settings") != settings
                or provenance.get("material", {}).get("params", {}).get("bump_distance_mm") != bump_distance_mm
                or provenance.get("quality", {}).get("width") != width
                or provenance.get("quality", {}).get("height") != height
                or provenance.get("quality", {}).get("samples") != samples
            ):
                raise ValueError(f"Existing image settings do not match comparison scenario: {scenario}")
            rendered = {
                "width": width, "height": height, "samples": samples,
                "output_depth": provenance.get("quality", {}).get("output_depth"),
                "device": provenance.get("worker", {}).get("device"),
                "device_name": provenance.get("worker", {}).get("device_name"),
                "scene_hash": provenance.get("scene_hash"),
            }
        else:
            rendered = render_material_cycles(
                material=material,
                width=width,
                height=height,
                samples=samples,
                denoise=fixture["denoise"],
                camera_state=fixture["camera_state"],
                scene_preset=preset_id,
                render_settings=settings,
                output_depth=fixture["output_depth"],
                output_path=destination,
            )
            if not rendered.get("success") or not destination.is_file():
                raise MaterialRenderError(f"Scenario did not produce an image: {scenario}")
        results.append({
            "scenario": scenario,
            "scene_preset": preset_id,
            "render_settings": settings,
            "material_bump_distance_mm": bump_distance_mm,
            "full_default_snapshot": explicit_full_default,
            "image": destination.name,
            "sidecar": destination.with_suffix(".render.json").name,
            "render": {key: rendered.get(key) for key in ("width", "height", "samples", "output_depth", "device", "device_name", "scene_hash")},
            "metrics": _image_metrics(destination),
        })
    if not args.final:
        _make_contact_sheet(results, output_dir / "contact-sheet.png")
    manifest = {
        "schema_version": 1,
        "fixture": str(args.fixture.resolve().relative_to(ROOT)),
        "inputs": {
            key: {
                "relative_path": Path(value["path"]).relative_to(ROOT).as_posix(),
                "sha256": _sha256(Path(value["path"])),
            }
            for key, value in fixture["material"].items() if key in {"base_color", "bump"} and value
        },
        "quality": {"width": width, "height": height, "samples": samples, "denoise": fixture["denoise"], "output_depth": fixture["output_depth"]},
        "results": results,
    }
    manifest_path = output_dir / "comparison.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"manifest": str(manifest_path), "scenarios": [{"scenario": item["scenario"], "image": item["image"], "mean_sphere_luminance": item["metrics"]["regions"]["sphere"]["mean_linear_luminance"], "clipped_sphere_percent": item["metrics"]["regions"]["sphere"]["clipped_pixel_percent"]} for item in results]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
