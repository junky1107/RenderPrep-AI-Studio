import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from runtime_paths import get_runtime_root

RUNTIME_ROOT = get_runtime_root()
if str(RUNTIME_ROOT) not in sys.path:
    sys.path.insert(0, str(RUNTIME_ROOT))

from app.material_reference import (
    ReferenceManifestError,
    build_reference_manifest,
    validate_comparison_pair,
    verify_reference_manifest,
)


class MaterialReferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.map_path = self.root / "wood.png"
        Image.new("RGB", (8, 4), (110, 80, 50)).save(self.map_path)
        self.material = {
            "id": "21386",
            "surface_mode": "combined",
            "parameters": {"level": 1.0, "roughness": 0.4, "bump": 0.2, "ior": 1.52},
            "maps": {
                "base_color": {"name": "wood.png", "path": str(self.map_path), "uv": {"u": 1, "v": 1}},
            },
        }
        self.scene = {
            "geometry": {"id": "sphere", "radius": 0.48, "units": "m"},
            "camera": {"position": [0, 1, 3], "fov": 35},
            "environment": {"color": [0.18, 0.18, 0.18], "strength": 0.2},
            "resolution": {"width": 512, "height": 512},
            "crop": {"x": 0, "y": 0, "width": 1, "height": 1},
            "lights": [{"id": "key", "power": 100}],
            "color_management": {"view_transform": "AgX", "exposure": 0},
            "quality": {"samples": 64, "denoise": True},
        }
        self.engine = {"name": "cycles", "version": "4.5"}

    def manifest(self, material=None, scene=None, engine=None):
        return build_reference_manifest(
            material or self.material,
            scene or self.scene,
            engine or self.engine,
        )

    def test_manifest_fingerprints_map_mode_uv_engine_and_color_settings(self):
        base_hash = self.manifest()["manifest_hash"]

        variants = []
        for edit in (
            lambda material: material["maps"]["base_color"]["uv"].update(u=2),
            lambda material: material.update(surface_mode="height"),
        ):
            material = json.loads(json.dumps(self.material))
            edit(material)
            variants.append(self.manifest(material=material)["manifest_hash"])
        variants.append(self.manifest(engine={"name": "corona_max", "version": "13"})["manifest_hash"])
        color_scene = json.loads(json.dumps(self.scene))
        color_scene["color_management"]["exposure"] = 1
        variants.append(self.manifest(scene=color_scene)["manifest_hash"])

        self.assertTrue(all(value != base_hash for value in variants))

    def test_manifest_records_map_hash_dimensions_and_never_absolute_path(self):
        manifest = self.manifest()
        asset = manifest["material"]["maps"]["base_color"]

        self.assertEqual(asset["dimensions"], [8, 4])
        self.assertEqual(len(asset["sha256"]), 64)
        self.assertNotIn(str(self.root), json.dumps(manifest))

    def test_changed_map_bytes_change_manifest_hash(self):
        old_hash = self.manifest()["manifest_hash"]
        Image.new("RGB", (8, 4), (20, 30, 40)).save(self.map_path)

        self.assertNotEqual(self.manifest()["manifest_hash"], old_hash)

    def test_saved_manifest_hash_detects_tampering(self):
        manifest = self.manifest()
        self.assertTrue(verify_reference_manifest(manifest))
        manifest["scene"]["camera"]["fov"] = 80
        self.assertFalse(verify_reference_manifest(manifest))

    def test_manifest_rejects_missing_map_files(self):
        material = json.loads(json.dumps(self.material))
        material["maps"]["base_color"]["path"] = str(self.root / "missing.png")

        with self.assertRaises(ReferenceManifestError):
            self.manifest(material=material)

    def test_comparison_allows_different_engines_when_inputs_match(self):
        reference = self.manifest(engine={"name": "corona_max", "version": "13"})
        candidate = self.manifest(engine=self.engine)

        self.assertEqual(validate_comparison_pair(reference, candidate), [])

    def test_comparison_allows_color_pipeline_to_be_measured_as_a_difference(self):
        reference = self.manifest(engine={"name": "corona_max", "version": "13"})
        candidate_scene = json.loads(json.dumps(self.scene))
        candidate_scene["color_management"] = {"view_transform": "AgX", "exposure": 0.5}
        candidate = self.manifest(scene=candidate_scene, engine=self.engine)

        self.assertEqual(validate_comparison_pair(reference, candidate), [])

    def test_comparison_rejects_missing_maps_and_camera_resolution_or_crop_mismatch(self):
        reference = self.manifest()
        candidate_without_map = self.manifest(material={
            **self.material,
            "maps": {},
        })
        candidate_scene = json.loads(json.dumps(self.scene))
        candidate_scene["camera"]["fov"] = 45
        candidate_camera = self.manifest(scene=candidate_scene)
        candidate_scene = json.loads(json.dumps(self.scene))
        candidate_scene["resolution"]["width"] = 1024
        candidate_resolution = self.manifest(scene=candidate_scene)
        candidate_scene = json.loads(json.dumps(self.scene))
        candidate_scene["crop"]["x"] = 0.1
        candidate_crop = self.manifest(scene=candidate_scene)

        self.assertTrue(validate_comparison_pair(reference, candidate_without_map))
        self.assertTrue(validate_comparison_pair(reference, candidate_camera))
        self.assertTrue(validate_comparison_pair(reference, candidate_resolution))
        self.assertTrue(validate_comparison_pair(reference, candidate_crop))


if __name__ == "__main__":
    unittest.main()
