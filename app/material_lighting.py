"""Shared light-rig angle mapping used by the UI and Cycles worker."""

from __future__ import annotations

import math
from collections.abc import Sequence


def rotate_light_position(
    position: Sequence[float],
    angle_degrees: float,
    reference_angle_degrees: float = 75.0,
) -> tuple[float, float, float]:
    """Rotate an XYZ light position about Y relative to the UI's reference angle.

    The scene preset stores its default light direction. At the UI's default 75
    degrees that position is used as-is; subsequent slider movement rotates the
    full rig by the difference from that reference angle.
    """
    if len(position) != 3:
        raise ValueError("Light position must contain exactly three values.")
    try:
        x, y, z = (float(value) for value in position)
        angle = float(angle_degrees)
        reference = float(reference_angle_degrees)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Light position and angles must be finite numbers.") from exc
    if not all(math.isfinite(value) for value in (x, y, z, angle, reference)):
        raise ValueError("Light position and angles must be finite numbers.")
    delta = math.radians(angle - reference)
    cosine = math.cos(delta)
    sine = math.sin(delta)
    return (x * cosine + z * sine, y, -x * sine + z * cosine)
