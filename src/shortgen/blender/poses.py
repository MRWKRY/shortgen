"""ポーズと手続き的な動き。肘・膝が無いので、肩・股・首・腰の回転だけで表す。

角度は度。関節の X 回転は負で前に振り出す。
"""

from __future__ import annotations

import math

from shortgen.blender.boxmodel import Puppet
from shortgen.direction.speech import SpeechFrame


def stand(p: Puppet, sway: float = 0.0) -> Puppet:
    for j in p.joints:
        p.rotate(j)
    p.rotate("arm_r", sway, 3)
    p.rotate("arm_l", -sway, -3)
    return p


def walk(p: Puppet, phase: float, swing: float = 32.0) -> Puppet:
    """phase は 0〜1 で1往復。"""
    s = math.sin(phase * 2 * math.pi)
    stand(p)
    p.rotate("leg_r", s * swing)
    p.rotate("leg_l", -s * swing)
    p.rotate("arm_r", -s * swing * 0.9, 3)
    p.rotate("arm_l", s * swing * 0.9, -3)
    # 脚を開いた分だけ腰が下がる（足が地面から浮かない）
    leg = abs(p.joints["leg_r"].parent.location.z) if "leg_r" in p.joints else 0.0
    p.root.location.z -= leg * (1 - math.cos(math.radians(abs(s) * swing)))
    return p


def look(p: Puppet, yaw: float = 0.0, pitch: float = 0.0) -> Puppet:
    """首を向ける。yaw は正で体の左、pitch は正でうつむく。"""
    p.rotate("head", pitch, 0, yaw)
    return p


def speak(p: Puppet, frame: SpeechFrame) -> Puppet:
    """しゃべる。口の形がある人形は口パク、無い人形はうなずきで表す。"""
    if p.has_mouth():
        p.express(frame.vowel, frame.open)
    else:
        p.joints["head"].rotation_euler.x += math.radians(frame.nod)
    return p


def wave(p: Puppet) -> Puppet:
    p.rotate("arm_l", -165, -18)
    return p
