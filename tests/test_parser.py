"""カット表パーサのユニットテスト。"""

from __future__ import annotations

import unittest

from shortgen.config import get_project_root
from shortgen.cuttable.parser import parse_cuttable_file, parse_cuttable_markdown


class TestCuttableParser(unittest.TestCase):
    def test_parse_appendix_a_all_29_cuts(self) -> None:
        root = get_project_root()
        parsed = parse_cuttable_file(root / "samples" / "appendix_a_cuttable.md")
        self.assertEqual(len(parsed.cuts), 29)
        self.assertEqual(parsed.cuts[0].cut_id, 0)
        self.assertEqual(parsed.cuts[-1].cut_id, 28)
        self.assertEqual(parsed.locations["A"], "町の大通り")
        self.assertEqual(parsed.locations["B"], "学校のスタジアム")
        self.assertEqual(parsed.locations["C"], "巨大ドーム内の闘技場")

        # カット0・25・27・28 の無字幕確認
        self.assertEqual(parsed.cuts[0].subtitle_segments, [])
        self.assertEqual(parsed.cuts[25].subtitle_segments, [])
        self.assertEqual(parsed.cuts[27].subtitle_segments, [])
        self.assertEqual(parsed.cuts[28].subtitle_segments, [])

        # カット5: 3セグメントすべてナレーション
        cut5 = parsed.cuts[5]
        self.assertEqual(len(cut5.subtitle_segments), 3)
        self.assertTrue(all(not s.is_dialogue for s in cut5.subtitle_segments))

        # カット12: 1セグメント目が地の文、2セグメント目がセリフ
        cut12 = parsed.cuts[12]
        self.assertEqual(len(cut12.subtitle_segments), 2)
        self.assertFalse(cut12.subtitle_segments[0].is_dialogue)
        self.assertTrue(cut12.subtitle_segments[1].is_dialogue)

        # カット15: 複数 SFX のインライン抽出
        cut15 = parsed.cuts[15]
        self.assertEqual([s.name for s in cut15.sfx_directives], ["ゴンッ", "ガンッ", "ゴッ"])

    def test_parse_optional_columns(self) -> None:
        md = """
| # | 秒 | 場所 | カメラ | 画面で起きること | 字幕 | 話者 | SFX | BGM | モーション | 音声 |
|---|---|---|---|---|---|---|---|---|---|---|
| 0 | 4.0 | B | 校長の顔のアップ | 校長が止まる | 導入／「待て」 | ナレーション／校長 | sfx/hit.wav @0.4s vol=-3dB | climax | 主人公=walk_01.vmd@10-90 x1.2 loop | seg2=voice/kocho_01.wav |
"""
        parsed = parse_cuttable_markdown(md)
        self.assertEqual(len(parsed.cuts), 1)
        c = parsed.cuts[0]
        self.assertEqual(c.subtitle_segments[0].speaker_col_value, "ナレーション")
        self.assertEqual(c.subtitle_segments[1].speaker_col_value, "校長")
        self.assertEqual(c.subtitle_segments[1].voice_override_path, "voice/kocho_01.wav")
        self.assertEqual(c.sfx_directives[0].file, "sfx/hit.wav")
        self.assertAlmostEqual(c.sfx_directives[0].at_sec or 0.0, 0.4)
        self.assertAlmostEqual(c.sfx_directives[0].volume_db or 0.0, -3.0)
        self.assertEqual(c.motion_directives[0].actor_name, "主人公")
        self.assertEqual(c.motion_directives[0].clip, "walk_01.vmd")
        self.assertEqual(c.motion_directives[0].start_frame, 10)
        self.assertEqual(c.motion_directives[0].end_frame, 90)
        self.assertAlmostEqual(c.motion_directives[0].speed, 1.2)
        self.assertTrue(c.motion_directives[0].loop)


if __name__ == "__main__":
    unittest.main()
