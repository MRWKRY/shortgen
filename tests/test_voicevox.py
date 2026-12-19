"""VOICEVOX 連携のテスト（通信は偽物に置き換える。旧版から移植＋辞書の重複防止）。"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import urllib.parse
import wave
from pathlib import Path
from unittest.mock import patch

from shortgen.audio.voicevox import VoicevoxClient, VoicevoxConnectionError, VoicevoxSpeakerNotFoundError


def make_wav(sec: float, rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\xe8\x03" * round(sec * rate))
    return buf.getvalue()


class FakeEngine:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.words: dict[str, dict] = {}

    def __call__(self, req, timeout=0):  # noqa: ANN001
        url = urllib.parse.urlparse(req.full_url)
        q = dict(urllib.parse.parse_qsl(url.query))
        self.calls.append(url.path)
        if url.path == "/speakers":
            body = [{"name": "青山龍星", "styles": [{"id": 999, "name": "ノーマル"}]}]
        elif url.path == "/audio_query":
            body = {"accent_phrases": [], "speedScale": 1.0}
        elif url.path == "/accent_phrases":
            body = [{"moras": [{}, {}]}, {"moras": [{}]}]
        elif url.path == "/user_dict":
            body = self.words
        elif url.path == "/user_dict_word":
            self.words[str(len(self.words))] = {"surface": q["surface"], "pronunciation": q["pronunciation"]}
            body = "id"
        elif url.path == "/synthesis":
            return io.BytesIO(make_wav(1.2))
        else:
            raise AssertionError(url.path)
        return io.BytesIO(json.dumps(body).encode())


class TestVoicevox(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = FakeEngine()
        p = patch("urllib.request.urlopen", side_effect=self.engine)
        p.start()
        self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.client = VoicevoxClient()

    def test_id_resolution_and_cache(self) -> None:
        def synth(name: str):
            return self.client.synthesize_cached(
                reading_text="エフからエー", speaker_name="青山龍星", style_name="ノーマル",
                voice_params={"speedScale": 1.1}, cache_dir=self.tmp / "cache", out_wav_path=self.tmp / name,
            )
        first, second = synth("1.wav"), synth("2.wav")
        self.assertEqual((first.style_id, first.cache_hit, second.cache_hit), (999, False, True))
        self.assertEqual(self.engine.calls.count("/synthesis"), 1)
        with self.assertRaises(VoicevoxSpeakerNotFoundError) as ctx:
            self.client.resolve_style_id("存在しない話者", "ノーマル")
        self.assertIn("青山龍星 / ノーマル", str(ctx.exception))

    def test_user_dict_is_not_registered_twice(self) -> None:
        words = [{"surface": "ロボ無し", "pronunciation": "ロボナシ"}]
        self.assertEqual(self.client.register_user_dict(words), 1)
        self.assertEqual(self.client.register_user_dict(words), 0)
        self.assertEqual(len(self.engine.words), 1)

    def test_mora_count_is_cached_on_disk(self) -> None:
        self.assertEqual(self.client.count_moras_cached("ロボット", self.tmp), 3)
        self.assertEqual(VoicevoxClient().count_moras_cached("ロボット", self.tmp), 3)
        self.assertEqual(self.engine.calls.count("/accent_phrases"), 1)


class TestUnreachable(unittest.TestCase):
    def test_clear_error(self) -> None:
        with self.assertRaises(VoicevoxConnectionError) as ctx:
            VoicevoxClient(base_url="http://127.0.0.1:59999", timeout_sec=0.5).get_speakers()
        self.assertIn("--mock-voice", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
