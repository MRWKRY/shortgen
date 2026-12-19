"""構図ソルバー: 「何を・画面のどこに・どの大きさで」からカメラの位置を逆算する。

Blender に依存しない純粋な計算だけを置く。座標は Blender と同じ（Z が上、人物の正面は -Y）。
画面座標は中心が 0、右端・上端が +1。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

Vec = tuple[float, float, float]

# 画面の高さに対する被写体の大きさ。(測る部位, 割合)
SHOT_SIZES: dict[str, tuple[str, float]] = {
    "extreme_closeup": ("head", 0.60),
    "closeup": ("head", 0.34),
    "bust": ("head", 0.20),
    "full": ("body", 0.70),
    "wide": ("body", 0.34),
}


def _add(a: Vec, b: Vec, k: float = 1.0) -> Vec:
    return (a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k)


def _dot(a: Vec, b: Vec) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a: Vec) -> Vec:
    n = math.sqrt(_dot(a, a))
    return (a[0] / n, a[1] / n, a[2] / n)


@dataclass(frozen=True)
class CameraPose:
    position: Vec
    forward: Vec
    right: Vec
    up: Vec
    fov_v_deg: float
    aspect: float  # 幅 / 高さ

    def project(self, p: Vec) -> tuple[float, float, float]:
        """(画面x, 画面y, 奥行き)。奥行きが正なら前方。"""
        d = _add(p, self.position, -1.0)
        depth = _dot(d, self.forward)
        z = max(depth, 1e-6)
        tan_v = math.tan(math.radians(self.fov_v_deg) / 2)
        return _dot(d, self.right) / (z * tan_v * self.aspect), _dot(d, self.up) / (z * tan_v), depth


@dataclass(frozen=True)
class Framing:
    pose: CameraPose
    size: float   # 測った部位が画面の高さに占める割合
    fits: bool    # must_see がすべて余白の内側にあるか


def _bounds(pose: CameraPose, pts: list[Vec]) -> tuple[float, float, float, float, float]:
    pr = [pose.project(p) for p in pts]
    return (
        min(p[0] for p in pr), max(p[0] for p in pr),
        min(p[1] for p in pr), max(p[1] for p in pr),
        min(p[2] for p in pr),
    )


def solve_framing(
    measure: list[Vec],
    size: float,
    *,
    must_see: list[Vec] | None = None,
    azimuth_deg: float = 0.0,
    elevation_deg: float = 0.0,
    anchor: tuple[float, float] = (0.0, 0.0),
    fov_v_deg: float = 45.0,
    aspect: float = 9 / 16,
    margin: float = 0.06,
) -> Framing:
    """measure の高さが画面の size になり、その中心が anchor に来るカメラを返す。

    must_see が画面に入りきらない場合は、入るまで後ろに下がる（見切れを許さない）。
    azimuth 0 は被写体の正面（-Y 側）、正の値でカメラが +X 側へ回る。elevation は正で見下ろし。
    """
    if not measure or not 0 < size:
        raise ValueError("測る部位の点と、正の大きさが必要です。")
    must = must_see or measure
    az, el = math.radians(azimuth_deg), math.radians(elevation_deg)
    back = (math.sin(az) * math.cos(el), -math.cos(az) * math.cos(el), math.sin(el))
    fwd: Vec = (-back[0], -back[1], -back[2])
    right = _unit(_cross(fwd, (0.0, 0.0, 1.0)))
    up = _cross(right, fwd)
    n = len(measure)
    center: Vec = tuple(sum(p[i] for p in measure) / n for i in range(3))  # type: ignore[assignment]
    tan_v = math.tan(math.radians(fov_v_deg) / 2)
    radius = max(math.dist(p, center) for p in measure) + 0.05

    def at(dist: float) -> CameraPose:
        pos = _add(center, back, dist)
        for _ in range(12):
            pose = CameraPose(pos, fwd, right, up, fov_v_deg, aspect)
            x0, x1, y0, y1, _z = _bounds(pose, measure)
            dx, dy = (x0 + x1) / 2 - anchor[0], (y0 + y1) / 2 - anchor[1]
            if abs(dx) + abs(dy) < 1e-5:
                break
            pos = _add(_add(pos, right, dx * dist * tan_v * aspect), up, dy * dist * tan_v)
        return CameraPose(pos, fwd, right, up, fov_v_deg, aspect)

    def measured(pose: CameraPose) -> float:
        _, _, y0, y1, z = _bounds(pose, measure)
        return (y1 - y0) / 2 if z > 0.05 else math.inf

    def fits(pose: CameraPose) -> bool:
        x0, x1, y0, y1, z = _bounds(pose, must)
        lim = 1 - 2 * margin
        return z > 0.05 and x0 >= -lim and x1 <= lim and y0 >= -lim and y1 <= lim

    lo, hi = radius * 1.02, radius * 2
    while measured(at(hi)) > size and hi < 1e5:
        hi *= 2
    for _ in range(50):
        mid = (lo + hi) / 2
        if measured(at(mid)) > size:
            lo = mid
        else:
            hi = mid
    dist = hi
    if not fits(at(dist)):
        far = dist
        while not fits(at(far)) and far < dist * 60:
            far *= 1.15
        near = dist
        if fits(at(far)):
            for _ in range(30):
                mid = (near + far) / 2
                if fits(at(mid)):
                    far = mid
                else:
                    near = mid
            dist = far
    pose = at(dist)
    return Framing(pose, measured(pose), fits(pose))
