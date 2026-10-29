import math
import sys
import unittest
from pathlib import Path

from runtime_paths import get_runtime_root

ROOT = get_runtime_root()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.material_lighting import rotate_light_position


class MaterialLightingTests(unittest.TestCase):
    def test_reference_angle_preserves_scene_preset_positions(self):
        position = (2.8, 3.8, 2.8)
        self.assertEqual(rotate_light_position(position, 75), position)

    def test_slider_rotates_all_axes_without_changing_height_or_radius(self):
        initial = (2.8, 3.8, 2.8)
        rotated = rotate_light_position(initial, 285)
        self.assertAlmostEqual(rotated[1], initial[1])
        self.assertAlmostEqual(math.hypot(rotated[0], rotated[2]), math.hypot(initial[0], initial[2]))
        self.assertAlmostEqual(rotated[0], -3.824871, places=5)
        self.assertAlmostEqual(rotated[2], -1.024871, places=5)

    def test_rejects_non_finite_positions_and_angles(self):
        with self.assertRaises(ValueError):
            rotate_light_position((0, 1, float("nan")), 75)
        with self.assertRaises(ValueError):
            rotate_light_position((0, 1, 1), float("inf"))


if __name__ == "__main__":
    unittest.main()
