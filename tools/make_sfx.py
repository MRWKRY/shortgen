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


def _hit(t: float, low: float, partials: tuple[float, ...], ring: float) -> float:
    """鈍い金属の打撃。低い衝撃＋ずれた倍音の響き＋一瞬の雑音。"""
    _lp[0] += 0.35 * (_noise.uniform(-1, 1) - _lp[0])
    thump = math.exp(-t * 16) * math.sin(TAU * (low * t + 2.6 * (1 - math.exp(-t * 35))))
    tone = sum(math.exp(-t * (ring + i * 2.2)) * math.sin(TAU * f * t) / (1 + 0.6 * i) for i, f in enumerate(partials))
    return 1.3 * thump + 0.42 * tone + 1.5 * math.exp(-t * 90) * _lp[0]


def punch(t: float) -> float:
    return _hit(t, 62, (196, 287, 431, 688, 1043), 5.0)


def kick(t: float) -> float:
    return _hit(t, 54, (164, 251, 372, 590, 905, 1310), 5.6)


def thud(t: float) -> float:
    return _hit(t, 70, (228, 341, 512), 11.0)


def breakdown(t: float) -> float:
    """手足が外れて落ちる音。"""
    return punch(t) * (t < 1.2) + (0.8 * thud(t - 0.42) if t > 0.42 else 0) + (0.5 * thud(t - 0.62) if t > 0.62 else 0)


def flash(t: float) -> float:
    """白フラッシュと同時の、きらびやかな爆発音。"""
    _lp[0] += 0.06 * (_noise.uniform(-1, 1) - _lp[0])
    boom = math.exp(-t * 3.2) * math.sin(TAU * (44 * t + 4 * (1 - math.exp(-t * 14))))
    chord = sum(bell(t - i * 0.02, f, 2.2) for i, f in enumerate((523.3, 784, 1046.5, 1568, 2093)))
    return 1.2 * boom + 3.0 * math.exp(-t * 4) * _lp[0] + 0.16 * chord


def _crowd(sec: float, rising: bool) -> Callable[[float], float]:
    """大勢の声: 高さの違う「おー」を重ね、息の雑音を混ぜる。"""
    r = random.Random(11)
    voices = [(r.uniform(130, 330), r.uniform(0, 0.22), r.uniform(4, 7), r.random() * TAU) for _ in range(26)]
    phases = [0.0] * len(voices)
    breath = [0.0]

    def fn(t: float) -> float:
        out = 0.0
        for i, (f, delay, vib, ph) in enumerate(voices):
            u = t - delay
            if u < 0:
                continue
            bend = (1 + 0.22 * math.sin(math.pi * min(1, u / 0.7))) if rising else 1 + 0.05 * math.sin(1.7 * t + ph)
            phases[i] += f * bend * (1 + 0.012 * math.sin(TAU * vib * t + ph)) / RATE
            p = TAU * phases[i]
            env = min(1, u / 0.12) * (math.exp(-max(0, u - 0.5) * 2.6) if rising else 0.75 + 0.25 * math.sin(TAU * 0.9 * t + ph))
            out += env * (math.sin(p) + 0.7 * math.sin(2 * p) + 0.5 * math.sin(3 * p) + 0.22 * math.sin(4 * p))
        breath[0] += 0.25 * (_noise.uniform(-1, 1) - breath[0])
        tail = min(1, t / 0.15) * (math.exp(-max(0, t - 0.4) * 2.4) if rising else min(1, max(0, sec - t) / 0.5))
        return out / len(voices) * (1 if rising else min(1, t / 0.2) * min(1, max(0, sec - t) / 0.5)) + 0.35 * tail * breath[0]

    return fn


def glint(t: float) -> float:
    """目が一瞬光る、高く鋭い音。"""
    return bell(t, 2793.8, 7) + 0.7 * bell(t - 0.03, 4186, 8) + 0.5 * bell(t - 0.06, 5587.7, 9)


if __name__ == "__main__":
    render("heavy_metal_hit_01.wav", 0.9, punch, 0.8)
    render("heavy_metal_kick_01.wav", 0.9, kick, 0.8)
    render("heavy_impact_03.wav", 0.5, thud, 0.75)
    render("breakdown.wav", 1.5, breakdown, 0.8)
    render("flash_boom.wav", 1.8, flash, 0.7)
    render("crowd_gasp.wav", 1.6, _crowd(1.6, True), 0.6)
    render("crowd_cheer.wav", 4.0, _crowd(4.0, False), 0.5)
    render("glint.wav", 0.8, glint, 0.5)
    render("sci_fi_scan.wav", 2.0, scan, 0.5)
    render("ui_pop.wav", 0.35, pop)
    render("register.wav", 1.0, confirm, 0.55)
    render("sparkle.wav", 0.9, sparkle, 0.45)
    render("robot_step.wav", 0.35, step)
    print("効果音を書き出しました:", OUT)
