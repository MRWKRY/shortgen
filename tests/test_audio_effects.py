"""ロボット音声加工エフェクト（ON/OFF 切替・WAV 形式保持・キャッシュ分離）のテスト。"""

from __future__ import annotations

import io
import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from shortgen.audio.effects import apply_audio_effect
from shortgen.audio.mock_tts import MockVoicevoxClient
from shortgen.audio.voicevox import compute_synthesis_cache_key


def _make_sine_wav(freq: float = 220.0, duration_sec: float = 1.0, rate: int = 24000) -> bytes:
    n = int(round(duration_sec * rate))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        frames = bytearray()
        for i in range(n):
            val = int(0.4 * math.sin(2.0 * math.pi * freq * (i / rate)) * 32767)
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


class TestAudioEffects(unittest.TestCase):
    def test_robot_effect_toggle_on_and_off(self) -> None:
        dry_wav = _make_sine_wav()

        # OFF または None のときは無変更
        self.assertEqual(apply_audio_effect(dry_wav, None), dry_wav)
        self.assertEqual(apply_audio_effect(dry_wav, {"enabled": False, "preset": "robot"}), dry_wav)

        # ON のときは波形が加工され、チャンネル数・サンプルレート・フレーム数は維持される
        eff_cfg = {
            "enabled": True,
            "preset": "robot",
            "ring_mod_hz": 62.0,
            "comb_delay_ms": 8.5,
            "comb_feedback": 0.42,
            "wet_mix": 0.55,
            "highpass_hz": 280.0,
            "lowpass_hz": 3600.0,
        }
        wet_wav = apply_audio_effect(dry_wav, eff_cfg)
        self.assertNotEqual(wet_wav, dry_wav)

        with wave.open(io.BytesIO(dry_wav), "rb") as wd, wave.open(io.BytesIO(wet_wav), "rb") as ww:
            self.assertEqual(wd.getnchannels(), ww.getnchannels())
            self.assertEqual(wd.getsampwidth(), ww.getsampwidth())
            self.assertEqual(wd.getframerate(), ww.getframerate())
            self.assertEqual(wd.getnframes(), ww.getnframes())

    def test_cache_key_changes_when_effect_toggled(self) -> None:
        key_off = compute_synthesis_cache_key(
            reading_text="判定完了。エスクラスロボットです",
            speaker_name="玄野武宏",
            style_name="ノーマル",
            voice_params={"pitchScale": -0.04},
            audio_effect={"enabled": False},
        )
        key_on = compute_synthesis_cache_key(
            reading_text="判定完了。エスクラスロボットです",
            speaker_name="玄野武宏",
            style_name="ノーマル",
            voice_params={"pitchScale": -0.04},
            audio_effect={"enabled": True, "preset": "robot"},
        )
        self.assertNotEqual(key_off, key_on)

        with tempfile.TemporaryDirectory() as tmp:
            client = MockVoicevoxClient()
            out_off = Path(tmp) / "off.wav"
            out_on = Path(tmp) / "on.wav"
            client.synthesize_cached(
                reading_text="判定完了",
                speaker_name="玄野武宏",
                style_name="ノーマル",
                voice_params={"pitchScale": -0.04},
                cache_dir=Path(tmp) / "cache",
                out_wav_path=out_off,
                audio_effect={"enabled": False},
            )
            client.synthesize_cached(
                reading_text="判定完了",
                speaker_name="玄野武宏",
                style_name="ノーマル",
                voice_params={"pitchScale": -0.04},
                cache_dir=Path(tmp) / "cache",
                out_wav_path=out_on,
                audio_effect={"enabled": True, "preset": "robot"},
            )
            self.assertNotEqual(out_off.read_bytes(), out_on.read_bytes())


if __name__ == "__main__":
    unittest.main()
