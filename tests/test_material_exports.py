import json
import asyncio
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageFile


from runtime_paths import get_runtime_root

PORTABLE_ROOT = get_runtime_root()
if str(PORTABLE_ROOT) not in sys.path:
    sys.path.insert(0, str(PORTABLE_ROOT))

from app.material_exporter import (  # noqa: E402
    build_master_batch_package_on_disk,
    generate_d5_material_manifest,
    generate_sketchup_ruby_script,
    generate_vray_master_maxscript,
)
from app import main as main_module  # noqa: E402


class MaterialExportTests(unittest.TestCase):
    def test_import_keeps_pillow_image_safety_limits_enabled(self):
        self.assertIsNotNone(Image.MAX_IMAGE_PIXELS)
        self.assertFalse(ImageFile.LOAD_TRUNCATED_IMAGES)

    def test_sketchup_export_quotes_untrusted_material_and_map_names(self):
        material = {
            "id": "id'; system('calc') #",
            "custom_name": 'Wood "); system("calc"); #',
            "params": {"texture_scale": 2.0},
            "base_color": {"name": 'gỗ-wood"); system("calc"); #.jpg'},
        }

        ruby_script = generate_sketchup_ruby_script([material])
        self.assertNotIn('"); system("', ruby_script)
        self.assertIn("# Material 1: Wood_____system__calc", ruby_script)

    def test_sketchup_package_does_not_emit_unverified_vrmat_xml(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            base = root / "wood.jpg"
            Image.new("RGB", (2, 2), (120, 80, 40)).save(base)
            package = build_master_batch_package_on_disk(
                [{"id": "wood", "custom_name": "Wood", "params": {},
                  "base_color": {"path": str(base), "name": base.name},
                  "bump": {}, "normal": {}, "noise": {}}],
                {"corona": False, "vray_3dsmax": False, "sketchup": True, "d5": False},
                root / "out",
            )
            package_dir = Path(package["package_dir"])
            self.assertTrue((package_dir / "KEO_VAO_SKETCHUP.rb").is_file())
            self.assertFalse((package_dir / "vrmat_sketchup").exists())
            report = json.loads((package_dir / "conversion_reports" / "conversion_report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["reports"][0]["target"], "sketchup_vray")
            self.assertEqual(report["reports"][0]["parameter_results"]["ior"]["method"], "unsupported")

    def test_vray_noise_map_follows_selected_target_and_warns_for_unsupported_targets(self):
        material = {
            "id": "wood-1",
            "custom_name": "Wood",
            "params": {"noise_target": "refraction", "texture_scale": 2.0},
            "base_color": {}, "bump": {}, "normal": {},
            "noise": {"name": "wood_noise.png", "path": "C:/textures/wood_noise.png"},
        }

        refraction_script = generate_vray_master_maxscript([material])
        self.assertIn("#texmap_refract", refraction_script)
        self.assertNotIn("m_0.texmap_reflect_glossiness = bmapNoise_0", refraction_script)

        material["params"]["noise_target"] = "roughness"
        roughness_script = generate_vray_master_maxscript([material])
        self.assertIn("#texmap_reflect_glossiness", roughness_script)
        self.assertIn("bmapNoise_0.output.invert = true", roughness_script)

        material["params"]["noise_target"] = "displacement"
        displacement_script = generate_vray_master_maxscript([material])
        self.assertIn("Noise → displacement", displacement_script)
        self.assertNotIn("#texmap_reflect_glossiness", displacement_script)

        material["params"]["noise_target"] = "ior"
        ior_script = generate_vray_master_maxscript([material])
        self.assertIn("#texmap_fresnel_ior", ior_script)

    def test_d5_manifest_does_not_claim_native_format_or_misroute_noise(self):
        material = {
            "id": "wood-1",
            "custom_name": "Wood",
            "params": {
                "noise_target": "refraction",
                "texture_scale": 2.0,
                "roughness": 0.75,
                "ior": 1.52,
                "level": 0.9,
            },
            "base_color": {"name": "wood_basecolor.jpg"},
            "bump": {"name": "wood_bump.jpg", "map_kind": "height"},
            "normal": {"name": "wood_normal.png"},
            "noise": {"name": "wood_noise.jpg", "map_kind": "scalar"},
        }

        manifest = json.loads(generate_d5_material_manifest(material, "../textures"))

        self.assertEqual(manifest["format"], "Upgrade4K.PBRMaterialManifest")
        self.assertEqual(manifest["import"]["method"], "batch_import_pbr_textures")
        self.assertFalse(manifest["import"]["native_material_file"])
        self.assertEqual(manifest["maps"]["base_color"], "../textures/wood_basecolor.jpg")
        self.assertEqual(manifest["maps"]["normal"], "../textures/wood_normal.png")
        self.assertEqual(manifest["maps"]["bump"], "../textures/wood_bump.jpg")
        self.assertIsNone(manifest["maps"]["roughness"])
        self.assertEqual(manifest["maps"]["unmapped_noise"], "../textures/wood_noise.jpg")
        self.assertEqual(manifest["settings"]["texture_scale"], 2.0)
        self.assertEqual(manifest["settings"]["uv_stretch"], [0.5, 0.5])
        self.assertEqual(manifest["settings"]["ior"], 1.52)
        self.assertTrue(any("IOR" in warning for warning in manifest["warnings"]))

    def test_package_keeps_same_basename_textures_and_uses_d5_batch_suffixes(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source_a = root / "a"
            source_b = root / "b"
            source_a.mkdir()
            source_b.mkdir()
            image_a = source_a / "shared.jpg"
            image_b = source_b / "shared.jpg"
            Image.new("RGB", (8, 8), color=(160, 70, 30)).save(image_a)
            Image.new("RGB", (8, 8), color=(20, 80, 130)).save(image_b)
            materials = [
                {
                    "id": "21386",
                    "custom_name": "Warm Wood",
                    "params": {"noise_target": "roughness", "roughness": 0.65, "texture_scale": 1.5},
                    "base_color": {"name": "shared.jpg", "path": str(image_a)},
                    "bump": {}, "normal": {},
                    "noise": {"name": "shared.jpg", "path": str(image_a), "map_kind": "scalar"},
                },
                {
                    "id": "21387",
                    "custom_name": "Cool Wood",
                    "params": {"noise_target": "refraction", "roughness": 0.75, "texture_scale": 2.0},
                    "base_color": {"name": "shared.jpg", "path": str(image_b)},
                    "bump": {}, "normal": {},
                    "noise": {"name": "shared.jpg", "path": str(image_b), "map_kind": "scalar"},
                },
            ]

            package = build_master_batch_package_on_disk(
                materials,
                {"corona": False, "vray_3dsmax": False, "sketchup": False, "d5": True},
                root / "out",
            )

            package_dir = Path(package["package_dir"])
            texture_files = list((package_dir / "textures").glob("*_basecolor.jpg"))
            self.assertEqual(len(texture_files), 2)
            self.assertNotEqual(texture_files[0].name, texture_files[1].name)
            pixels = {}
            for texture_path in texture_files:
                with Image.open(texture_path) as image:
                    pixels[texture_path.name] = image.convert("RGB").getpixel((0, 0))
            colors = list(pixels.values())
            self.assertTrue(any(red > 140 and 40 < green < 100 and blue < 60 for red, green, blue in colors))
            self.assertTrue(any(red < 50 and 60 < green < 100 and blue > 110 for red, green, blue in colors))

            manifests = list((package_dir / "d5_render_materials").glob("*.material.json"))
            self.assertEqual(len(manifests), 2)
            self.assertEqual(list((package_dir / "d5_render_materials").glob("*.d5mat")), [])
            package_readme = (package_dir / "README_HUONG_DAN.txt").read_text(encoding="utf-8")
            self.assertIn("Batch Import PBR Textures", package_readme)
            self.assertIn("CoronaPhysicalMtl hoặc CoronaLegacyMtl", package_readme)
            self.assertIn("chưa được chạy", package_readme)
            self.assertIn("bản thử nghiệm", package_readme)
            self.assertIn("KHÔNG phải file vật liệu native .d5mat", package_readme)
            self.assertTrue(any(path.name.endswith("_roughness.jpg") for path in (package_dir / "textures").iterdir()))
            self.assertTrue(any(path.name.endswith("_noise.jpg") for path in (package_dir / "textures").iterdir()))
            conversion_report = json.loads((package_dir / "conversion_reports" / "conversion_report.json").read_text(encoding="utf-8"))
            self.assertEqual(len(conversion_report["reports"]), 2)
            self.assertIn("roughness", conversion_report["reports"][0]["parameter_results"])
            self.assertTrue((package_dir / "conversion_reports" / "conversion_report.txt").is_file())
            manifests = [json.loads(path.read_text(encoding="utf-8")) for path in (package_dir / "d5_render_materials").glob("*.material.json")]
            self.assertTrue(all(manifest["bake"]["source_maps_preserved"] for manifest in manifests))

    def test_export_download_token_serves_zip_from_custom_output_directory(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            custom_output = Path(temporary_directory) / "custom-export"
            custom_output.mkdir()
            package_dir = custom_output / "library"
            package_dir.mkdir()
            zip_path = custom_output / "library.zip"
            zip_path.write_bytes(b"PK test archive")
            package_info = {
                "success": True,
                "package_name": "library",
                "package_dir": str(package_dir),
                "zip_name": zip_path.name,
                "zip_path": str(zip_path),
                "scripts": [],
                "total_materials": 1,
            }

            with patch.object(main_module, "build_master_batch_package_on_disk", return_value=package_info):
                response = asyncio.run(main_module.api_material_export_master_batch({
                    "materials": [{"id": "wood-1"}],
                    "target_renderers": {"d5": True},
                    "custom_output_dir": str(custom_output),
                }))

            token = response["download_url"].rsplit("/", 1)[1]
            file_response = main_module.api_material_export_download(token)

            self.assertEqual(Path(file_response.path), zip_path.resolve())
            self.assertEqual(response["zip_url"], response["download_url"])

    def test_replacement_upload_is_bounded_and_accepts_valid_images(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            image_buffer = io.BytesIO()
            Image.new("RGB", (4, 4), color=(120, 80, 40)).save(image_buffer, format="PNG")
            image_bytes = image_buffer.getvalue()

            with patch.object(main_module, "BASE_DIR", root):
                uploaded = main_module.UploadFile(file=io.BytesIO(image_bytes), filename="wood.png")
                saved = asyncio.run(main_module.api_material_upload_replacement(uploaded))

            saved_path = Path(saved["path"])
            self.assertTrue(saved_path.is_file())
            self.assertEqual(saved_path.read_bytes(), image_bytes)
            self.assertEqual(saved["size_mb"], round(len(image_bytes) / (1024 * 1024), 2))

            with patch.object(main_module, "BASE_DIR", root), patch.object(
                main_module, "MAX_MATERIAL_MAP_UPLOAD_BYTES", 4, create=True
            ):
                oversized = main_module.UploadFile(file=io.BytesIO(b"12345"), filename="large.png")
                with self.assertRaises(main_module.HTTPException) as error:
                    asyncio.run(main_module.api_material_upload_replacement(oversized))

            self.assertEqual(error.exception.status_code, 413)
            remaining_files = list((root / "temp" / "material_replacements").iterdir())
            self.assertEqual(remaining_files, [saved_path])


if __name__ == "__main__":
    unittest.main()
