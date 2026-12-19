"""演出プランのとおりに人形を動かし、カメラを計算する。"""

from __future__ import annotations

import math
import random
from typing import Any

import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector

from shortgen.blender import poses, robots, studio
from shortgen.blender.boxmodel import Puppet
from shortgen.blender.effects import Aura, Eyes, Scan, Smoke, Sparkle, Sparks, Veil, cash_mesh
from shortgen.blender.skins import build_actor
from shortgen.direction.framing import CameraPose, solve_framing
from shortgen.direction.tracks import sample_step, sample_track
from shortgen.direction.speech import SpeechFrame

HOP_SEC, HOP_HEIGHT = 0.38, 0.26
SOLVE_STEP = 3          # カメラの逆算は数コマおきに行い、間はなめらかにつなぐ
MIN_CAMERA_Z = 0.30
ANALYZER_NAMES = {"analyzer": "分析ロボ"}


class Pool:
    """人形をカットをまたいで使い回す。"""

    def __init__(self, characters: dict[str, Any], crowd: list[str]) -> None:
        self.characters, self.crowd = characters, crowd
        self.free: dict[str, list[Puppet]] = {}
        self.used: list[tuple[str, Puppet]] = []
        self.count = 0

    def get(self, a: dict[str, Any]) -> Puppet:
        if "robot" in a:
            key = f"robot:{a['robot']}"
        elif a["who"] == "モブ":
            key = f"mob:{a.get('mob', 0) % len(self.crowd)}"
        else:
            key = f"who:{a['who']}"
        stock = self.free.setdefault(key, [])
        p = stock.pop() if stock else self._build(key)
        self.used.append((key, p))
        p.show(True)
        return p

    def _build(self, key: str) -> Puppet:
        self.count += 1
        kind, what = key.split(":", 1)
        name = f"p{self.count}"
        if kind == "robot":
            if what == "analyzer":
                return robots.build_analyzer(name, ["READY"])
            p = robots.build_robot(name, what)
            robots.add_badge(p, what)
            return p
        if kind == "mob":
            return build_actor(name, self.crowd[int(what)])
        c = self.characters[what]
        return build_actor(name, c["skin"], scale=c["scale"])

    def release(self) -> None:
        for key, p in self.used:
            p.show(False)
            self.free[key].append(p)
        self.used = []


def expand_crowd(groups: Any) -> list[dict[str, Any]]:
    """ロボット連れの通行人の列を、1人ずつの出演者に展開する。"""
    out: list[dict[str, Any]] = []
    deck: list[str] = []
    for g in [groups] if isinstance(groups, dict) else groups or []:
        r = random.Random(g.get("seed", 1))
        for x, face, dx in g["lanes"]:
            y = g["y"][0] + r.uniform(0, g["gap"] * 0.5)
            while y < g["y"][1]:
                n, common = len(out), {"face": face, "walk": g["speed"]}
                out.append({
                    "id": f"crowd{n}", "who": "モブ", "mob": r.randrange(2), "at": [x, y], "phase": r.random(), **common,
                })
                if not deck:  # 山札から配って、同じロボットが固まらないようにする
                    deck = r.sample("FEDBFEDCFEDA", 12)
                rank = deck.pop()
                out.append({
                    "id": f"crowd{n + 1}", "robot": rank, "at": [x + dx, y + r.uniform(-0.3, 0.5)],
                    "phase": r.random(), **common,
                })
                y += g["gap"] * r.uniform(0.85, 1.2)
    return out


class Mark:
    """人形ではない、カメラの目印（建物や画面など）。"""

    def __init__(self, d: dict[str, Any]) -> None:
        (x0, y0, z0), (x1, y1, z1) = d["lo"], d["hi"]
        self.box = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
        self.face = d.get("face", 0.0)

    def root(self, frame: float) -> tuple[float, float, float, float]:
        c = np.array(self.box).mean(0)
        return float(c[0]), float(c[1]), float(c[2]), self.face

    def corners(self, part: str, frame: float) -> list[tuple[float, float, float]]:
        return self.box


