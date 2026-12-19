"""登場人物の登録、カット表生成プロンプト、口パクの計算のテスト。"""

from __future__ import annotations

import unittest

from shortgen.assets import MOB, AssetsConfig
from shortgen.audio.casting import CastConfig
from shortgen.config import get_project_root
from shortgen.cuttable.parser import parse_cuttable_file
from shortgen.direction.speech import speech_frames
from shortgen.story.prompts import estimate_target_duration, render_story_prompts


def mora(vowel: str, sec: float, pitch: float = 5.0) -> dict:
    return {"text": "", "vowel": vowel, "vowel_length": sec, "pitch": pitch}


class TestAssets(unittest.TestCase):
    def setUp(self) -> None:
        self.assets = AssetsConfig.load(get_project_root() / "configs" / "assets.yaml")

    def test_all_skins_exist_and_every_role_has_a_voice(self) -> None:
        self.assertEqual(self.assets.missing_skins(), [])
        cast = CastConfig.load()
        for name in ("主人公", "人気者", "校長", "アイドル", "お金持ち", "間抜け"):
            self.assertIn(name, self.assets.characters)
            self.assertIn(cast.characters[name], cast.roles)

    def test_crowd_uses_only_the_two_mob_skins(self) -> None:
        self.assertEqual(set(self.assets.crowd_skins), {"placeholder_mob_a.png", "placeholder_mob_b.png"})

    def test_people_in_appendix_a(self) -> None:
        cuts = parse_cuttable_file(get_project_root() / "samples" / "appendix_a_cuttable.md")
        rows = {str(c.cut_id): c.action_text for c in cuts.cuts}
        self.assertEqual(self.assets.people_in(rows["8"]), ["お金持ち", "間抜け"])
        self.assertEqual(self.assets.people_in(rows["11"]), [MOB])
        self.assertEqual(self.assets.people_in(rows["2"]), ["母親", "子"])
        self.assertEqual(self.assets.people_in(rows["25"])[:2], ["校長", "奇妙な3人"])

    def test_prompt_lists_every_character(self) -> None:
        system, messages = render_story_prompts(
            "この町では、みんな歌で戦う。", assets=self.assets, extra={"places": "P", "voices": "V", "sounds": "S"},
        )
        for c in self.assets.characters.values():
            self.assertIn(f"- {c.name}: {c.about}", system)
        self.assertNotRegex(system, r"\{[a-z_]+\}")
        self.assertIn("お金持ち＋Aロボ", messages[1]["content"])
        self.assertIn("みんな歌で戦う", messages[-1]["content"])

    def test_duration_grows_with_story(self) -> None:
        short, long = (estimate_target_duration("僕は歩いた。" * n)["recommended_sec"] for n in (5, 60))
        self.assertLess(short, long)


class TestSpeechFrames(unittest.TestCase):
    def test_mouth_follows_moras_and_closes_in_pauses(self) -> None:
        query = {
            "prePhonemeLength": 0.1, "postPhonemeLength": 0.1,
            "accent_phrases": [
                {"moras": [mora("a", 0.2), mora("N", 0.2)], "pause_mora": mora("pau", 0.2)},
                {"moras": [mora("o", 0.2)]},
            ],
        }
        fr = speech_frames(query, 1.0, 30)
        self.assertEqual(len(fr), 30)
        at = lambda t: fr[int(t * 30)]  # noqa: E731
        self.assertEqual((at(0.02).vowel, at(0.02).nod), (None, 0.0))
        self.assertEqual(at(0.2).vowel, "a")
        self.assertGreater(at(0.2).open, 0.9)
        self.assertIsNone(at(0.4).vowel)
        self.assertEqual((at(0.6).vowel, at(0.6).nod), (None, 0.0))
        self.assertEqual(at(0.8).vowel, "o")
        self.assertIsNone(at(0.97).vowel)

    def test_same_vowel_still_moves_and_nod_is_visible(self) -> None:
        fr = speech_frames({"accent_phrases": [{"moras": [mora("a", 0.15)] * 8}]}, 1.2, 30)
        opens = [f.open for f in fr]
        self.assertGreater(max(opens) - min(opens), 0.3)
        self.assertGreater(max(f.nod for f in fr), 4.0)
        self.assertLess(min(f.nod for f in fr), 0.5)


if __name__ == "__main__":
    unittest.main()
