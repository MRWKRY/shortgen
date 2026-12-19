"""大テロップの区切り・大きさ・切り替え時刻のテスト。"""

from __future__ import annotations

import unittest

from shortgen.config import get_project_root, load_config_file
from shortgen.cuttable.parser import parse_cuttable_file
from shortgen.subtitles.chunking import NO_LINE_START, chunk_text
from shortgen.subtitles.font_metrics import load_font_metrics
from shortgen.subtitles.generator import frame_to_ass_ts, hex_to_ass_bgr, make_chunk_style, resolve_font_path
from shortgen.subtitles.timing import chunk_start_times


def _mora(length: float) -> dict:
    return {"text": "ア", "vowel": "a", "vowel_length": length, "consonant_length": None, "pitch": 5.0}


class TestChunking(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = load_config_file(None, "subtitles.yaml")
        cls.protected = tuple(load_config_file(None, "user_dict.yaml")["reading_replacements"])
        cls.metrics = load_font_metrics(str(resolve_font_path(cls.cfg)))
        cls.style = make_chunk_style(cls.cfg, cls.metrics, cls.protected)

    def _assert_valid(self, text: str) -> None:
        chunks = chunk_text(text, self.style)
        self.assertEqual("".join(c.source for c in chunks), text)
        for c in chunks:
            self.assertIn(len(c.lines), (1, 2), text)
            self.assertGreaterEqual(min(c.scales), self.style.min_scale_x)
            for line, sx in zip(c.lines, c.scales):
                self.assertTrue(line)
                self.assertNotIn(line[0], NO_LINE_START - set("…"), f"行頭禁則: {line}")
                self.assertLessEqual(self.metrics.width_em(line) * self.style.size_px * sx, self.style.usable_px + 0.01, line)

    def test_all_appendix_a_lines_fit_in_safe_area(self) -> None:
        parsed = parse_cuttable_file(get_project_root() / "samples" / "appendix_a_cuttable.md")
        for cut in parsed.cuts:
            for seg in cut.subtitle_segments:
                self._assert_valid(seg.text)

    def test_awkward_inputs_still_fit(self) -> None:
        for text in (
            "あ", "……", "「！？」", "スーパーウルトラハイパーミラクルロボットグランプリ", "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
            "ぁぁぁぁぁぁぁぁぁぁぁぁぁぁぁぁぁぁ", "超巨大高層建築物群落成記念式典実行委員会",
        ):
            with self.subTest(text):
                chunks = chunk_text(text, self.style)
                self.assertEqual("".join(c.source for c in chunks), text)
                for c in chunks:
                    for line, sx in zip(c.lines, c.scales):
                        self.assertLessEqual(
                            self.metrics.width_em(line) * self.style.size_px * sx, self.style.usable_px + 0.01
                        )

    def test_replacement_words_are_never_split(self) -> None:
        for text in ("町中の汎用ロボットにF〜Aクラスで分析され、登録される。", "「もしもし、ロボ無しさん！」"):
            chunks = chunk_text(text, self.style)
            word = "F〜A" if "F〜A" in text else "ロボ無しさん"
            self.assertTrue(any(word in c.source for c in chunks))

    def test_long_phrases_break_at_word_joints(self) -> None:
        for text, bad in (("「取ってあげようか」", "取ってあ"), ("飛ぶ権利を買い集めようとして、", "買い集"),
                          ("今でもその話ばかりしている。", "して")):
            lines = [ln for c in chunk_text(text, self.style) for ln in c.lines]
            self.assertFalse(any(ln.endswith(bad) for ln in lines), lines)

    def test_dependent_words_stay_with_previous(self) -> None:
        sources = [c.source for c in chunk_text("「私のロボットは、Aクラスなのよ……？」", self.style)]
        self.assertFalse(any(s.startswith("よ") for s in sources))
        lines = [ln for c in chunk_text("「私のロボットは、Aクラスなのよ……？」", self.style) for ln in c.lines]
        self.assertFalse(any(ln.startswith("よ") for ln in lines))

    def test_brackets_and_trailing_punctuation_are_hidden(self) -> None:
        text = "".join(ln for c in chunk_text("「君、興味深いね。」", self.style) for ln in c.lines)
        self.assertEqual(text, "君興味深いね")

    def test_expressive_marks_are_kept(self) -> None:
        for text, mark in (("「どういうことなの……」", "……"), ("それも……Sクラス？", "？"), ("「ロボ無しさん！」", "！")):
            self.assertIn(mark, "".join(ln for c in chunk_text(text, self.style) for ln in c.lines))

    def test_font_size_is_real_glyph_size(self) -> None:
        self.assertAlmostEqual(self.metrics.ass_size_ratio, 1.395, places=3)
        self.assertAlmostEqual(self.metrics.width_em("ロボット"), 4.0, places=2)
        self.assertLess(self.metrics.width_em("F"), 0.8)


class TestTiming(unittest.TestCase):
    def test_pause_is_used_as_anchor(self) -> None:
        # 2モーラ(0.2秒) → 間(1.0秒) → 4モーラ(0.4秒)
        query = {
            "accent_phrases": [
                {"moras": [_mora(0.1)] * 2, "pause_mora": _mora(1.0)},
                {"moras": [_mora(0.1)] * 4, "pause_mora": None},
            ],
            "prePhonemeLength": 0.0, "postPhonemeLength": 0.0,
        }
        times = chunk_start_times(["ああ、", "いい", "うう"], query=query, actual_sec=1.6, count_moras=len)
        for got, want in zip(times, [0.0, 1.2, 1.4]):
            self.assertAlmostEqual(got, want)

    def test_scaled_to_actual_length(self) -> None:
        query = {"accent_phrases": [{"moras": [_mora(0.1)] * 4, "pause_mora": None}]}
        times = chunk_start_times(["ああ", "いい"], query=query, actual_sec=0.8, count_moras=len)
        self.assertAlmostEqual(times[1], 0.4)

    def test_falls_back_to_proportion(self) -> None:
        query = {"accent_phrases": [{"moras": [_mora(0.1)] * 4, "pause_mora": None}]}
        times = chunk_start_times(["ああ、", "いい"], query=query, actual_sec=0.4, count_moras=len)
        self.assertAlmostEqual(times[1], 0.2)
        self.assertEqual(chunk_start_times(["ああ", "いい"], query=None, actual_sec=2.0, count_moras=len), [0.0, 1.0])

    def test_ass_time_switches_on_exact_frame(self) -> None:
        for frame in range(4000):
            h, m, s = frame_to_ass_ts(frame, 30).split(":")
            sec = int(h) * 3600 + int(m) * 60 + float(s)
            self.assertLessEqual(sec, frame / 30 + 1e-9)
            self.assertGreater(sec, (frame - 1) / 30)

    def test_color(self) -> None:
        self.assertEqual(hex_to_ass_bgr("#80D8FF"), "&H00FFD880")


if __name__ == "__main__":
    unittest.main()
