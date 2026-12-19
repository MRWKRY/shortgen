"""VOICEVOX ENGINE 未起動時や自動テスト用の決定的モック TTS。

`VoicevoxClient` と同じ公開インタフェース（`get_speakers`, `resolve_style_id`,
`synthesize_cached`）を持ち、日本語テキスト長に応じた現実的な尺の WAV と
`accent_phrases`（mora 情報）付き `.query.json` を生成する。
"""

from __future__ import annotations

import io
import math
import re
import struct
import wave
from typing import Any

from shortgen.audio.voicevox import VoicevoxClient

_MOCK_SPEAKERS: list[dict[str, Any]] = [
    {"name": "青山龍星", "speaker_uuid": "mock-aoyama", "styles": [{"id": 13, "name": "ノーマル"}]},
    {"name": "白上虎太郎", "speaker_uuid": "mock-shirakami", "styles": [{"id": 11, "name": "ふつう"}]},
    {"name": "春日部つむぎ", "speaker_uuid": "mock-tsumugi", "styles": [{"id": 8, "name": "ノーマル"}]},
    {"name": "玄野武宏", "speaker_uuid": "mock-kurono", "styles": [{"id": 39, "name": "ノーマル"}]},
    {"name": "四国めたん", "speaker_uuid": "mock-metan", "styles": [{"id": 0, "name": "ツンツン"}, {"id": 2, "name": "ノーマル"}]},
    {"name": "ずんだもん", "speaker_uuid": "mock-zundamon", "styles": [{"id": 3, "name": "ノーマル"}]},
]

_SPEAKER_FREQ_HZ: dict[int, float] = {
    13: 135.0,  # 青山龍星（落ち着いた低音）
    11: 210.0,  # 白上虎太郎
    39: 175.0,  # 玄野武宏
    8: 295.0,   # 春日部つむぎ（高音）
    0: 270.0,   # 四国めたん
    2: 260.0,
    3: 310.0,
}


def _spoken_chars(text: str) -> list[str]:
    return [ch for ch in text if not ch.isspace() and ch not in "「」『』（）()、。！？!?…―・"]


def _mora(text: str, vowel: str, length: float) -> dict[str, Any]:
    # pitch 0 にして、本物だけにある語尾上げの延長が計算に入らないようにする
    return {
        "text": text, "consonant": None, "consonant_length": None,
        "vowel": vowel, "vowel_length": length, "pitch": 0.0,
    }


def _estimate_vowel(ch: str) -> str:
    if ch in "あかさたなはまやらわがざだばぱぁゃアカサタナハマヤラワガザダバパァャ":
        return "a"
    if ch in "いきしちにひみりぎじぢびぴぃイキシチニヒミリギジヂビピィ":
        return "i"
    if ch in "うくすつぬふむゆるぐずづぶぷぅゅウクスツヌフムユルグズヅブプゥュ":
        return "u"
    if ch in "えけせてねへめれげぜでべぺぇエケセテネヘメレゲゼデベペェ":
        return "e"
    if ch in "おこそとのほもよろをごぞどぼぽぉょオコソトノホモヨロヲゴゾドボポォョ":
        return "o"
    return "a"


class MockVoicevoxClient(VoicevoxClient):
    """ローカルで決定的 WAV + mora クエリを生成するモック VOICEVOX クライアント。"""

    engine_tag = "mock_tts"

    def __init__(self, speakers: list[dict[str, Any]] | None = None) -> None:
        super().__init__(base_url="mock://voicevox", timeout_sec=1.0)
        self._speakers_cache = speakers if speakers is not None else list(_MOCK_SPEAKERS)
        self._registered_words: list[dict[str, Any]] = []

    def get_speakers(self, *, force_refresh: bool = False) -> list[dict[str, Any]]:
        assert self._speakers_cache is not None
        return self._speakers_cache

    def register_user_dict(self, words: list[dict[str, Any]]) -> int:
        self._registered_words.extend(words)
        return len(words)

    def count_moras(self, text: str) -> int:
        return len(_spoken_chars(text))

    def audio_query(self, text: str, style_id: int) -> dict[str, Any]:
        """1文字=1モーラとみなし、句読点には本物と同じく pause_mora を入れる。"""
        phrases: list[dict[str, Any]] = []
        for part in re.findall(r"[^、。！？!?…]+[、。！？!?…]*", text):
            chars = _spoken_chars(part)
            if not chars:
                continue
            phrases.append({
                "moras": [_mora(ch, _estimate_vowel(ch), 0.145) for ch in chars],
                "accent": 1,
                "pause_mora": _mora("、", "pau", 0.3),
                "is_interrogative": part[-1] in "？?",
            })
        if phrases:
            phrases[-1]["pause_mora"] = None
        else:
            phrases = [{"moras": [_mora("あ", "a", 0.4)], "accent": 1, "pause_mora": None, "is_interrogative": False}]
        return {
            "accent_phrases": phrases,
            "speedScale": 1.0,
            "pitchScale": 0.0,
            "intonationScale": 1.0,
            "volumeScale": 1.0,
            "prePhonemeLength": 0.08,
            "postPhonemeLength": 0.08,
            "outputSamplingRate": 24000,
            "outputStereo": False,
        }

    def synthesis(self, query_data: dict[str, Any], style_id: int) -> bytes:
        speed = max(0.3, float(query_data.get("speedScale", 1.0)))
        pre = max(0.0, float(query_data.get("prePhonemeLength", 0.08)))
        post = max(0.0, float(query_data.get("postPhonemeLength", 0.08)))
        pauses = sum(
            float(ap["pause_mora"]["vowel_length"])
            for ap in query_data.get("accent_phrases", [])
            if ap.get("pause_mora")
        )
        mora_sum = sum(
            float(m.get("vowel_length", 0.14)) + float(m.get("consonant_length") or 0.0)
            for ap in query_data.get("accent_phrases", [])
            for m in ap.get("moras", [])
        )
        total_sec = max(0.6, pre + (mora_sum + pauses) / speed + post)

        sample_rate = int(query_data.get("outputSamplingRate", 24000))
        n_samples = max(1, int(round(total_sec * sample_rate)))
        base_freq = _SPEAKER_FREQ_HZ.get(style_id, 220.0)
        pitch_shift = float(query_data.get("pitchScale", 0.0))
        freq = base_freq * (2.0 ** (pitch_shift * 2.0))
        vol = min(1.5, max(0.1, float(query_data.get("volumeScale", 1.0))))

        fade_samples = min(int(0.03 * sample_rate), n_samples // 4)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            frames = bytearray()
            for i in range(n_samples):
                t = i / sample_rate
                env = 1.0
                if i < fade_samples and fade_samples > 0:
                    env = i / fade_samples
                elif i > n_samples - fade_samples and fade_samples > 0:
                    env = (n_samples - i) / fade_samples
                # 音素ごとの穏やかな振幅変調（モック波形の視認性向上）
                mod = 0.7 + 0.3 * math.sin(2.0 * math.pi * 5.0 * t)
                val = 0.25 * vol * env * mod * math.sin(2.0 * math.pi * freq * t)
                sample = max(-32767, min(32767, int(val * 32767)))
                frames.extend(struct.pack("<h", sample))
            wf.writeframes(bytes(frames))
        return buf.getvalue()
