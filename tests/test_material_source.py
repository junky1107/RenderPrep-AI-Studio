import sys
import tempfile
import unittest
from pathlib import Path
from PIL import Image

from runtime_paths import get_runtime_root

RUNTIME_ROOT = get_runtime_root()
if str(RUNTIME_ROOT) not in sys.path:
    sys.path.insert(0, str(RUNTIME_ROOT))

from app.material_exporter import scan_folder_with_material_grouping  # noqa: E402
from app.material_source import make_source_info  # noqa: E402


class MaterialSourceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "Thư viện Gỗ"
        self.root.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def _add_material(self, relative_dir: str, code: str, filename: str):
        folder = self.root / relative_dir
        folder.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (8, 8), (120, 100, 80)).save(folder / f"{code}-diffuse-{filename}.jpg")
        Image.new("RGB", (8, 8), (128, 128, 255)).save(folder / f"{code}-normal-{filename}.png")

    def test_source_info_uses_relative_provenance_and_deterministic_collection(self):
        first = make_source_info(self.root, self.root / "Sồi" / "21386", "21386")
        again = make_source_info(self.root, self.root / "Sồi" / "21386", "21386")

        self.assertEqual(first, again)
        self.assertEqual(first["root_name"], "Thư viện Gỗ")
        self.assertEqual(first["relative_dir"], "Sồi/21386")
        self.assertNotIn(str(self.root), str(first))
        self.assertEqual(first["origin_status"], "known")

    def test_scan_keeps_same_material_code_in_distinct_source_folders_separate(self):
        self._add_material("Sồi/21386", "21386", "oak")
        self._add_material("Óc chó/21386", "21386", "walnut")

        result = scan_folder_with_material_grouping(str(self.root))

        self.assertTrue(result["success"])
        self.assertEqual(result["total_materials"], 2)
        first, second = result["materials"]
        self.assertEqual(first["display_code"], "21386")
        self.assertEqual(second["display_code"], "21386")
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual({item["source"]["relative_dir"] for item in result["materials"]}, {
            "Sồi/21386", "Óc chó/21386"
        })

    def test_single_material_scan_keeps_source_root_and_shared_bump(self):
        Image.new("RGB", (8, 8), (120, 100, 80)).save(self.root / "diffuse.jpg")
        Image.new("RGB", (8, 8), (128, 128, 255)).save(self.root / "normal.png")
        Image.new("L", (8, 8), 128).save(self.root / "Bump EV.jpg")

        result = scan_folder_with_material_grouping(str(self.root))

        self.assertEqual(result["total_materials"], 1)
        material = result["materials"][0]
        self.assertEqual(material["source"]["relative_dir"], ".")
        self.assertTrue(material["bump"]["is_shared"])


if __name__ == "__main__":
    unittest.main()
