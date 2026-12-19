"""カットの長さと音声の開始時刻（コマ単位）のテスト。"""

from __future__ import annotations

import unittest

from shortgen.config import AppConfig
from shortgen.timeline.calculator import compute_timeline


def _cut(hint: float, *audio: float, keep: bool = False) -> dict:
    return {
        "cut_id": 0, "duration_hint": hint, "keep_hint_duration": keep,
        "subtitles": [{"text": "あいう", "audio_duration_sec": a} for a in audio],
    }


def _run(cuts: list[dict], **cfg) -> dict:
    return compute_timeline({"project": {"fps": 30}, "cuts": cuts, "warnings": []}, AppConfig(**cfg))


class TestTimeline(unittest.TestCase):
    def test_tighten_and_exceptions(self) -> None:
        spec = _run([
            _cut(1.5, keep=True),            # 暗転
            _cut(5.0, 1.8),                  # 音声に詰める: 0.1+1.8+0.1
            _cut(4.0, 0.5),                  # 最低 1.5 秒
            _cut(6.0, 2.0, keep=True),       # 秒数指定のある演出は表の秒数を守る
            _cut(2.0, 1.5, 2.0),             # 音声が長ければ伸びる（／の間は2コマ）
            _cut(4.5),                       # 字幕なし
        ])
        self.assertEqual([c["frames"] for c in spec["cuts"]], [45, 60, 45, 180, 3 + 45 + 2 + 60 + 3, 135])

    def test_no_gap_between_cuts_and_segments_in_order(self) -> None:
        spec = _run([_cut(3.0, 1.234, 0.777), _cut(2.0, 2.718)])
        pos = 0
        for cut in spec["cuts"]:
            self.assertEqual(cut["start_frame"], pos)
            pos += cut["frames"]
            for sub in cut["subtitles"]:
                self.assertGreaterEqual((sub["end_frame"] - sub["start_frame"]) / 30, sub["audio_duration_sec"] - 1e-6)
                self.assertLessEqual(sub["end_frame"], pos)
        self.assertEqual(spec["total_frames"], pos)

    def test_tighten_off_and_max_warning(self) -> None:
        spec = _run([_cut(5.0, 1.8)], tighten_to_audio=False, max_total_sec=3.0)
        self.assertEqual(spec["cuts"][0]["frames"], 150)
        self.assertEqual(len(spec["warnings"]), 1)


if __name__ == "__main__":
    unittest.main()
