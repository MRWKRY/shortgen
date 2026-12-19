"""演出プランのとおりに人形を動かし、カメラを計算する。"""

from __future__ import annotations

import math
import random
from typing import Any

import bpy
import numpy as np
from mathutils import Vector

from shortgen.blender import poses, robots, studio
from shortgen.blender.boxmodel import Puppet
from shortgen.blender.effects import Scan, Sparkle
from shortgen.blender.skins import build_actor
from shortgen.direction.framing import CameraPose, solve_framing
from shortgen.direction.tracks import sample_step, sample_track
from shortgen.direction.speech import SpeechFrame

HOP_SEC, HOP_HEIGHT = 0.38, 0.26
SOLVE_STEP = 3          # カメラの逆算は数コマおきに行い、間はなめらかにつなぐ
MIN_CAMERA_Z = 0.30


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


class Actor:
    def __init__(
        self, a: dict[str, Any], puppet: Puppet, fps: float, talk: dict[int, SpeechFrame], seed: int
    ) -> None:
        self.a, self.p, self.fps, self.talk = a, puppet, fps, talk
        self.keys = a.get("keys") or {}
        self.hover = a.get("robot") == "F"
        self.human = "who" in a
        self.seed = seed
        self.blink_at = 30 + seed * 37 % 70
        # 手足の振りに左右されない、姿勢ゼロの外接箱をカメラ計算に使う
        poses.stand(puppet.place(0, 0, 0, 0))
        bpy.context.view_layer.update()
        self.boxes = {"body": np.array(puppet.corners())}
        self.boxes["head"] = np.array(puppet.corners("head")) if "head" in puppet.joints else self.boxes["body"]

    def root(self, frame: float) -> tuple[float, float, float, float]:
        face = self.a.get("face", 0)
        h = math.radians(face)
        s = self.a.get("walk", 0.0) * frame / self.fps
        x, y = self.a["at"]
        z = sample_track(self.keys["z"], frame) if "z" in self.keys else (0.95 if self.hover else 0.0)
        if "turn" in self.keys:
            face += sample_track(self.keys["turn"], frame)
        return x + math.sin(h) * s, y - math.cos(h) * s, z, face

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
        if self.hover:
            z += 0.05 * math.sin(2 * math.pi * (0.55 * t + self.seed * 0.37))
        for h in self.a.get("hops") or []:
            u = (frame - h) / self.fps / HOP_SEC
            if 0 <= u < 1:
                z += HOP_HEIGHT * 4 * u * (1 - u)
        p.place(x, y, z, face)
        if self.a.get("walk") and not self.hover:
            swing = 24.0 if "robot" in self.a else 32.0
            poses.walk(p, self.a.get("phase", 0.0) + self.a["walk"] * t / poses.stride(p, swing), swing)
        else:
            poses.stand(p, 2.0 * math.sin(2 * math.pi * (0.3 * t + self.seed * 0.21)))
        for arm, side in (("arm_r", 3), ("arm_l", -3)):
            if arm in self.keys:
                p.rotate(arm, sample_track(self.keys[arm], frame), side)
        if "head_yaw" in self.keys or "head_pitch" in self.keys:
            yaw, pitch = (
                sample_track(self.keys[k], frame) if k in self.keys else 0.0 for k in ("head_yaw", "head_pitch")
            )
            poses.look(p, yaw, pitch)
        if self.human:
            if self.talk:
                poses.speak(p, self.talk.get(frame, SpeechFrame()))
            else:
                p.express(None)
            p.blink(1.0 if (frame + self.blink_at) % 95 < 4 else 0.0)
        self._signs(frame)

    def _signs(self, frame: int) -> None:
        if self.p.badges:
            own = self.a["robot"]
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


