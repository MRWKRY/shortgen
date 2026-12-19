"""演出プランの解釈のテスト。"""

from __future__ import annotations

import copy
import unittest

from shortgen.assets import AssetsConfig
from shortgen.config import get_project_root, load_config_file
from shortgen.direction.plan import (
    PlanError, attach_sfx, load_plan, resolve_cut, resolve_time,
)
from shortgen.direction.tracks import sample_step, sample_track

CUT = {
    "cut_id": 3, "location": "A", "start_frame": 100, "frames": 90, "warnings": [], "sfx": [],
    "subtitles": [
        {"start_frame": 103, "chunks": [{"start_frame": 103}, {"start_frame": 120}]},
        {"start_frame": 150, "chunks": [{"start_frame": 150}]},
    ],
}
RAW = {
    "actors": [{"id": "a", "who": "主人公", "at": [0, 0], "keys": {"arm_r": [[0, 0], ["sub1", -90]]}}],
    "camera": [{"at": 0, "subject": "a"}, {"at": "end", "subject": "a"}],
    "sfx": [{"at": "sub0.1", "name": "ポン"}],
}


class TestPlan(unittest.TestCase):
    def setUp(self) -> None:
        self.assets = AssetsConfig.load()

    def test_times_follow_the_voice(self) -> None:
        for text, frame in (("1.5", 45), (0, 0), ("sub0", 3), ("sub0.1", 20), ("sub1+0.2", 56), ("end", 89), ("end - 1", 59), ("sub1+9", 89)):
            self.assertAlmostEqual(resolve_time(text, CUT, 30), frame, msg=text)
        for bad in ("sub5", "sub1.3", "あと", ""):
            with self.assertRaises(PlanError):
                resolve_time(bad, CUT, 30)

    def test_sound_lands_on_the_same_frame(self) -> None:
        d = resolve_cut(RAW, CUT, 30, self.assets)
        spec = {"cuts": [copy.deepcopy(CUT)]}
        attach_sfx(spec, {"3": d}, load_config_file(None, "sounds.yaml"), get_project_root())
        self.assertEqual(spec["cuts"][0]["sfx"][0]["start_frame"], 120)

    def test_mistakes_are_reported(self) -> None:
        def broken(**kw):
            return {**copy.deepcopy(RAW), **kw}
        for raw in (
            broken(camera=[{"at": 0, "subject": "b"}]),
            broken(actors=[{"id": "a", "who": "知らない人"}]),
            broken(actors=[{"id": "a", "robot": "Z"}]),
            broken(actors=[{"id": "a", "who": "主人公", "keys": {"tail": [[0, 1]]}}]),
            broken(effects=[{"type": "laser"}]),
        ):
            with self.assertRaises(PlanError):
                resolve_cut(raw, CUT, 30, self.assets)

    def test_sampling(self) -> None:
        self.assertEqual([sample_track([[10, 0], [20, 8]], f) for f in (0, 15, 99)], [0, 4, 8])
        self.assertEqual(sample_step([[5, "?"], [9.6, "C"]], 4), (None, 0.0))
        self.assertEqual(sample_step([[5, "?"], [9.6, "C"]], 12), ("C", 2))

    def test_appendix_plan_loads(self) -> None:
        self.assertTrue({"1", "2", "3", "4"} <= set(load_plan(get_project_root() / "samples" / "appendix_a_plan.yaml")))


if __name__ == "__main__":
    unittest.main()
