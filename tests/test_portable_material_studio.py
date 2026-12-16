import asyncio
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image


from runtime_paths import get_runtime_root


PORTABLE_ROOT = get_runtime_root()
if str(PORTABLE_ROOT) not in sys.path:
    sys.path.insert(0, str(PORTABLE_ROOT))

try:
    import app.main as main_module
    from app.main import app
    from app.material_exporter import generate_corona_master_maxscript
    from app.material_renderer import WORKER_SCRIPT, find_blender_executable
    IMPORT_ERROR = None
except Exception as exc:  # Keep import failures as a clear test failure.
    main_module = None
    app = None
    generate_corona_master_maxscript = None
    WORKER_SCRIPT = None
    find_blender_executable = None
    IMPORT_ERROR = exc


class PortableMaterialStudioTests(unittest.TestCase):
    def require_imports(self):
        self.assertIsNone(IMPORT_ERROR, f"Portable app imports failed: {IMPORT_ERROR}")

    def test_portable_app_exposes_cycles_render_and_output_routes(self):
        self.require_imports()
        self.assertTrue(Path(main_module.__file__).resolve().is_relative_to(PORTABLE_ROOT))
        routes = {
            (route.path, method)
            for route in app.routes
            for method in getattr(route, "methods", set())
        }
        mounted_paths = {route.path for route in app.routes}
        self.assertIn(("/api/material/render-cycles", "POST"), routes)
        self.assertIn(("/api/material/render-jobs", "POST"), routes)
        self.assertIn(("/api/material/render-batches", "POST"), routes)
        self.assertIn(("/api/material/render-jobs/{job_id}", "GET"), routes)
        self.assertIn(("/api/material/render-jobs/{job_id}/cancel", "POST"), routes)
        self.assertIn(("/api/material/render-jobs/{job_id}/result", "GET"), routes)
        self.assertIn(("/api/material/documents", "GET"), routes)
        self.assertIn("/files/outputs/material_renders", mounted_paths)

    def test_portable_package_contains_preview_and_final_render_controls(self):
        self.require_imports()
        static_dir = PORTABLE_ROOT / "app" / "static"
        html = (static_dir / "index.html").read_text(encoding="utf-8")
        javascript = (static_dir / "app.js").read_text(encoding="utf-8")
        stylesheet = (static_dir / "style.css").read_text(encoding="utf-8")
        pathtracer_entry = (PORTABLE_ROOT / "tools" / "material_pathtracer_entry.js").read_text(encoding="utf-8")
        self.assertIn('id="selTextureScale"', html)
        self.assertIn('id="selCyclesResolution"', html)
        self.assertIn('onclick="openMaterialRenderSettings(\'single\')"', html)
        self.assertIn('id="vpRenderSettingsRow"', html)
        self.assertIn('id="selCyclesAspect"', html)
        self.assertIn('onclick="openMaterialRenderSettings(\'batch\')"', html)
        self.assertIn('id="btnCancelMaterialRender"', html)
        self.assertIn('id="materialRenderProgress"', html)
        self.assertIn('id="materialRenderProgressFill"', html)
        self.assertIn("render-settings.js?v=20261021.2", html)
        self.assertIn("material-uv-mapping.js?v=20261021.3", html)
        self.assertIn("material-folder-upload.js?v=20261021.1", html)
        self.assertIn('id="matCropCenterU"', html)
        self.assertIn('id="matCropSizeV"', html)
        self.assertIn('onclick="applyLongGrainPreset21006()"', html)
        self.assertIn("app.js?v=20261031.1", html)
        self.assertIn('value="wood_reference_v1"', html)
        from app import material_scene_spec
        reference_scene = material_scene_spec.resolve_scene_spec("wood_reference_v1")
        self.assertEqual(reference_scene["room"]["floor_uv_rotation_degrees"], 0.0)
        self.assertAlmostEqual(reference_scene["room"]["wall_z"], -1.1)
        self.assertTrue(reference_scene["lights"]["link_main_lights_to_preview"])
        self.assertEqual(reference_scene["lights"]["wall_wash"]["receivers"], ["Wood Studio Wall"])
        self.assertTrue((static_dir / "studio" / "material-uv-mapping.js").is_file())
        self.assertIn("applyMaterialUvTransform", javascript)
        self.assertNotIn("v20261021.1", html)
        self.assertIn("XUẤT THƯ VIỆN VẬT LIỆU", html)
        export_row = stylesheet.split(".export-bar-right {", 1)[1].split("}", 1)[0]
        self.assertIn("flex-wrap: nowrap", export_row)
        self.assertIn("material-persistence.js", html)
        self.assertIn("material-pathtracer-runtime.js", javascript)
        self.assertIn("DenoiseMaterial", pathtracer_entry)
        self.assertIn("const maxSamples = 1024", pathtracer_entry)
        self.assertTrue((static_dir / "libs" / "material-pathtracer-runtime.js").is_file())

    def test_portable_renderer_finds_its_bundled_blender_worker(self):
        self.require_imports()
        blender = find_blender_executable()
        self.assertIsNotNone(blender)
        self.assertTrue(blender.is_file())
        self.assertTrue(WORKER_SCRIPT.is_file())

    def test_portable_defaults_do_not_contain_development_machine_paths(self):
        self.require_imports()
        candidates = [
            PORTABLE_ROOT / "app" / "static" / "app.js",
            PORTABLE_ROOT / "app" / "static" / "index.html",
            PORTABLE_ROOT / "app" / "material_exporter.py",
        ]
        candidates.extend((PORTABLE_ROOT / "app" / "static" / "tools").glob("*"))
        for path in candidates:
            if path.is_file():
                content = path.read_text(encoding="utf-8", errors="replace")
                normalized = content.replace("/", "\\")
                self.assertNotIn("D:\\Project\\Upgrade4k", normalized, f"development path remains in {path}")

    def test_relative_output_folder_is_resolved_from_portable_root(self):
        self.require_imports()
        from app import config

        original_directory = Path.cwd()
        original_output = config.get_output_dir()
        try:
            with tempfile.TemporaryDirectory() as temporary_directory:
                os.chdir(temporary_directory)
                try:
                    resolved = config.set_output_dir("outputs")
                    self.assertEqual(resolved.resolve(), (PORTABLE_ROOT / "outputs").resolve())
                finally:
                    os.chdir(original_directory)
        finally:
            config.set_output_dir(str(original_output))

    def test_relative_material_scan_is_resolved_from_portable_root(self):
        self.require_imports()
        from app.processor import scan_local_folder
        from app.material_exporter import scan_folder_with_material_grouping

        original_directory = Path.cwd()
        try:
            with tempfile.TemporaryDirectory(prefix="material_scan_fixture_", dir=PORTABLE_ROOT) as temporary_directory:
                fixture_root = Path(temporary_directory)
                material_directory = fixture_root / "21386"
                material_directory.mkdir()
                Image.new("RGB", (8, 8), (130, 100, 72)).save(
                    material_directory / "21386-bitmap-wood-fullresolution.png"
                )
                relative_fixture = fixture_root.relative_to(PORTABLE_ROOT).as_posix()
                os.chdir(temporary_directory)
                try:
                    result = scan_local_folder(relative_fixture)
                    material_result = scan_folder_with_material_grouping(relative_fixture)
                finally:
                    os.chdir(original_directory)
            self.assertTrue(result["valid"], result)
            self.assertEqual(Path(result["folder_path"]).resolve(), (PORTABLE_ROOT / relative_fixture).resolve())
            self.assertGreater(result["total_found"], 0)
            self.assertTrue(material_result["success"], material_result)
        finally:
            os.chdir(original_directory)

    def test_final_render_releases_a_previously_loaded_upscaler_model(self):
        self.require_imports()
        from app import upscaler

        previous_instance = upscaler._upscaler_instance
        instance = SimpleNamespace(model=object(), current_model_key="4x-ultrasharp")
        upscaler._upscaler_instance = instance
        try:
            with patch.object(upscaler.torch.cuda, "is_available", return_value=False):
                released = upscaler.release_upscaler_model()
            self.assertTrue(released)
            self.assertIsNone(instance.model)
            self.assertIsNone(instance.current_model_key)
        finally:
            upscaler._upscaler_instance = previous_instance

    def test_render_route_releases_upscaler_before_starting_cycles(self):
        self.require_imports()
        request = main_module.Request({
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/material/render-cycles",
            "raw_path": b"/api/material/render-cycles",
            "query_string": b"",
            "headers": [(b"origin", b"http://localhost:7860"), (b"host", b"localhost:7860")],
            "server": ("localhost", 7860),
            "client": ("127.0.0.1", 12345),
        })
        events = []

        def release_model():
            events.append("release")

        def render(**kwargs):
            events.append("render")
            return {"success": True}

        with patch.object(main_module, "release_upscaler_model", side_effect=release_model), \
                patch.object(main_module, "render_material_cycles", side_effect=render):
            result = asyncio.run(main_module.api_material_render_cycles(request, {"material": {}}))

        self.assertEqual(result, {"success": True})
        self.assertEqual(events, ["release", "render"])

    def test_render_route_rejects_non_loopback_clients(self):
        self.require_imports()
        request = main_module.Request({
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/material/render-cycles",
            "raw_path": b"/api/material/render-cycles",
            "query_string": b"",
            "headers": [(b"origin", b"http://localhost:7860"), (b"host", b"localhost:7860")],
            "server": ("localhost", 7860),
            "client": ("203.0.113.25", 12345),
        })
        with patch.object(main_module, "render_material_cycles") as render:
            with self.assertRaises(main_module.HTTPException) as error:
                asyncio.run(main_module.api_material_render_cycles(request, {"material": {}}))

        self.assertEqual(error.exception.status_code, 403)
        render.assert_not_called()

    def test_cycles_default_camera_uses_positive_y_as_world_up(self):
        self.require_imports()
        blender = find_blender_executable()
        probe = Path(__file__).with_name("cycles_camera_orientation_probe.py")
        result = subprocess.run(
            [str(blender), "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(probe)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + "\n" + result.stderr)

    def test_cycles_reference_sphere_rests_on_floor_without_a_support_ring(self):
        self.require_imports()
        blender = find_blender_executable()
        probe = Path(__file__).with_name("cycles_sphere_scene_probe.py")
        result = subprocess.run(
            [str(blender), "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(probe)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + "\n" + result.stderr)

    def test_cycles_worker_preserves_light_link_and_uv_contracts(self):
        self.require_imports()
        blender = find_blender_executable()
        for probe_name in ("cycles_light_linking_probe.py", "cycles_material_uv_probe.py"):
            with self.subTest(probe=probe_name):
                probe = Path(__file__).with_name(probe_name)
                env = {**os.environ, "UPGRADE4K_TEST_ROOT": str(PORTABLE_ROOT)}
                result = subprocess.run(
                    [str(blender), "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(probe)],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                    env=env,
                )
                self.assertEqual(result.returncode, 0, result.stdout + "\n" + result.stderr)

    def test_corona_export_keeps_physical_legacy_noise_and_texture_scale(self):
        self.require_imports()
        materials = []
        for model in ("physical", "legacy"):
            materials.append({
                "id": f"wood_{model}",
                "base_color": {"name": "wood.jpg"},
                "bump": {"name": "wood_bump.jpg", "map_kind": "height"},
                "normal": {"name": "wood_normal.jpg", "map_kind": "normal"},
                "noise": {"name": "wood_noise.jpg", "map_kind": "scalar"},
                "params": {
                    "corona_model": model,
                    "noise_target": "refraction",
                    "texture_scale": 2.0,
                    "level": 1.0,
                    "roughness": 0.75,
                    "bump": 0.0,
                    "ior": 1.52,
                    "refract_amount": 0.35,
                },
            })
        script = generate_corona_master_maxscript(materials)
        self.assertIn("CoronaPhysicalMtl", script)
        self.assertIn("CoronaLegacyMtl", script)
        self.assertIn("texmapRefractLevel", script)
        self.assertIn("additionalBump", script)
        self.assertIn("U_Tiling = 0.500000", script)
        self.assertIn("baseBumpMapAmount = 0.00000", script)
        self.assertIn("baseMapAmount = 100.0", script)
        self.assertIn("mapamountDiffuse = 100.0", script)


if __name__ == "__main__":
    unittest.main()
