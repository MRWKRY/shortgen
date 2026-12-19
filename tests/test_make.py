"""ストーリーから動画までの一気通しのテスト（AI と Blender は使わず、差し替えて確かめる）。"""

from __future__ import annotations

import argparse
import copy
import io
import json
import logging
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from shortgen.assets import AssetsConfig
from shortgen.audio.casting import CastConfig
from shortgen.config import AppConfig, load_config_file
from shortgen.direction.places import StageError, all_places
from shortgen.story.llm import Gemini, LLMError, parse_json
from shortgen.story.make import Maker, is_bad
from shortgen.story.writer import _check_space, _tidy_stage, write_cuttable, write_memos
from shortgen.utils.yaml_io import dump_yaml, load_yaml

LOG = logging.getLogger("test")
HEAD = "## ロケーション一覧\n- `A`: 大通り\n\n## カット表\n| # | 秒 | 場所 | カメラ | 画面で起きること | 字幕 | 話者 |\n|---|---|---|---|---|---|---|\n"
DARK = "| {} | 1.5 | ― | 暗転 | ― | ― | ― |\n"
GOOD = (
    HEAD + DARK.format(0) + "| 1 | 3 | 大通り | 正面 | 主人公が歩く | この町では、みんな歌う。 | ナレーション |\n"
    "| 2 | 3 | 大通り | アップ | 主人公が話す | 「やあ」 | 主人公 |\n" + DARK.format(3)
)


def memo(cut: int) -> dict:
    return {"cut": cut, "place": "大通り", "people": [{"id": "hero", "who": "主人公"}], "shots": [{"subject": "hero", "size": "full"}]}


class FakeAI:
    def __init__(self, *answers: str) -> None:
        self.answers, self.asked = list(answers), []

    def generate(self, system, messages, **_kw):
        self.asked.append(messages)
        return self.answers.pop(0)


class TestWriter(unittest.TestCase):
    def setUp(self) -> None:
        self.kw = {"assets": AssetsConfig.load(), "places": all_places(), "sounds": load_config_file(None, "sounds.yaml"), "log": LOG}

    def table(self, ai):
        return write_cuttable("話", llm=ai, cast=CastConfig.load(None), max_total_sec=180, **self.kw)

    def test_bad_table_is_sent_back_with_the_reason(self) -> None:
        ai = FakeAI(GOOD.replace("| 主人公 |\n", "| 魔王 |\n"), f"```markdown\n{GOOD}\n```")
        self.assertEqual(self.table(ai).strip(), GOOD.strip())
        self.assertIn("魔王", ai.asked[1][-1]["content"])

    def test_gives_up_with_a_clear_message(self) -> None:
        with self.assertRaisesRegex(ValueError, "カットが|正しいカット表"):
            self.table(FakeAI(*["だめ"] * 3))

    def test_only_wrong_memos_are_asked_again_and_the_rest_falls_back(self) -> None:
        sub = {"is_dialogue": False, "speaker_name": "ナレーション", "text": "あ", "chunks": [{"start_frame": 2, "lines": ["あ"]}]}
        cut = {"location": "A", "start_frame": 0, "frames": 60, "subtitles": [sub], "camera_text": "", "action_text": "歩く", "is_blackout": False}
        spec = {"project": {"fps": 30}, "locations": {"A": "大通り"}, "cuts": [{**copy.deepcopy(cut), "cut_id": i} for i in (1, 2)]}
        wrong = json.dumps([{**memo(2), "place": "月"}], ensure_ascii=False)
        ai = FakeAI(json.dumps([memo(1), {**memo(2), "place": "月"}], ensure_ascii=False), wrong, wrong)
        got = write_memos(spec, [1, 2], llm=ai, story="話", **self.kw)
        self.assertEqual(got[1], memo(1))
        self.assertIn(got[2]["place"], self.kw["places"])
        self.assertIn("カット 2 だけ", ai.asked[1][-1]["content"])

    def test_stage_is_tidied_and_blocked_camera_is_refused(self) -> None:
        wall, floor = [-4, 8, 0, 4, 9, 5, "wall_white"], [-3, 3, 0, 3, 8, 0.3, "trim_wood"]
        frame, board = [-2.1, 7.85, 0.9, 2.1, 7.95, 3.1, "trim_wood"], [-2, 7.9, 1, 2, 8, 3, "chalkboard"]
        data = {"blocks": [wall, floor, frame, board], "places": {"前": {"at": [0, 4.5, 0]}, "下": {"at": [0, 0, 0.5]}}}
        _tidy_stage(data)
        self.assertLess(board[4], frame[1])
        self.assertEqual([p["at"][2] for p in data["places"].values()], [0.3, 0])
        _check_space(data)
        data["blocks"].append([-1, -4, 0, 1, -3, 1, "crate"])
        with self.assertRaisesRegex(StageError, "下"):
            _check_space(data)


