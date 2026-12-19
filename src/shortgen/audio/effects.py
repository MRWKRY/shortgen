"""音声後処理 DSP エフェクト（ロボット音声加工など・設定で ON/OFF 可能）。"""

from __future__ import annotations

import io
import math
import struct
import wave
from typing import Any


def _process_channel_robot(
    samples: list[float],
    sample_rate: int,
    cfg: dict[str, Any],
) -> list[float]:
    """1 チャンネル分の float 波形（-1.0〜1.0）にロボット風加工を適用する。"""
    n = len(samples)
    if n == 0 or sample_rate <= 0:
        return samples

    highpass_hz = float(cfg.get("highpass_hz", 280.0))
    lowpass_hz = float(cfg.get("lowpass_hz", 3600.0))
    ring_hz = float(cfg.get("ring_mod_hz", 62.0))
    comb_ms = float(cfg.get("comb_delay_ms", 8.5))
    comb_fb = min(0.85, max(0.0, float(cfg.get("comb_feedback", 0.42))))
    wet_mix = min(1.0, max(0.0, float(cfg.get("wet_mix", 0.55))))

    dt = 1.0 / float(sample_rate)
    rc_hp = 1.0 / (2.0 * math.pi * max(20.0, highpass_hz))
    alpha_hp = rc_hp / (rc_hp + dt)
    rc_lp = 1.0 / (2.0 * math.pi * max(200.0, lowpass_hz))
    alpha_lp = dt / (rc_lp + dt)

    delay_samples = max(1, int(round((comb_ms / 1000.0) * sample_rate)))
    comb_buf = [0.0] * delay_samples
    comb_idx = 0

    hp_prev_in = 0.0
    hp_prev_out = 0.0
    lp_prev_out = 0.0

    out = [0.0] * n
    for i, dry in enumerate(samples):
        # 1) 電話/スピーカー風バンド制限
        hp_out = alpha_hp * (hp_prev_out + dry - hp_prev_in)
        hp_prev_in = dry
        hp_prev_out = hp_out
        lp_out = lp_prev_out + alpha_lp * (hp_out - lp_prev_out)
        lp_prev_out = lp_out

        # 2) 明瞭度を保ったリングモジュレーション（0.45 + 0.55*sin）
        mod = 0.45 + 0.55 * math.sin(2.0 * math.pi * ring_hz * (i * dt))
        ring_out = lp_out * mod

        # 3) 短いコムフィルタで金属的な共振を付与
        delayed = comb_buf[comb_idx]
        comb_val = ring_out + comb_fb * delayed
        comb_buf[comb_idx] = comb_val
        comb_idx = (comb_idx + 1) % delay_samples

        # 4) ドライ・ウェット混合 + ソフトリミッタ
        mixed = (1.0 - wet_mix) * dry + wet_mix * comb_val
        if abs(mixed) > 0.92:
            mixed = math.copysign(0.92 * math.tanh(abs(mixed) / 0.92), mixed)
        out[i] = max(-1.0, min(1.0, mixed))

    return out


def apply_audio_effect(wav_bytes: bytes, effect_cfg: dict[str, Any] | None) -> bytes:
    """`effect_cfg` が有効 (`enabled: true`) な場合に WAV バイト列へ加工を適用する。

    無効または未設定時は入力バイト列を無変更でそのまま返す。
    """
    if not effect_cfg or not bool(effect_cfg.get("enabled", False)):
        return wav_bytes

    preset = str(effect_cfg.get("preset", "robot")).lower()
    if preset in ("none", "off", ""):
        return wav_bytes
    if preset != "robot":
        raise ValueError(f"未対応の音声エフェクトプリセットです: {preset!r}")

    with wave.open(io.BytesIO(wav_bytes), "rb") as rf:
        nch = rf.getnchannels()
        sampwidth = rf.getsampwidth()
        rate = rf.getframerate()
        nframes = rf.getnframes()
        raw = rf.readframes(nframes)

    if sampwidth != 2:
        raise ValueError(f"16bit PCM WAV のみ音声エフェクトに対応しています (sampwidth={sampwidth})")

    total_shorts = len(raw) // 2
    pcm = struct.unpack(f"<{total_shorts}h", raw)

    channels: list[list[float]] = []
    for ch in range(nch):
        ch_samples = [pcm[i] / 32768.0 for i in range(ch, total_shorts, nch)]
        channels.append(_process_channel_robot(ch_samples, rate, effect_cfg))

    interleaved = bytearray(total_shorts * 2)
    pos = 0
    for frame_idx in range(len(channels[0])):
        for ch in range(nch):
            val = max(-32767, min(32767, int(round(channels[ch][frame_idx] * 32767.0))))
            struct.pack_into("<h", interleaved, pos, val)
            pos += 2

    out_buf = io.BytesIO()
    with wave.open(out_buf, "wb") as wf:
        wf.setnchannels(nch)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(bytes(interleaved))
    return out_buf.getvalue()
