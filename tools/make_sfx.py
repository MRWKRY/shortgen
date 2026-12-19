"""効果音をコードだけで合成する（外部素材なし）。 python tools/make_sfx.py → assets/sfx/*.wav"""

from __future__ import annotations

import math
import random
import struct
import wave
from collections.abc import Callable
from pathlib import Path

RATE = 48000
OUT = Path(__file__).resolve().parents[1] / "assets" / "sfx"
TAU = 2 * math.pi


def render(name: str, sec: float, fn: Callable[[float], float], peak: float = 0.7) -> None:
    n = int(sec * RATE)
    x = [fn(i / RATE) for i in range(n)]
    fade = int(0.008 * RATE)
    for i in range(fade):
        x[i] *= min(1.0, i / (fade / 8))
        x[n - 1 - i] *= i / fade
    g = peak / max(abs(v) for v in x)
    OUT.mkdir(parents=True, exist_ok=True)
    with wave.open(str(OUT / name), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(v * g * 32767)) for v in x))


def bell(t: float, f: float, decay: float) -> float:
    if t < 0:
        return 0.0
    return math.exp(-t * decay) * (math.sin(TAU * f * t) + 0.35 * math.sin(TAU * 2 * f * t) + 0.12 * math.sin(TAU * 3.01 * f * t))


def scan(t: float) -> float:
    """上下に往復するスキャン音。"""
    sweep = 620 * t - 260 / (TAU * 1.4) * (math.cos(TAU * 1.4 * t) - 1)
    env = min(1, t / 0.08) * min(1, max(0, 2.0 - t) / 0.3)
    return env * (0.6 * math.sin(TAU * sweep) + 0.25 * math.sin(TAU * 2.01 * sweep)) * (0.75 + 0.25 * math.sin(TAU * 18 * t))


def pop(t: float) -> float:
    phase = 420 * t + 480 * (1 - math.exp(-t * 30)) / 30
    return math.exp(-t * 22) * math.sin(TAU * phase) + 0.5 * bell(t - 0.03, 1320, 16)


def confirm(t: float) -> float:
    return bell(t, 880, 9) + bell(t - 0.10, 1174.7, 8) + bell(t - 0.20, 1760, 6)


def sparkle(t: float) -> float:
    return sum(bell(t - i * 0.055, f, 9) for i, f in enumerate((1568, 1976, 2349, 2637, 3136)))


_noise = random.Random(4)
_lp = [0.0]


def step(t: float) -> float:
    """大きなロボットの足音。"""
    _lp[0] += 0.10 * (_noise.uniform(-1, 1) - _lp[0])
    return math.exp(-t * 20) * (math.sin(TAU * (48 * t + 3.2 * (1 - math.exp(-t * 28)))) + 1.6 * _lp[0]) + 0.10 * bell(t, 310, 30)


if __name__ == "__main__":
    render("sci_fi_scan.wav", 2.0, scan, 0.5)
    render("ui_pop.wav", 0.35, pop)
    render("register.wav", 1.0, confirm, 0.55)
    render("sparkle.wav", 0.9, sparkle, 0.45)
    render("robot_step.wav", 0.35, step)
    print("効果音を書き出しました:", OUT)
