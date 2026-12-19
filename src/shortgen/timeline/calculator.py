"""音声の実長から各カットの長さと音声の開始時刻を決める。

すべてコマ（1/fps 秒）単位の整数で積み上げるので、映像と音声は後半になってもずれない。
"""

from __future__ import annotations

import math
from typing import Any

from shortgen.config import AppConfig


def _ceil_frames(sec: float, fps: int) -> int:
    return math.ceil(sec * fps - 1e-6)


def compute_timeline(spec: dict[str, Any], config: AppConfig) -> dict[str, Any]:
    fps = int(spec["project"]["fps"])
    before = _ceil_frames(config.cut_margin_before_sec, fps)
    after = _ceil_frames(config.cut_margin_after_sec, fps)
    gap = _ceil_frames(config.segment_gap_sec, fps)

    cursor = 0
    for cut in spec["cuts"]:
        hint = max(1, round(float(cut["duration_hint"]) * fps))
        subs = cut["subtitles"]
        # 声の無い字幕（話者未割り当て）は文字数から読む時間を見積もる
        lengths = [
            _ceil_frames(s["audio_duration_sec"] or max(0.8, len(s["text"]) * 0.14), fps) for s in subs
        ]
        if subs:
            needed = before + sum(lengths) + gap * (len(subs) - 1) + after
            if config.tighten_to_audio and not cut["keep_hint_duration"]:
                total = max(needed, round(config.min_cut_duration_sec * fps))
            else:
                total = max(needed, hint)
        else:
            total = hint

        pos = cursor + before
        for sub, length in zip(subs, lengths):
            sub["start_frame"] = pos
            sub["end_frame"] = pos + length
            pos += length + gap

        cut["start_frame"] = cursor
        cut["frames"] = total
        cursor += total

    spec["total_frames"] = cursor
    spec["total_sec"] = round(cursor / fps, 4)
    if spec["total_sec"] > config.max_total_sec:
        spec["warnings"].append(
            f"合計 {spec['total_sec']:.1f} 秒が上限 {config.max_total_sec:.0f} 秒を超えています。"
        )
    return spec
