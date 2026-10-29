import sys
import tempfile
import unittest
from pathlib import Path

from runtime_paths import get_runtime_root

RUNTIME_ROOT = get_runtime_root()
if str(RUNTIME_ROOT) not in sys.path:
    sys.path.insert(0, str(RUNTIME_ROOT))

from app.material_output_paths import OutputPathError, plan_render_outputs  # noqa: E402


def material(material_id="oak-id", name="Gỗ sồi", relative_dir="Sồi/21386"):
    return {
        "id": material_id,
        "custom_name": name,
        "source": {
            "version": 1,
            "collection_id": "a" * 16,
            "material_key": material_id,
            "root_name": "Thư viện Gỗ",
            "relative_dir": relative_dir,
            "display_code": "21386",
            "origin_status": "known",
        },
    }


class MaterialOutputPathTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "outputs" / "material_renders"
        self.root.mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def test_single_and_batch_use_source_tree_and_custom_material_filename(self):
        items = plan_render_outputs(
            [material(), material("walnut-id", "Óc chó", "Óc chó/21387")], self.root
        )

        self.assertEqual(items[0]["relative_path"], "Thư viện Gỗ/Sồi/21386/Gỗ sồi.png")
        self.assertEqual(items[1]["relative_path"], "Thư viện Gỗ/Óc chó/21387/Óc chó.png")
        self.assertEqual(items[0]["resolved_path"], str(self.root / items[0]["relative_path"]))
        self.assertIsNone(items[0]["run_directory"])

    def test_existing_output_uses_readable_run_folder_without_renaming_image(self):
        first = plan_render_outputs([material()], self.root)[0]
        target = Path(first["resolved_path"])
        target.parent.mkdir(parents=True)
        target.write_bytes(b"existing image")

        next_output = plan_render_outputs([material()], self.root)[0]

        self.assertEqual(next_output["run_directory"], "Lan_002")
        self.assertTrue(next_output["relative_path"].startswith("Lan_002/"))
        self.assertTrue(next_output["relative_path"].endswith("/Gỗ sồi.png"))
        self.assertEqual(target.read_bytes(), b"existing image")

    def test_unsafe_and_duplicate_paths_are_rejected_before_render(self):
        with self.assertRaises(OutputPathError):
            plan_render_outputs([material(relative_dir="../outside")], self.root)
        with self.assertRaises(OutputPathError):
            plan_render_outputs([material(), material("oak-id-2")], self.root)


if __name__ == "__main__":
    unittest.main()
