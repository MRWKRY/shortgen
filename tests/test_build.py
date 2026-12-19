"""カット表から MP4 までの通しテスト。仮音声版は常に、実音声版は VOICEVOX 起動時だけ動く。"""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

from shortgen.audio.mixer import measure_lufs
from shortgen.audio.voicevox import VoicevoxClient, VoicevoxConnectionError
from shortgen.cli import main
from shortgen.config import AppConfig, get_project_root
from tests.test_voicevox import make_wav

SAMPLE = get_project_root() / "samples" / "appendix_a_cuttable.md"


class TestBuild(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "out"
        self.config = AppConfig.load()

    def _check_appendix_a(self, size: tuple[int, int]) -> dict:
        spec = json.loads((self.out / "scene_spec.json").read_text(encoding="utf-8"))
        self.assertEqual(len(spec["cuts"]), 28)
        self.assertFalse(spec["cuts"][0]["is_blackout"])
        subs = [s for c in spec["cuts"] for s in c["subtitles"]]
        self.assertEqual(len(subs), 35)
        self.assertTrue(all(s["audio_duration_sec"] > 0 for s in subs))

        # 字幕は途切れず、カットをまたがない
        for cut in spec["cuts"]:
            chunks = [ch for s in cut["subtitles"] for ch in s["chunks"]]
            for a, b in zip(chunks, chunks[1:]):
                self.assertEqual(a["end_frame"], b["start_frame"])
            for ch in chunks:
                self.assertGreater(ch["end_frame"], ch["start_frame"])
                self.assertLessEqual(ch["end_frame"], cut["start_frame"] + cut["frames"])

        info = json.loads(subprocess.run(
            [self.config.ffprobe_path, "-v", "error", "-count_packets", "-show_streams", "-of", "json",
             str(self.out / "final.mp4")], capture_output=True, text=True, check=True).stdout)
        video, audio = info["streams"]
        self.assertEqual((video["codec_name"], audio["codec_name"]), ("h264", "aac"))
        self.assertEqual((video["width"], video["height"], video["r_frame_rate"]), (*size, "30/1"))
        self.assertEqual(int(video["nb_read_packets"]), spec["total_frames"])
        self.assertLess(abs(float(video["duration"]) - float(audio["duration"])), 1 / 30)
        return spec

    def test_appendix_a_mock(self) -> None:
        self.assertEqual(main(["build", str(SAMPLE), "--out", str(self.out), "--mock-voice", "--preview"]), 0)
        self._check_appendix_a((540, 960))
        self.assertIn("仮音声で生成", (self.out / "report.md").read_text(encoding="utf-8"))
        self.assertTrue((self.out / "subtitle_sheet.png").exists())

    def test_appendix_a_live(self) -> None:
        try:
            VoicevoxClient(self.config.voicevox_url, 3.0).get_speakers()
        except VoicevoxConnectionError:
            self.skipTest("VOICEVOX が起動していないため実音声テストを飛ばします")
        self.assertEqual(main(["build", str(SAMPLE), "--out", str(self.out)]), 0)
        self._check_appendix_a((1080, 1920))
        lufs = measure_lufs(self.out / "audio" / "master.wav", self.config.require_ffmpeg())
        self.assertAlmostEqual(lufs, -14.0, delta=1.0)
        credits = (self.out / "credits.txt").read_text(encoding="utf-8")
        for name in ("青山龍星", "春日部つむぎ", "玄野武宏"):
            self.assertIn(f"VOICEVOX:{name}", credits)

    def test_user_audio_replaces_voice(self) -> None:
        self.out.mkdir(parents=True)
        (self.out / "kocho.wav").write_bytes(make_wav(1.75))
        table = self.out / "cuts.md"
        table.write_text(
            "| # | 秒 | 場所 | カメラ | 画面で起きること | 字幕 | 話者 | 音声 |\n|---|---|---|---|---|---|---|---|\n"
            "| 0 | 1 | B | 校長 | 止まる | 導入だよ／「ちょっと時間を」 | ナレーション／校長 | seg2=kocho.wav |\n",
            encoding="utf-8",
        )
        self.assertEqual(main(["build", str(table), "--out", str(self.out), "--mock-voice", "--no-video"]), 0)
        spec = json.loads((self.out / "scene_spec.json").read_text(encoding="utf-8"))
        sub = spec["cuts"][0]["subtitles"][1]
        self.assertEqual(sub["audio_source"], "user")
        self.assertAlmostEqual(sub["audio_duration_sec"], 1.75, places=2)
        with wave.open(str(self.out / "audio" / "master.wav")) as wf:
            self.assertEqual((wf.getnchannels(), wf.getframerate()), (2, 48000))
            self.assertEqual(wf.getnframes(), spec["total_frames"] * 1600)


if __name__ == "__main__":
    unittest.main()
