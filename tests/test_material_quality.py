import sys
import unittest

from runtime_paths import get_runtime_root

RUNTIME_ROOT = get_runtime_root()
if str(RUNTIME_ROOT) not in sys.path:
    sys.path.insert(0, str(RUNTIME_ROOT))

from app.material_quality import QualityProfileError, resolve_quality  # noqa: E402


class MaterialQualityTests(unittest.TestCase):
    def test_balanced_profile_preserves_aspect_and_uses_settled_cycles_settings(self):
        quality = resolve_quality("balanced", 2400, 1200)
        self.assertEqual((quality["width"], quality["height"]), (1920, 960))
        self.assertEqual(quality["max_samples"], 256)
        self.assertEqual(quality["min_samples"], 64)
        self.assertEqual(quality["noise_threshold"], 0.01)
        self.assertTrue(quality["denoise"])

    def test_known_low_memory_caps_preview_once_without_changing_aspect(self):
        quality = resolve_quality("detail", 2000, 1000, {"vram_gb": 4})
        self.assertEqual((quality["width"], quality["height"]), (1280, 640))
        self.assertLessEqual(quality["max_samples"], 128)

    def test_rejects_invalid_dimensions_and_profile(self):
        with self.assertRaises(QualityProfileError):
            resolve_quality("ultra", 1920, 1080)
        with self.assertRaises(QualityProfileError):
            resolve_quality("balanced", 0, 1080)


if __name__ == "__main__":
    unittest.main()
