import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from runtime_paths import get_runtime_root

ROOT = get_runtime_root()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TOOLS_ROOT = Path(__file__).resolve().parents[1] / "tools"
if str(TOOLS_ROOT) not in sys.path:
    sys.path.insert(0, str(TOOLS_ROOT))

from benchmark_material_quality import expand_cases, generate_maps, load_cases


class MaterialBenchmarkTests(unittest.TestCase):
    def test_fixture_has_six_source_cases_and_two_noise_routing_renders(self):
        cases = load_cases()
        self.assertEqual(len(cases), 6)
        self.assertEqual(len(cases[-1]["noise_targets"]), 2)

    def test_synthetic_fixture_maps_are_deterministic_and_have_expected_channels(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            maps_a = generate_maps(Path(temporary_directory) / "a")
            maps_b = generate_maps(Path(temporary_directory) / "b")
            for key in maps_a:
                self.assertEqual(maps_a[key].read_bytes(), maps_b[key].read_bytes())
            with Image.open(maps_a["height"]) as height:
                self.assertEqual(height.mode, "L")
            with Image.open(maps_a["normal"]) as normal:
                self.assertEqual(normal.mode, "RGB")
            with Image.open(maps_a["noise"]) as noise:
                self.assertEqual(noise.mode, "L")

    def test_expansion_builds_distinct_material_snapshots_for_noise_targets(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            expanded = expand_cases(load_cases(), generate_maps(Path(temporary_directory)))
        self.assertEqual(len(expanded), 7)
        routes = [case for case in expanded if case["source_case_id"] == "noise_routes"]
        self.assertEqual({case["noise_target"] for case in routes}, {"roughness", "refraction"})
        self.assertNotEqual(routes[0]["material"]["params"], routes[1]["material"]["params"])


if __name__ == "__main__":
    unittest.main()
