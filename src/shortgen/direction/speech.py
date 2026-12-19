"""セリフの音（モーラ）から、口の形とうなずきをコマ単位で求める。

口の形がある人形は口パク、無い人形はうなずきで「しゃべっている」ことを表す。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from shortgen.subtitles.timing import mora_sections

_NOD_DEG = 5.0


@dataclass(frozen=True)
class SpeechFrame:
    vowel: str | None = None  # a i u e o。閉じているときは None
    open: float = 0.0         # 口の開き 0〜1
    nod: float = 0.0          # うなずき（度、正でうつむく）


def _openness(progress: float) -> float:
    """1モーラの中での開き具合。終わりに少し閉じるので、同じ母音が続いても口が動く。"""
    if progress < 0.25:
        return 0.55 + 0.45 * progress / 0.25
    return 1.0 if progress < 0.65 else 1.0 - 0.65 * (progress - 0.65) / 0.35


def speech_frames(query: dict[str, Any], actual_sec: float, fps: float) -> list[SpeechFrame]:
    """音声の先頭を 0 コマ目とした、コマごとの口とうなずき。"""
    moras = [m for sec in mora_sections(query, actual_sec) for m in sec]
    out = []
    i = 0
    for f in range(math.ceil(actual_sec * fps)):
        t = (f + 0.5) / fps
        while i < len(moras) and moras[i].end <= t:
            i += 1
        if i >= len(moras) or t < moras[i].start:
            out.append(SpeechFrame())  # 間は口を閉じる
            continue
        m = moras[i]
        p = (t - m.start) / max(m.end - m.start, 1e-6)
        # 細かすぎると震えて見えるため、うなずきは2モーラで1往復
        nod = _NOD_DEG * math.sin(math.pi * (i % 2 + p) / 2) ** 2
        if m.vowel.lower() not in "aiueo" or not m.vowel:
            out.append(SpeechFrame(nod=nod))  # ん・っ
        else:
            weak = 0.5 if m.vowel.isupper() else 1.0  # 大文字は声にならない母音
            out.append(SpeechFrame(m.vowel.lower(), weak * _openness(p), nod))
    return out