class Cut:
    """1カット分の舞台。"""

    def __init__(
        self, d: dict[str, Any], pool: Pool, fps: float, talks: dict[str, dict[int, SpeechFrame]]
    ) -> None:
        self.d, self.fps, self.frames = d, fps, d["frames"]
        listed = [*(d.get("actors") or []), *expand_crowd(d.get("crowd"))]
        self.actors = {
            a["id"]: Actor(a, pool.get(a), fps, talks.get(a.get("who", ""), {}), i) for i, a in enumerate(listed)
        }
        self.effects = []
        for i, e in enumerate(d.get("effects") or []):
            color = {"color": e["color"]} if "color" in e else {}
            self.effects.append((e, Scan(**color) if e["type"] == "scan" else Sparkle(i + 1, **color)))
        lit = d.get("light")
        if lit is None:
            lit = sorted({k["subject"] for k in d["camera"] if k.get("part") == "head"})
        self.lights = [studio.FaceLight(self.actors[i].p, d.get("light_power", 1.0)) for i in lit]
        self.camera: list[tuple[CameraPose, float, float | None]] = []
        self.notes: list[str] = []

    def close(self) -> None:
        for _, fx in self.effects:
            fx.remove()
        for light in self.lights:
            light.remove()

    def pose(self, frame: int) -> None:
        for a in self.actors.values():
            a.update(frame)
        bpy.context.view_layer.update()
        for e, fx in self.effects:
            t = (frame - round(e["at"])) / self.fps
            target = self.actors[e["target"]]
            if isinstance(fx, Scan):
                body = self.actors[e["source"]].p.joints["body"]
                lens = body.matrix_world @ Vector(robots.ANALYZER_LENS)
                fx.update(t, (e["until"] - frame) / self.fps, lens, target.corners("body", frame))
            else:
                c = np.array(target.corners("body", e["at"]))
                fx.update(t, Vector(c.mean(0)), float(np.ptp(c, axis=0)[:2].max()) / 2)

    # ---- カメラ ----

    def _solve(self, key: dict[str, Any], mix: dict[str, float], frame: float, turn: float, aspect: float) -> CameraPose:
        at = key.get("lock", frame)
        s = self.actors[key["subject"]]
        measure = s.corners(key.get("part", "body"), at)
        must = [*measure, *(c for i in key.get("also") or [] for c in self.actors[i].corners("body", at))]
        heading = s.root(at)[3]
        el = mix["elevation"]
        for _ in range(40):
            fr = solve_framing(
                measure, mix["size"], must_see=must, azimuth_deg=heading + mix["azimuth"] + turn, elevation_deg=el,
                anchor=(mix["ax"], mix["ay"]), fov_v_deg=mix["fov"], aspect=aspect,
            )
            if fr.pose.position[2] >= MIN_CAMERA_Z:
                break
            el += 1.0  # 地面にもぐるなら、少しずつ上から撮る
        return fr.pose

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
        # 2つの構図の間を移る途中は、主役だけが入っていればよい
        moving = a is not b and 0.02 < w < 0.98 and (a["subject"], a.get("also")) != (b["subject"], b.get("also"))
        if moving:
            who = who[:1]
        fits, seen = True, []
        for i in who:
            act = self.actors[i]
            part = key.get("part", "body") if i == key["subject"] else "body"
            pr = [pose.project(p) for p in act.corners(part, at)]
            fits = fits and all(d > 0.05 and max(abs(x), abs(y)) <= 0.97 for x, y, d in pr)
            now = act.corners(part, frame)
            if "lock" in key and any(abs(v) > 1 for p in now for v in pose.project(p)[:2]):
                continue  # これから画面に入ってくる相手
            seen.append(studio.visibility(pose, studio.sample_points(now), act.p.objects))
        return fits, min(seen, default=1.0)

    def plan_camera(self, aspect: float) -> dict[str, Any]:
        last = self.frames - 1
        keys = {round(k["at"]) for k in self.d["camera"]}
        checks = sorted({0, last // 4, last // 2, last * 3 // 4, last, *keys})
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
        bad = [f for f, (ok, vis) in res.items() if not ok or vis < 0.5]
        if bad and len(self.d["camera"]) > 1:
            # 満たせないときは動きをやめ、最後の構図に固定する（見切れを許さない）
            self.notes.append(f"カメラの動きを止めました（{bad} コマ目で条件を満たせない）")
            self.d["camera"] = [{**self.d["camera"][-1], "at": 0}]
            return self.plan_camera(aspect)
        if bad:
            self.notes.append(f"構図の条件を満たせません: {bad} コマ目")

        marks = sorted({*range(0, self.frames, SOLVE_STEP), last, *keys})
        solved = [self._pose_at(f, turn, aspect) for f in marks]
        rows = np.array([[*p.position, *p.forward, p.fov_v_deg] for p in solved])
        table = np.stack([np.interp(range(self.frames), marks, rows[:, i]) for i in range(7)], axis=1)
        kernel = np.exp(-0.5 * (np.arange(-6, 7) / 2.5) ** 2)
        padded = np.pad(table, ((6, 6), (0, 0)), mode="reflect", reflect_type="odd")
        table = np.stack([np.convolve(padded[:, i], kernel / kernel.sum(), "valid") for i in range(7)], axis=1)
        # 1コマごとの速さの変化（m）。大きいとガタついて見える
        jolt = float(np.abs(np.diff(table[:, :3], n=2, axis=0)).max()) if self.frames > 2 else 0.0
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
            "cut": self.d["cut_id"], "turned": turn, "jolt": round(jolt, 4), "notes": self.notes,
            "checks": {f: {"fits": ok, "visible": round(v, 2)} for f, (ok, v) in res.items()},
        }

    def shoot(self, frame: int) -> None:
        self.pose(frame)
        studio.aim(*self.camera[frame])
        for light in self.lights:
            light.update()
        studio.face_camera([ob for a in self.actors.values() for ob in a.p.badges.values() if not ob.hide_render])


def _look(pos: Vector, fwd: Vector, fov: float, aspect: float) -> CameraPose:
    f = fwd.normalized()
    right = f.cross(Vector((0, 0, 1))).normalized()
    return CameraPose(tuple(pos), tuple(f), tuple(right), tuple(right.cross(f)), fov, aspect)