class TestGemini(unittest.TestCase):
    def call(self, *results):
        waits: list[float] = []
        with mock.patch("urllib.request.urlopen", side_effect=results), mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}):
            return Gemini(AppConfig.load(None), sleep=waits.append).generate("s", [{"role": "user", "content": "u"}]), waits

    @staticmethod
    def error(code):
        return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b"{}"))

    def test_busy_server_is_retried(self) -> None:
        ok = io.BytesIO(json.dumps({"candidates": [{"content": {"parts": [{"text": "はい"}]}}]}).encode())
        text, waits = self.call(self.error(503), ok)
        self.assertEqual((text, len(waits)), ("はい", 1))

    def test_bad_key_and_missing_key_stop_at_once(self) -> None:
        with self.assertRaisesRegex(LLMError, "API キー"):
            self.call(self.error(403))
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": ""}), self.assertRaisesRegex(LLMError, "GEMINI_API_KEY"):
            Gemini(AppConfig.load(None)).generate("s", [])

    def test_daily_limit_is_not_retried(self) -> None:
        body = b'{"error": {"message": "Generate content requests per day limit exceeded"}}'
        with self.assertRaisesRegex(LLMError, "1日の使用回数"):
            self.call(urllib.error.HTTPError("u", 429, "x", {}, io.BytesIO(body)))

    def test_json_in_code_fence(self) -> None:
        self.assertEqual(parse_json('```json\n{"a": 1}\n```'), {"a": 1})


class TestMaker(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "story.md").write_text("この町では、みんな歌う。", encoding="utf-8")

    def run_once(self, *answers, **kw):
        from shortgen.cli import _client

        args = argparse.Namespace(**{"story": str(self.dir / "story.md"), "out": str(self.dir / "out"), "config": None, "cast": None, "assets": None,
                                     "mock_voice": True, "redo": None, "redo_cuts": None, **kw})
        ai = FakeAI(*answers)
        m = Maker(args, _client, ai)
        m.make_table()
        m.make_plan(m.make_spec())
        return m, ai

    def both(self):
        return json.dumps([memo(1), memo(2)], ensure_ascii=False)

    def test_second_run_asks_nothing_and_edits_redo_only_that_cut(self) -> None:
        self.run_once(GOOD, self.both())
        _, ai = self.run_once()
        self.assertEqual(ai.asked, [])
        table = self.dir / "out" / "cuttable.md"
        table.write_text(table.read_text(encoding="utf-8").replace("主人公が話す", "主人公が手を上げる"), encoding="utf-8")
        _, ai = self.run_once(json.dumps([memo(2)], ensure_ascii=False))
        self.assertEqual(len(ai.asked), 1)

    def test_hand_edited_plan_is_kept(self) -> None:
        self.run_once(GOOD, self.both())
        file = self.dir / "out" / "plan.yaml"
        plan = load_yaml(file)
        plan["cuts"]["1"]["camera"][0]["azimuth"] = 77
        dump_yaml(plan, file)
        for _ in range(2):
            m, _ai = self.run_once()
            self.assertEqual((m.own, m.plan[1]["camera"][0]["azimuth"]), ({1}, 77))
        m, _ai = self.run_once(json.dumps([memo(1)], ensure_ascii=False), redo_cuts="1")
        self.assertNotEqual(m.plan[1]["camera"][0]["azimuth"], 77)

    def test_video_starts_without_a_blackout(self) -> None:
        m, _ai = self.run_once(GOOD, self.both())  # 表の #0 は暗転
        spec = m.make_spec()
        self.assertEqual([c["cut_id"] for c in spec["cuts"]], [1, 2, 3])
        self.assertEqual(spec["cuts"][0]["start_frame"], 0)

    def test_changed_story_keeps_the_old_table(self) -> None:
        self.run_once(GOOD, self.both())
        (self.dir / "story.md").write_text("別の話", encoding="utf-8")
        self.run_once(GOOD, self.both())
        self.assertTrue((self.dir / "out" / "cuttable.old.md").exists())

    def test_framing_verdict(self) -> None:
        ok = {"shrink": 1.0, "notes": [], "checks": {"0": {"fits": True, "visible": 1.0}}}
        self.assertFalse(is_bad(ok))
        self.assertTrue(is_bad({**ok, "shrink": 0.3}))
        self.assertTrue(is_bad({**ok, "checks": {"0": {"fits": True, "visible": 0.2}}}))


if __name__ == "__main__":
    unittest.main()
