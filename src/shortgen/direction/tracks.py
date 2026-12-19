"""動きの値をコマごとに取り出す計算（Blender 側からも使うので標準機能だけで書く）。"""

from __future__ import annotations

from typing import Any


def sample_track(points: list[list[float]], frame: float) -> float:
    """なめらかに加減速しながら値を補間する。"""
    if frame <= points[0][0]:
        return float(points[0][1])
    for (f0, v0), (f1, v1) in zip(points, points[1:]):
        if frame < f1:
            t = (frame - f0) / max(f1 - f0, 1e-6)
            return v0 + (v1 - v0) * t * t * (3 - 2 * t)
    return float(points[-1][1])


def sample_step(points: list[list[Any]], frame: float) -> tuple[Any, float]:
    """(今の値, 切り替わってからのコマ数)。最初の切り替え前は (None, 0)。"""
    value, since = None, 0.0
    for f, v in points:
        # 切り替えは効果音と同じコマ（四捨五入）で起こす
        if frame >= round(f):
            value, since = v, frame - round(f)
    return value, since
