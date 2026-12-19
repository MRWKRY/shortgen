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
    # 足裏のいちばん低い角がちょうど地面に触れる高さへ、腰を動かす
    if "leg_r" in p.joints:
        p.root.location.z -= min(_foot_z(p, j, a) for j, a in (("leg_r", s * swing), ("leg_l", -s * swing)))
    return p


def _foot_z(p: Puppet, joint: str, angle: float) -> float:
    ob, a = p.joints[joint], math.radians(angle)
    hip = ob.parent.location.z + ob.location.z
    return hip + min(c[2] * math.cos(a) + c[1] * math.sin(a) for c in ob.bound_box)


def stride(p: Puppet, swing: float) -> float:
    """1往復で進む距離。これに歩く速さを合わせると足がすべらない。"""
    leg = p.joints["leg_r"].parent.location.z + p.joints["leg_r"].location.z if "leg_r" in p.joints else 0.7
    return 4 * leg * math.sin(math.radians(swing))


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


def sit(p: Puppet) -> Puppet:
    """高さ 0.45m の台に腰かける（root の高さは床のまま渡す）。"""
    stand(p)
    p.rotate("leg_r", -86, 0, -5)
    p.rotate("leg_l", -86, 0, 5)
    p.rotate("arm_r", -28, 4)
    p.rotate("arm_l", -28, -4)
    hip = p.joints["leg_r"].parent.location.z
    p.root.location.z += 0.45 + 0.11 - hip
    return p


def ground(p: Puppet, legs: dict[str, float]) -> None:
    """脚を曲げた分だけ腰を落とし、残った足を地面に付ける。"""
    if legs:
        p.root.location.z -= min(_foot_z(p, j, a) for j, a in legs.items())
    else:  # 両脚とも無ければ、腰が地面に付く
        leg = p.joints["leg_r"]
        p.root.location.z -= leg.parent.location.z
