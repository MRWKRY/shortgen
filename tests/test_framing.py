"""構図ソルバーのテスト（Blender 不要）。"""

from __future__ import annotations

import itertools
import unittest

from shortgen.direction.framing import SHOT_SIZES, solve_framing


def box(cx: float, cy: float, z0: float, w: float, d: float, h: float) -> list:
    return list(itertools.product((cx - w / 2, cx + w / 2), (cy - d / 2, cy + d / 2), (z0, z0 + h)))


HEAD = box(0, 0, 1.35, 0.45, 0.45, 0.45)
BODY = box(0, 0, 0, 0.9, 0.45, 1.8)


class TestFraming(unittest.TestCase):
    def test_requested_size_and_anchor(self) -> None:
        for az, el, (part, size) in itertools.product((0, 35, -120, 180), (-25, 0, 40), SHOT_SIZES.values()):
            pts = HEAD if part == "head" else BODY
            fr = solve_framing(pts, size, azimuth_deg=az, elevation_deg=el, anchor=(0.0, 0.1), margin=0.0)
            if not fr.fits:
                self.fail(f"見切れ az={az} el={el} size={size}")
            self.assertLessEqual(fr.size, size + 1e-3)
            ys = [fr.pose.project(p)[1] for p in pts]
            self.assertAlmostEqual((min(ys) + max(ys)) / 2, 0.1, places=3)

    def test_backs_up_until_everything_fits(self) -> None:
        other = box(3.0, 1.0, 0, 1.5, 1.0, 3.0)
        fr = solve_framing(BODY, 0.7, must_see=BODY + other, margin=0.06)
        self.assertTrue(fr.fits)
        self.assertLess(fr.size, 0.7)
        for p in BODY + other:
            x, y, z = fr.pose.project(p)
            self.assertLessEqual(max(abs(x), abs(y)), 0.88 + 1e-6)
            self.assertGreater(z, 0)

    def test_front_view_is_not_mirrored(self) -> None:
        fr = solve_framing(BODY, 0.5)
        self.assertLess(fr.pose.position[1], 0)
        self.assertGreater(fr.pose.project((0.4, 0, 1))[0], 0)
        self.assertGreater(fr.pose.project((0, 0, 1.8))[1], fr.pose.project((0, 0, 0))[1])


if __name__ == "__main__":
    unittest.main()
