"""話者の推定・配役・話速のテスト。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from shortgen.audio.casting import CastConfig, RoleVoiceConfig
from shortgen.config import AppConfig, get_project_root, load_config_file
from shortgen.cuttable.parser import parse_cuttable_file
from shortgen.spec import apply_reading_replacements, build_spec


class TestCasting(unittest.TestCase):
    def test_appendix_a_speakers(self) -> None:
        spec = build_spec(
            parse_cuttable_file(get_project_root() / "samples" / "appendix_a_cuttable.md"),
            config=AppConfig.load(), cast=CastConfig.load(), user_dict=load_config_file(None, "user_dict.yaml"),
        )
        dialogue = {
            c["cut_id"]: (s["speaker_name"], s["speaker_role"], s["voicevox_speaker"])
            for c in spec["cuts"] for s in c["subtitles"] if s["is_dialogue"]
        }
        girl = ("人気者", "少女", "春日部つむぎ")
        self.assertEqual(dialogue, {
            12: girl, 17: girl, 19: girl, 24: girl,
            21: ("分析ロボ", "ロボ", "玄野武宏"), 26: ("校長", "男", "玄野武宏"),
        })
        narration = [s for c in spec["cuts"] for s in c["subtitles"] if not s["is_dialogue"]]
        self.assertEqual({s["voicevox_speaker"] for s in narration}, {"青山龍星"})
        self.assertTrue(next(c for c in spec["cuts"] if c["cut_id"] == 21)["subtitles"][0]["audio_effect"]["enabled"])
        self.assertEqual([c["cut_id"] for c in spec["cuts"] if c["keep_hint_duration"]], [12, 15, 27, 28])

    def test_unassigned_character_gets_no_voice(self) -> None:
        cast = CastConfig(
            roles={"ナレーション": RoleVoiceConfig("ナレーション", "青山龍星", "ノーマル", "voicevox")},
            characters={"ナレーション": "ナレーション", "謎のキャラ": None},
            line_overrides={},
        )
        res = cast.resolve_speaker(
            is_dialogue=True, speaker_col_value="謎のキャラ", camera_text="", action_text="",
            subtitle_text="「こんにちは」", prev_dialogue_speaker=None, actor_aliases=[],
        )
        self.assertEqual(res["speaker_source"], "unassigned")
        self.assertIsNone(res["voicevox_speaker"])

    def test_default_speed_and_role_override(self) -> None:
        for role in CastConfig.load().roles.values():
            self.assertAlmostEqual(role.voice_params["speedScale"], 1.12)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "cast.yaml"
            p.write_text(
                "defaults: {voice_params: {speedScale: 1.12}}\n"
                "roles:\n  女: {voicevox_speaker: 四国めたん}\n"
                "  男: {voicevox_speaker: 玄野武宏, voice_params: {speedScale: 1.05}}\n",
                encoding="utf-8",
            )
            roles = CastConfig.load(p).roles
            self.assertAlmostEqual(roles["女"].voice_params["speedScale"], 1.12)
            self.assertAlmostEqual(roles["男"].voice_params["speedScale"], 1.05)

    def test_reading_replacements(self) -> None:
        user_dict = load_config_file(None, "user_dict.yaml")
        self.assertEqual(apply_reading_replacements("F〜Aクラスだよ", user_dict), "エフからエークラスだよ")
        self.assertEqual(apply_reading_replacements("「……判定完了。Sクラス」", user_dict), "、判定完了。エスクラス")


if __name__ == "__main__":
    unittest.main()