class Actor:
    def __init__(
        self, a: dict[str, Any], puppet: Puppet, fps: float, talk: dict[int, SpeechFrame], seed: int, floor: Any = None
    ) -> None:
        self.a, self.p, self.fps, self.talk = a, puppet, fps, talk
        self.floor = floor if a.get("ground") else None  # 階段などの床の高さに合わせる
        self.keys = a.get("keys") or {}
        self.hover = a.get("robot") == "F"
        self.human = "who" in a
        self.seed = seed
        self.blink_at = 30 + seed * 37 % 70
        self.rest = {k: ob.location.copy() for k, ob in puppet.joints.items()}
        self.lunges: list[tuple[float, str, float, float, float]] = []  # (コマ, 部位, 角度, 前へ, 左へ)
        self.fallen: dict[str, tuple[float, Matrix]] = {}
        self.cash = None
        # 手足の振りに左右されない、基本姿勢の外接箱をカメラ計算に使う
        puppet.place(0, 0, 0, 0)
        (poses.sit if a.get("sit") else poses.stand)(puppet)
        bpy.context.view_layer.update()
        self.boxes = {"body": np.array(puppet.corners())}
        self.boxes["head"] = np.array(puppet.corners("head")) if "head" in puppet.joints else self.boxes["body"]
        top = self.boxes["head"].copy()
        top[:, 2] = np.where(top[:, 2] > top[:, 2].mean(), top[:, 2] + 0.95, top[:, 2])
        self.boxes["top"] = top
        if a.get("hold") == "cash":
            self.cash = bpy.data.objects.new("cash", cash_mesh())
            bpy.context.scene.collection.objects.link(self.cash)
            arm = puppet.joints["arm_r"]
            self.cash.parent = arm
            b = np.array(arm.bound_box)
            self.cash.location = (float(b[:, 0].mean()), float(b[:, 1].min()), float(b[:, 2].min()) + 0.05)
            self.cash.rotation_euler = (math.radians(180), 0, 0)

    def finish(self) -> None:
        if self.cash:
            bpy.data.objects.remove(self.cash, do_unlink=True)
        for k, ob in self.p.joints.items():
            ob.location = self.rest[k]
            ob.hide_render = ob.hide_viewport = False
        self.p.root.rotation_euler = (0, 0, 0)

    # ---- 殴る・壊れる（相手の位置が決まってから計算する） ----

    def prepare(self, actors: dict[str, Any]) -> None:
        for s in self.a.get("strikes") or []:
            f, joint = s["at"], self.p.joints[s["limb"]]
            other = actors[s["target"]]
            b = np.array(joint.bound_box)
            poses.stand(self.p.place(0, 0, 0, 0))
            bpy.context.view_layer.update()
            pivot = joint.matrix_world.translation
            length = -float(b[:, 2].min()) * 0.94
            x, y, z, face = self.root(f, False)
            tx, ty, tz, _ = other.root(f, False)
            target_h = tz - z + float(np.ptp(other.boxes["body"][:, 2])) * s["height"]
            c = min(0.97, max(-0.75, (pivot.z - target_h) / length))
            angle = math.acos(c)
            h = math.radians(face)
            dx, dy = tx - x, ty - y
            ahead, left = dx * math.sin(h) - dy * math.cos(h), dx * math.cos(h) + dy * math.sin(h)
            thick = float(b[:, 1].max() - b[:, 1].min()) / 2
            reach = length * math.sin(angle) + thick * abs(math.cos(angle))
            surface = 0.13 if other.human else float(np.ptp(other.boxes["body"][:, 1])) * 0.32
            self.lunges.append((f, s["limb"], -math.degrees(angle), ahead - surface - reach, left - pivot.x - float(b[:, 0].mean())))
        for s in self.a.get("breaks") or []:
            self.update(max(0, round(s["at"])))
            bpy.context.view_layer.update()
            self.fallen[s["limb"]] = (s["at"], self.p.joints[s["limb"]].matrix_world.copy())

    def _strike(self, frame: float) -> tuple[float, float, dict[str, float]]:
        """(前へ, 左へ, {部位: 角度})。命中のコマで、ちょうど相手の表面に届く。"""
        fwd = left = 0.0
        angles: dict[str, float] = {}
        for f, limb, hit, ahead, side in self.lunges:
            t = (frame - round(f)) / self.fps
            if not -0.34 < t < 0.42:
                continue
            back = 46.0 if limb.startswith("arm") else 34.0
            if t < -0.10:
                w, ang = 0.0, back * _ease((t + 0.34) / 0.24)
            elif t < 0:
                k = _ease((t + 0.10) / 0.10) ** 1.6
                w, ang = k, back + (hit - back) * k
            elif t < 0.10:
                w, ang = 1.0, hit
            else:
                w = 1 - _ease((t - 0.10) / 0.32)
                ang = hit * w
            fwd, left = fwd + ahead * w, left + side * w
            angles[limb] = ang
        return fwd, left, angles

    def _recoil(self, frame: float) -> float:
        """殴られた衝撃で、一瞬だけ後ろへ下がる。firm なら微動だにしない。"""
        out = 0.0
        for s in self.a.get("struck") or []:
            t = (frame - round(s["at"])) / self.fps
            if not s.get("firm") and 0 <= t < 0.4:
                out += math.sin(math.pi * min(1.0, t / 0.4) ** 0.5)
        return out

    def _dist(self, frame: float) -> float:
        d = self.a.get("walk", 0.0) * frame / self.fps
        return d + (sample_track(self.keys["move"], frame) if "move" in self.keys else 0.0)

    def root(self, frame: float, turned: bool = True) -> tuple[float, float, float, float]:
        face = self.a.get("face", 0)
        h = math.radians(face)
        s = self._dist(frame)
        left = sample_track(self.keys["side"], frame) if "side" in self.keys else 0.0
        x, y, *floor = self.a["at"]
        z = (floor[0] if floor else 0.0) + (sample_track(self.keys["z"], frame) if "z" in self.keys else 0.95 if self.hover else 0.0)
        if turned and "turn" in self.keys:
            face += sample_track(self.keys["turn"], frame)
        x, y = x + math.sin(h) * s + math.cos(h) * left, y - math.cos(h) * s + math.sin(h) * left
        return x, y, z + (self.floor(x, y) if self.floor else 0.0), face

    def corners(self, part: str, frame: float) -> list[tuple[float, float, float]]:
        x, y, z, face = self.root(frame)
        c, s = math.cos(math.radians(face)), math.sin(math.radians(face))
        b = self.boxes[part]
        if part == "body":  # 全関節の角をまとめて1つの箱にする
            lo, hi = b.min(0), b.max(0)
            b = [(i, j, k) for i in (lo[0], hi[0]) for j in (lo[1], hi[1]) for k in (lo[2], hi[2])]
        return [(float(x + c * p[0] - s * p[1]), float(y + s * p[0] + c * p[1]), float(z + p[2])) for p in b]

    def update(self, frame: int) -> None:
        p, t = self.p, frame / self.fps
        x, y, z, face = self.root(frame)
        fwd, left, angles = self._strike(frame)
        fwd -= 0.10 * self._recoil(frame)
        h = math.radians(face)
        x, y = x + math.sin(h) * fwd + math.cos(h) * left, y - math.cos(h) * fwd + math.sin(h) * left
        if self.hover:
            z += 0.05 * math.sin(2 * math.pi * (0.55 * t + self.seed * 0.37))
        flying = False
        for hop in self.a.get("hops") or []:
            u = (frame - hop) / self.fps / HOP_SEC
            if 0 <= u < 1:
                z += HOP_HEIGHT * 4 * u * (1 - u)
                flying = True
        for k, (at, _m) in self.fallen.items():
            p.joints[k].location = self.rest[k]
        p.place(x, y, z, face)
        speed = abs(self._dist(frame + 0.5) - self._dist(frame - 0.5)) * self.fps
        sway = 2.0 * math.sin(2 * math.pi * (0.3 * t + self.seed * 0.21))
        if self.a.get("sit"):
            poses.sit(p)
        elif speed > 0.02 and not self.hover and not flying and "leg_r" in p.joints:
            swing = 24.0 if "robot" in self.a else 32.0
            phase = self.a.get("phase", 0.0) + self._dist(frame) / poses.stride(p, swing)
            poses.walk(p, phase, swing * min(1.0, speed / 0.6))
        else:
            poses.stand(p, sway)
        if "cheer" in self.a:
            c = self.a["cheer"]
            beat = math.sin(2 * math.pi * (1.9 * t + c["phase"]))
            for arm, side in (("arm_r", 6), ("arm_l", -6)):
                if c["arms"] in ("both", arm[-1]):
                    p.rotate(arm, -150 + 20 * beat, side)
            if not self.a.get("sit"):
                p.root.location.z += 0.07 * max(0.0, beat)
        legs = {}
        for limb, side in (("arm_r", 3), ("arm_l", -3), ("leg_r", 0), ("leg_l", 0)):
            if limb in angles:
                p.rotate(limb, angles[limb], 0)
            elif limb in self.keys:
                p.rotate(limb, sample_track(self.keys[limb], frame), side)
                if limb.startswith("leg"):
                    legs[limb] = sample_track(self.keys[limb], frame)
        if legs and not self.keys.get("z"):  # 宙に浮いている人の脚は、地面に付けない
            lost = {k for k, (at, _m) in self.fallen.items() if frame >= at}
            poses.ground(p, {k: legs.get(k, 0.0) for k in ("leg_r", "leg_l") if k not in lost})
        if "head_yaw" in self.keys or "head_pitch" in self.keys:
            yaw, pitch = (
                sample_track(self.keys[k], frame) if k in self.keys else 0.0 for k in ("head_yaw", "head_pitch")
            )
            poses.look(p, yaw, pitch)
        if "lean" in self.keys or "roll" in self.keys or self.a.get("struck"):
            lean, roll = (sample_track(self.keys[k], frame) if k in self.keys else 0.0 for k in ("lean", "roll"))
            p.root.rotation_euler.x = math.radians(lean - 6 * self._recoil(frame))
            p.root.rotation_euler.y = math.radians(roll)
        if self.talk:
            poses.speak(p, self.talk.get(frame, SpeechFrame()))
        elif self.human:
            p.express(sample_step(self.a["mouth"], frame)[0] if "mouth" in self.a else None, 0.7)
        if self.human:
            p.blink(1.0 if not self.a.get("stare") and (frame + self.blink_at) % 95 < 4 else 0.0)
        for limb, (at, start) in self.fallen.items():
            if frame >= at:
                self._drop(limb, (frame - at) / self.fps, start, z)
        self._signs(frame)

    def _drop(self, limb: str, t: float, start: Matrix, floor: float) -> None:
        """外れた手足が落ちて、横倒しに転がる。"""
        ob = self.p.joints[limb]
        b = np.array(ob.bound_box)
        thick = float(b[:, 1].max() - b[:, 1].min()) / 2
        sign = -1 if limb.endswith("_r") else 1
        out = start.to_3x3() @ Vector((sign * 0.55, -0.45, 0))
        fall = min(t, 0.55)
        pos = start.translation + out * (1.5 * fall)
        z = start.translation.z - 4.9 * t * t
        rest = floor + thick
        if z < rest:
            hit = math.sqrt(max(0.0, start.translation.z - rest) / 4.9)
            z = rest + 0.16 * math.exp(-6 * (t - hit)) * abs(math.sin(9 * (t - hit)))
        pos.z = z
        flat = start.to_quaternion() @ Euler((math.radians(88), 0, math.radians(38 * sign))).to_quaternion()
        rot = start.to_quaternion().slerp(flat, _ease(t / 0.5))
        bpy.context.view_layer.update()
        ob.matrix_world = Matrix.LocRotScale(pos, rot, start.to_scale())

    def _signs(self, frame: int) -> None:
        if self.p.badges or "badge" in self.a:
            own = self.a.get("robot", "")
            text, pop = own, 1.0
            if "badge" in self.a:
                text, since = sample_step(self.a["badge"], frame)
                t = since / self.fps
                if frame > since:  # 途中で切り替わったときは弾んで出る
                    pop = min(1.0, 0.35 + t / 0.08) * (1 + 0.55 * math.exp(-8 * t) * math.cos(20 * t))
            self.p.repaint("chest", own if text == own else "")  # 鑑定前は胸のランクも空白
            if text and text not in self.p.badges:
                robots.add_badge(self.p, text)
            for label, ob in self.p.badges.items():
                ob.hide_render = ob.hide_viewport = label != text
            emphasis = sample_track(self.keys["emphasis"], frame) if "emphasis" in self.keys else 0.0
            robots.set_badge(self.p, emphasis, text or "", pop)
        if "screen" in self.a:
            self.p.repaint("screen", sample_step(self.a["screen"], frame)[0] or "")


