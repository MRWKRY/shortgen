"""演出メモの検査と、プランへの組み立てのテスト。"""

from __future__ import annotations

import copy
import re
import unittest

from shortgen.assets import AssetsConfig
from shortgen.config import get_project_root, load_config_file
from shortgen.direction.memo import _clip_text, _shift, check_memo, compile_cut, default_memo
from shortgen.direction.places import BLOCKS, StageError, all_places, check_stage, stage_places
from shortgen.direction.plan import SETS, resolve_cut

CUT = {
    "cut_id": 3, "location": "A", "start_frame": 0, "frames": 150, "warnings": [], "sfx": [], "action_text": "人気者が主人公を指差す",
    "camera_text": "人気者のアップ", "is_blackout": False,
    "subtitles": [
        {"start_frame": 3, "is_dialogue": True, "speaker_name": "人気者", "text": "「ねえ」", "chunks": [{"start_frame": 3}, {"start_frame": 40}]},
        {"start_frame": 80, "is_dialogue": False, "speaker_name": "ナレーション", "text": "次", "chunks": [{"start_frame": 80}]},
    ],
}
MEMO = {
    "cut": 3, "place": "客席前の広場",
    "people": [
        {"id": "hero", "who": "主人公", "spot": "left", "face": "robo", "do": [{"act": "look_down", "at": "sub9"}]},
        {"id": "robo", "robot": "A", "spot": "right", "face": "hero", "do": [{"act": "punch", "to": "hero", "at": "sub0.1", "firm": True}]},
        {"id": "star", "who": "人気者", "spot": "back_left", "do": [{"act": "walk_in", "at": 0}]},
    ],
    "shots": [{"subject": "hero", "also": ["robo"], "size": "full", "side": "front"}],
    "crowd": ["onlookers"],
}


class TestMemo(unittest.TestCase):
    def setUp(self) -> None:
        self.assets, self.places = AssetsConfig.load(), all_places()
        self.sounds = load_config_file(None, "sounds.yaml")

    def check(self, memo):
        return check_memo(memo, CUT, self.places, self.assets, self.sounds)

    def plan(self, memo, **kw):
        raw = compile_cut(memo, CUT, self.places[memo["place"]], 30, **kw)
        return raw, resolve_cut(raw, CUT, 30, self.assets)

    def test_good_memo_becomes_a_valid_plan_at_every_safety_level(self) -> None:
        self.assertEqual(self.check(MEMO), [])
        for safety in range(4):
            raw, d = self.plan(MEMO, safety=safety)
            self.assertEqual(d["actors"][1]["strikes"][0]["at"], 40)
            self.assertTrue(all(a["at"] < b["at"] for a, b in zip(d["camera"], d["camera"][1:])))

    def test_every_place_and_action_compiles(self) -> None:
        from shortgen.direction.memo import ACTS, NEEDS_TARGET

        for name in self.places:
            for act in ACTS:
                do = {"act": act, "at": "sub1", "to": "b" if act in NEEDS_TARGET else "away", "limb": "arm_r"}
                robot = {"robot": "analyzer"} if act == "scan" else {"robot": "B"}
                memo = {"cut": 3, "place": name, "people": [
                    {"id": "a", **robot, "do": [do]}, {"id": "b", "who": "人気者", "spot": "right"}], "shots": [{"subject": "a"}]}
                self.assertEqual(self.check(memo), [], f"{name} {act}")
                self.plan(memo)

    def test_fighters_do_not_overlap_and_are_shot_from_the_side(self) -> None:
        raw, _ = self.plan(MEMO)
        hero, robo = raw["actors"][0], raw["actors"][1]
        self.assertGreater(abs(hero["at"][0] - robo["at"][0]), 1.6)
        world = hero["face"] + raw["camera"][0]["azimuth"]  # カメラのある方角。0 = 手前
        self.assertLess(abs((world + 180) % 360 - 180), 30)

    def test_floating_person_rises(self) -> None:
        memo = {"cut": 3, "place": "ドーム前", "time": "night", "people": [
            {"id": "hero", "who": "主人公", "height": 2, "do": [{"act": "float", "at": 1, "height": 1}]}], "shots": [{"subject": "hero"}]}
        raw, _ = self.plan(memo)
        z = raw["actors"][0]["keys"]["z"]
        self.assertEqual((z[0][1], z[-1][1], raw["time"]), (2.0, 3.0, "night"))

    def test_mistakes_are_explained(self) -> None:
        def broken(fn):
            m = copy.deepcopy(MEMO)
            fn(m)
            return " ".join(self.check(m))
        self.assertIn("place", broken(lambda m: m.update(place="月")))
        self.assertIn("人物「ドラゴン」", broken(lambda m: m["people"][0].update(who="ドラゴン")))
        self.assertIn("動き「fly」", broken(lambda m: m["people"][0].update(do=[{"act": "fly"}])))
        self.assertIn("セリフを話す「人気者」", broken(lambda m: m["people"].pop()))
        self.assertIn("subject", broken(lambda m: m["shots"][0].update(subject="x")))
        self.assertIn("time", broken(lambda m: m.update(time="朝")))

    def test_fallback_memo_is_always_usable(self) -> None:
        memo = default_memo(CUT, self.places, self.assets)
        self.assertEqual(self.check(memo), [])
        self.plan(memo)

    def test_time_arithmetic_and_screen_text(self) -> None:
        self.assertEqual([_shift("sub1", 0.3), _shift("end-0.5", 0.5), _shift(1.2, 0.3), _shift("0.5", 1)], ["sub1+0.3", "end", 1.5, 1.5])
        self.assertEqual(_clip_text("final round!", 60, 18), "FINAL ROU")


class TestStages(unittest.TestCase):
    STAGE = {
        "about": "原っぱ", "ground": {"block": "grass", "area": [-20, -20, 20, 40]}, "blocks": [[-4, 6, 0, 4, 7, 5, "wall_white"]],
        "screens": {"sign": {"lo": [-2, 5.8, 2], "hi": [2, 5.9, 3]}}, "places": {"原っぱ": {"at": [0, 0, 0]}},
    }

    def test_stage_is_checked(self) -> None:
        check_stage(copy.deepcopy(self.STAGE), "field")
        place = stage_places("field", self.STAGE)[0]
        self.assertEqual((place.set, place.panels["sign"][:2]), ("field", (90, 22)))
        for key, value in (("blocks", [[0, 0, 0, 1, 1, 1, "cheese"]]), ("blocks", [[2, 0, 0, 1, 1, 1, "grass"]]), ("places", {}), ("ground", {})):
            with self.assertRaises(StageError):
                check_stage({**copy.deepcopy(self.STAGE), key: value}, "field")

    def test_every_listed_block_exists(self) -> None:
        text = (get_project_root() / "src/shortgen/blender/textures.py").read_text(encoding="utf-8")
        names = set(re.findall(r'"([a-z0-9_]+)"', text))
        self.assertEqual(set(BLOCKS) - names, set())

    def test_builtin_places_use_real_sets(self) -> None:
        self.assertLessEqual({p.set for p in all_places({}).values()}, SETS)


if __name__ == "__main__":
    unittest.main()
