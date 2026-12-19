"""VOICEVOX のモーラ（音の最小単位）情報から、塊ごとの切り替え時刻を求める。"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

# VOICEVOX が間（ま）を入れる記号。句読点の間は元の文と音声を対応づける目印になる
_PAUSE_RE = re.compile(r"[、。，．！？!?…―「」『』\s]+")
# 疑問文の語尾上げで VOICEVOX が末尾に足す音の長さ（クエリの値には含まれない）
_UPSPEAK_SEC = 0.15


@dataclass(frozen=True)
class Mora:
    text: str
    vowel: str
    start: float
    end: float


def mora_sections(query: dict[str, Any], actual_sec: float) -> list[list[Mora]]:
    """モーラの開始・終了秒を、間（ま）で区切ったまとまりごとに返す。実際の音声長に合わせて補正する。"""
    sections: list[list[Mora]] = [[]]
    t = float(query.get("prePhonemeLength") or 0.0)
    for phrase in query.get("accent_phrases") or []:
        moras = phrase.get("moras") or []
        for i, m in enumerate(moras):
            length = float(m.get("consonant_length") or 0.0) + float(m.get("vowel_length") or 0.0)
            if phrase.get("is_interrogative") and i == len(moras) - 1 and float(m.get("pitch") or 0) > 0:
                length += _UPSPEAK_SEC
            sections[-1].append(Mora(str(m.get("text", "")), str(m.get("vowel", "")), t, t + length))
            t += length
        if phrase.get("pause_mora"):
            t += float(phrase["pause_mora"].get("vowel_length") or 0.0)
            sections.append([])
    t += float(query.get("postPhonemeLength") or 0.0)
    scale = actual_sec / t if t > 0 else 1.0
    return [
        [Mora(m.text, m.vowel, m.start * scale, m.end * scale) for m in sec] for sec in sections if sec
    ]


def chunk_start_times(
    chunk_sources: list[str],
    *,
    query: dict[str, Any] | None,
    actual_sec: float,
    count_moras: Callable[[str], int],
) -> list[float]:
    """各塊を話し始める秒（音声の先頭が 0）を返す。"""
    # 塊を間の記号で分け、それぞれが「何番目のまとまり」の「何モーラ目」から始まるかを調べる
    starts: list[tuple[int, int]] = []
    totals: list[int] = [0]
    for source in chunk_sources:
        first: tuple[int, int] | None = None
        pos = 0
        for m in [*_PAUSE_RE.finditer(source), None]:
            piece = source[pos:m.start()] if m else source[pos:]
            if piece:
                first = first or (len(totals) - 1, totals[-1])
                totals[-1] += count_moras(piece)
            if m:
                pos = m.end()
                # 「」だけでは間は入らない
                if m.group(0).strip("「」『』 ") and totals[-1] > 0:
                    totals.append(0)
        starts.append(first or (len(totals) - 1, totals[-1]))
    if totals[-1] == 0 and len(totals) > 1:
        totals.pop()

    sections = mora_sections(query, actual_sec) if query else []
    if len(sections) != len(totals):
        # 間の数が合わないときは全体を1つのまとまりとして比例配分する
        offsets = [sum(totals[:i]) for i in range(len(totals) + 1)]
        starts = [(0, offsets[min(s, len(totals))] + n) for s, n in starts]
        totals = [sum(totals)]
        sections = [[m for sec in sections for m in sec]]

    times: list[float] = []
    for i, (sec_idx, n) in enumerate(starts):
        if i == 0:
            times.append(0.0)
        elif sec_idx >= len(sections):
            times.append(actual_sec)
        elif not sections[sec_idx]:
            times.append(actual_sec * n / max(1, totals[sec_idx]))
        else:
            sec = sections[sec_idx]
            idx = round(n * len(sec) / max(1, totals[sec_idx]))
            times.append(sec[idx].start if idx < len(sec) else sec[-1].end)
    return times