def _ease(t: float) -> float:
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


class Cut:
    """1カット分の舞台。"""

    def __init__(
        self, d: dict[str, Any], pool: Pool, fps: float, talks: dict[str, dict[int, SpeechFrame]], stage: Any = None
    ) -> None:
        self.stage = stage
        self.d, self.fps, self.frames = d, fps, d["frames"]
        listed = [*(d.get("actors") or []), *expand_crowd(d.get("crowd"))]
        self.actors = {
            a["id"]: Actor(a, pool.get(a), fps, talks.get(a.get("who") or ANALYZER_NAMES.get(a["robot"], ""), {}), i,
                           stage.floor if stage else None)
            for i, a in enumerate(listed)
        }
        self.cast = list(self.actors.values())
        self.actors.update({k: Mark(m) for k, m in (d.get("marks") or {}).items()})
        for a in self.cast:
            a.prepare(self.actors)
        self.effects = []
        for i, e in enumerate(d.get("effects") or []):
            color = {"color": e["color"]} if "color" in e else {}
            make = {
                "scan": lambda: Scan(**color), "sparkle": lambda: Sparkle(i + 1, **color),
                "sparks": lambda: Sparks(i + 1, e.get("scale", 1.0)), "smoke": lambda: Smoke(i + 1),
                "aura": lambda: Aura(i + 1), "eyes": Eyes, "flash": lambda: Veil("#ffffff", 1.6),
            }[e["type"]]
            self.effects.append((e, make()))
        self.fade = Veil("#000000", 0.0) if "fade" in d else None
        lit = d.get("light")
        if lit is None:
            lit = sorted({k["subject"] for k in d["camera"] if k.get("part") in ("head", "top")})
        lit = [i for i in lit if isinstance(self.actors[i], Actor)]
        self.lights = [studio.FaceLight(self.actors[i].p, d.get("light_power", 1.0)) for i in lit]
        self.camera: list[tuple[CameraPose, float, float | None]] = []
        self.notes: list[str] = []

    def close(self) -> None:
        for _, fx in self.effects:
            fx.remove()
        if self.fade:
            self.fade.remove()
        for light in self.lights:
            light.remove()
        for a in self.cast:
            a.finish()

    def pose(self, frame: int) -> None:
        for a in self.cast:
            a.update(frame)
        bpy.context.view_layer.update()
        for e, fx in self.effects:
            t = (frame - round(e["at"])) / self.fps
            if isinstance(fx, Veil):
                continue  # カメラが決まってから（shoot）
            target = self.actors[e["target"]]
            if isinstance(fx, (Sparks, Smoke)):
                self._burst(e, fx, t, target, frame)
            elif isinstance(fx, Aura):
                x, y, z, _ = target.root(frame)
                fx.update(t, Vector((x, y, z)), target.p.height, Vector(self.camera[frame][0].position) if self.camera else None)
            elif isinstance(fx, Eyes):
                b = np.array(target.p.joints["head"].bound_box)
                w, z0 = float(np.ptp(b[:, 0])), float(b[:, 2].min())
                spots = [(s * w - w * 0.125, z0 + w * e["z"], s * w + w * 0.125, z0 + w * (e["z"] + 0.125)) for s in (-0.25, 0.25)]
                fx.update(0 <= t < e["sec"], target.p.joints["head"], spots, float(b[:, 1].min()) - e.get("out", 0.035))
            elif isinstance(fx, Scan):
                body = self.actors[e["source"]].p.joints["body"]
                lens = body.matrix_world @ Vector(robots.ANALYZER_LENS)
                fx.update(t, (e["until"] - frame) / self.fps, lens, target.corners("body", frame))
            else:
                c = np.array(target.corners("body", e["at"]))
                fx.update(t, Vector(c.mean(0)), float(np.ptp(c, axis=0)[:2].max()) / 2)

    def _burst(self, e: dict[str, Any], fx: Any, t: float, target: Actor, frame: int) -> None:
        """火花と煙の出どころを決める。limb があれば外れた手足の断面、無ければ殴られた面。"""
        if "limb" in e:
            joint = target.p.joints[e["limb"]]
            at = joint.parent.matrix_world @ target.rest[e["limb"]]
            away = (at - target.p.root.matrix_world.translation) * Vector((1, 1, 0))
        else:
            x, y, z, _ = target.root(e["at"], False)
            sx, sy, _z, _f = self.actors[e["source"]].root(e["at"], False)
            away = Vector((sx - x, sy - y, 0))
            depth = 0.16 if target.human else float(np.ptp(target.boxes["body"][:, 1])) * 0.36
            at = Vector((x, y, z + float(np.ptp(target.boxes["body"][:, 2])) * e["height"])) + away.normalized() * depth
        if isinstance(fx, Smoke):
            fx.update(t, at)
            return
        cam = self.camera[frame][0] if self.camera else None
        right, up = (Vector(cam.right), Vector(cam.up)) if cam else (Vector((1, 0, 0)), Vector((0, 0, 1)))
        front = None
        if cam and "limb" not in e:
            eye = Vector(cam.position) - at
            front = at + eye.normalized() * min(0.55, eye.length * 0.3)
        every = e.get("every")
        if every and t > 0:  # 断面からバチバチ出続ける火花
            t %= every
        fx.update(t, at, away.normalized() if away.length > 1e-4 else Vector((0, 0, 1)), right, up, front)

    # ---- カメラ ----

    def _solve(self, key: dict[str, Any], mix: dict[str, float], frame: float, turn: float, aspect: float) -> CameraPose:
        at = key.get("lock", frame)
        s = self.actors[key["subject"]]
        measure = s.corners(key.get("part", "body"), at)
        must = [*measure, *(c for i in key.get("also") or [] for c in self._also(i, at))]
        heading = s.root(at)[3]
        el = mix["elevation"]
        for _ in range(40):
            fr = solve_framing(
                measure, mix["size"], must_see=must, azimuth_deg=heading + mix["azimuth"] + turn, elevation_deg=el,
                anchor=(mix["ax"], mix["ay"]), fov_v_deg=mix["fov"], aspect=aspect,
            )
            if fr.pose.position[2] >= MIN_CAMERA_Z + self.d.get("floor", 0):
                break
            el += 1.0  # 地面にもぐるなら、少しずつ上から撮る
        return fr.pose

    def _also(self, name: str, at: float) -> list[tuple[float, float, float]]:
        who, _, part = name.partition(":")
        return self.actors[who].corners(part or "body", at)

    @staticmethod
    def _params(k: dict[str, Any]) -> dict[str, float]:
        ax, ay = k.get("anchor", (0.0, 0.0))
        return {
            "size": k["size"], "azimuth": k.get("azimuth", 0.0), "elevation": k.get("elevation", 0.0),
            "fov": k.get("fov", 42.0), "ax": ax, "ay": ay,
        }

    def _segment(self, frame: float) -> tuple[dict[str, Any], dict[str, Any], float]:
        keys = self.d["camera"]
        for a, b in zip(keys, keys[1:]):
            if b.get("cut"):
                if frame < round(b["at"]):  # ここで画面がパッと切り替わる
                    return a, a, 1.0
                continue
            if frame <= b["at"]:
                t = max(0.0, (frame - a["at"]) / (b["at"] - a["at"]))
                return a, b, t * t * (3 - 2 * t)
        return keys[-1], keys[-1], 1.0

    def _pose_at(self, frame: float, turn: float, aspect: float) -> CameraPose:
        a, b, w = self._segment(frame)
        pa, pb = self._params(a), self._params(b)
        same = (a["subject"], a.get("part")) == (b["subject"], b.get("part"))
        if same:  # 同じ相手なら、距離や向きそのものを補間して回り込む
            pa = pb = {k: pa[k] + (pb[k] - pa[k]) * w for k in pa}
        if w <= 0 or a is b:
            return self._solve(a, pa, frame, turn, aspect)
        if w >= 1 or (same and a.get("also") == b.get("also")):
            return self._solve(b, pb, frame, turn, aspect)
        x, y = self._solve(a, pa, frame, turn, aspect), self._solve(b, pb, frame, turn, aspect)
        pos = Vector(x.position).lerp(Vector(y.position), w)
        fwd = Vector(x.forward).lerp(Vector(y.forward), w)
        return _look(pos, fwd, x.fov_v_deg + (y.fov_v_deg - x.fov_v_deg) * w, aspect)

    def _check(self, frame: int, pose: CameraPose) -> tuple[bool, float]:
        """(必ず映すものが全部入っているか, 遮られずに見える割合)"""
        a, b, w = self._segment(frame)
        key = a if w < 0.5 else b
        self.pose(frame)
        at = key.get("lock", frame)
        who = [key["subject"], *(key.get("also") or [])]
        # 相手から別の相手へカメラを振る途中は、どちらも入っていなくてよい
        moving = a is not b and 0.02 < w < 0.98 and (a["subject"], a.get("also")) != (b["subject"], b.get("also"))
        if moving:
            return True, 1.0
        fits, seen = True, []
        for i in who:
            main = i == key["subject"]
            i, _, sub = i.partition(":")
            act = self.actors[i]
            part = key.get("part", "body") if main else sub or "body"
            pr = [pose.project(p) for p in act.corners(part, at)]
            fits = fits and all(d > 0.05 and max(abs(x), abs(y)) <= 0.97 for x, y, d in pr)
            if isinstance(act, Mark):  # 建物や画面: 手前の物に隠れていないか
                seen.append(studio.visibility(pose, studio.sample_points(act.box), set(), near=0.8))
                continue
            if key.get("hidden_ok"):  # 人垣が割れて見えてくる、などの演出
                continue
            now = act.corners("head" if part == "top" else part, frame)
            if "lock" in key and any(abs(v) > 1 for p in now for v in pose.project(p)[:2]):
                continue  # これから画面に入ってくる相手
            seen.append(studio.visibility(pose, studio.sample_points(now), act.p.objects))
        return fits, min(seen, default=1.0)

    def plan_camera(self, aspect: float) -> dict[str, Any]:
        last = self.frames - 1
        keys = {round(k["at"]) for k in self.d["camera"]}
        jumps = sorted(round(k["at"]) for k in self.d["camera"] if k.get("cut"))
        checks = sorted({0, last // 4, last // 2, last * 3 // 4, last, *keys, *(j - 1 for j in jumps)})
        best = None
        for turn in (0, 8, -8, 16, -16, 26, -26, 38, -38):
            res = {f: self._check(f, self._pose_at(f, turn, aspect)) for f in checks}
            worst = min(v for _, v in res.values())
            ok = all(o for o, _ in res.values())
            score = sum(o for o, _ in res.values()) * 10 + worst
            if best is None or score > best[0] + 0.05:
                best = (score, turn, res)
            if ok and worst >= 0.75:
                break
        _, turn, res = best
        # 必ず映すものを入れるために引きすぎて、主役が頼まれた大きさよりどれだけ小さくなったか
        shrink = 1.0
        for f in checks:
            a, b, w = self._segment(f)
            if a is b or (a["subject"], a.get("part")) == (b["subject"], b.get("part")):
                want = a["size"] + (b["size"] - a["size"]) * (1.0 if a is b else w)
                ys = [self._pose_at(f, turn, aspect).project(c)[1] for c in self.actors[a["subject"]].corners(a.get("part", "body"), a.get("lock", f))]
                shrink = min(shrink, (max(ys) - min(ys)) / 2 / want)
        bad = [f for f, (ok, vis) in res.items() if not ok or vis < 0.5]
        if bad and len(self.d["camera"]) > 1 and not jumps:
            # 満たせないときは動きをやめ、最後の構図に固定する（見切れを許さない）
            self.notes.append(f"カメラの動きを止めました（{bad} コマ目で条件を満たせない）")
            self.d["camera"] = [{**self.d["camera"][-1], "at": 0}]
            return self.plan_camera(aspect)
        if bad:
            self.notes.append(f"構図の条件を満たせません: {bad} コマ目")

        # 画面が切り替わる所をまたいで、なめらかにつながないようにする
        edges = [0, *jumps, self.frames]
        table = np.concatenate([self._smooth(a, b, keys, turn, aspect) for a, b in zip(edges, edges[1:]) if b > a])
        # 1コマごとの速さの変化（m）。大きいとガタついて見える
        jolt = float(np.abs(np.diff(table[:, :3], n=2, axis=0)).max()) if self.frames > 2 and not jumps else 0.0
        for f, r in enumerate(table):
            a, b, w = self._segment(f)
            pose = _look(Vector(r[:3]), Vector(r[3:6]), float(r[6]), aspect)
            focus = [
                float(np.mean([pose.project(c)[2] for c in self.actors[k["subject"]].corners(k.get("part", "body"), f)]))
                for k in (a, b)
            ]
            stops = [k.get("f_stop") for k in (a, b)]
            stop = math.exp(math.log(stops[0]) * (1 - w) + math.log(stops[1]) * w) if all(stops) else None
            self.camera.append((pose, focus[0] + (focus[1] - focus[0]) * w, stop))
        return {
            "cut": self.d["cut_id"], "turned": turn, "jolt": round(jolt, 4), "shrink": round(shrink, 2), "notes": self.notes,
            "checks": {f: {"fits": ok, "visible": round(v, 2)} for f, (ok, v) in res.items()},
        }

    def _smooth(self, first: int, stop: int, keys: set[int], turn: float, aspect: float) -> np.ndarray:
        marks = sorted({*range(first, stop, SOLVE_STEP), stop - 1, *(k for k in keys if first <= k < stop)})
        rows = np.array([[*p.position, *p.forward, p.fov_v_deg] for p in (self._pose_at(f, turn, aspect) for f in marks)])
        table = np.stack([np.interp(range(first, stop), marks, rows[:, i]) for i in range(7)], axis=1)
        n = min(6, stop - first - 1)
        if n < 1:
            return table
        kernel = np.exp(-0.5 * (np.arange(-n, n + 1) / 2.5) ** 2)
        padded = np.pad(table, ((n, n), (0, 0)), mode="reflect", reflect_type="odd")
        return np.stack([np.convolve(padded[:, i], kernel / kernel.sum(), "valid") for i in range(7)], axis=1)

    def _shaken(self, frame: int, pose: CameraPose) -> CameraPose:
        """命中の衝撃で画面を揺らす。"""
        x = y = 0.0
        for s in self.d.get("shakes") or []:
            t = (frame - round(s["at"])) / self.fps
            if 0 <= t < 0.45:
                a = 0.022 * s["power"] * math.exp(-8 * t) * math.radians(pose.fov_v_deg) / 0.7
                x += a * math.cos(2 * math.pi * 11 * t + s["at"])
                y += a * math.cos(2 * math.pi * 13 * t)
        if x == y == 0:
            return pose
        return _look(
            Vector(pose.position), Vector(pose.forward) + Vector(pose.right) * x + Vector(pose.up) * y, pose.fov_v_deg, pose.aspect
        )

    def shoot(self, frame: int) -> None:
        self.pose(frame)
        pose, focus, stop = self.camera[frame]
        studio.aim(self._shaken(frame, pose), focus, stop)
        for e, fx in self.effects:
            if isinstance(fx, Veil):
                t = (frame - round(e["at"])) / self.fps
                fx.update(e.get("power", 1.0) * max(0.0, 1 - t / e["sec"]) ** 1.5 if t >= 0 else 0.0)
        if self.fade:
            self.fade.update(sample_track(self.d["fade"], frame))
        if self.stage:
            for name, v in (self.d.get("panels") or {}).items():
                if isinstance(v, dict):  # 金額のカウントアップ
                    k = (frame / max(1, self.frames - 1)) ** 1.3
                    text = f"¥{round(v['from'] + (v['to'] - v['from']) * k):,}"
                    self.stage.panels[name](f"{v.get('head', '')}{text}")
                else:
                    self.stage.panels[name](sample_step(v, frame)[0] or "")
        for light in self.lights:
            light.update()
        studio.face_camera([ob for a in self.cast for ob in a.p.badges.values() if not ob.hide_render])


def _look(pos: Vector, fwd: Vector, fov: float, aspect: float) -> CameraPose:
    f = fwd.normalized()
    right = f.cross(Vector((0, 0, 1))).normalized()
    return CameraPose(tuple(pos), tuple(f), tuple(right), tuple(right.cross(f)), fov, aspect)
