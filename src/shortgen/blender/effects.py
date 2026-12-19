"""スキャン光線・きらめき。どれも四角いブロックだけで作り、コマごとに形を更新する。"""

from __future__ import annotations

import math
import random

import bpy
import numpy as np
from mathutils import Vector

from shortgen.blender.boxmodel import face_quads
from shortgen.blender.textures import rgb


def _glow_material(name: str, color: str, alpha: float, strength: float) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    n, link = mat.node_tree.nodes, mat.node_tree.links.new
    n.clear()
    em, tr, mix, out = (
        n.new(f"ShaderNode{t}") for t in ("Emission", "BsdfTransparent", "MixShader", "OutputMaterial")
    )
    em.inputs["Color"].default_value = (*(float(c) ** 2.2 for c in rgb(color)), 1)
    em.inputs["Strength"].default_value = strength
    mix.inputs[0].default_value = alpha
    link(tr.outputs[0], mix.inputs[1])
    link(em.outputs[0], mix.inputs[2])
    link(mix.outputs[0], out.inputs[0])
    if alpha < 1:
        mat.surface_render_method = "BLENDED"
    return mat


class _Effect:
    def __init__(self, name: str, materials: list[bpy.types.Material]) -> None:
        self.mesh = bpy.data.meshes.new(name)
        for m in materials:
            self.mesh.materials.append(m)
        self.ob = bpy.data.objects.new(name, self.mesh)
        self.ob["is_overlay"] = True
        self.ob.visible_shadow = False
        bpy.context.scene.collection.objects.link(self.ob)

    def draw(self, quads: list, mats: list[int]) -> None:
        self.mesh.clear_geometry()
        if quads:
            self.mesh.from_pydata(
                [p for q in quads for p in q], [], [tuple(range(i * 4, i * 4 + 4)) for i in range(len(quads))]
            )
            self.mesh.polygons.foreach_set("material_index", mats)
        self.mesh.update()

    def remove(self) -> None:
        bpy.data.objects.remove(self.ob, do_unlink=True)
        bpy.data.meshes.remove(self.mesh)


class Scan(_Effect):
    """レンズから相手へ伸びる光。光の輪が体を上下になぞる。"""

    def __init__(self, color: str = "#54f5ff") -> None:
        super().__init__("scan", [
            _glow_material("scan_beam", color, 0.20, 1.3), _glow_material("scan_ring", color, 1.0, 2.2),
        ])

    def update(self, t: float, left: float, lens: Vector, corners: list) -> None:
        if t < 0 or left < 0:
            self.draw([], [])
            return
        c = np.array(corners)
        lo, hi = c.min(0) - 0.10, c.max(0) + 0.10
        grow = min(1.0, t / 0.25, left / 0.15)
        z = lo[2] + 0.1 + (hi[2] - lo[2] - 0.2) * (0.5 - 0.5 * math.cos(2 * math.pi * 0.75 * t))
        mid = (lo + hi) / 2
        hx, hy = (hi[0] - lo[0]) / 2 * grow, (hi[1] - lo[1]) / 2 * grow
        b = 0.035
        quads, mats = [], []
        for x0, x1, y0, y1 in (
            (-hx, hx, -hy, -hy + b), (-hx, hx, hy - b, hy), (-hx, -hx + b, -hy, hy), (hx - b, hx, -hy, hy),
        ):
            for q in face_quads((mid[0] + x0, mid[1] + y0, z - b), (mid[0] + x1, mid[1] + y1, z + b)).values():
                quads.append(q)
                mats.append(1)
        ring = [(mid[0] + sx * hx, mid[1] + sy * hy) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        s = 0.07
        for i in range(4):  # レンズから輪の四辺へ
            (ax, ay), (bx, by) = ring[i], ring[(i + 1) % 4]
            quads.append([(lens.x, lens.y, lens.z - s), (lens.x, lens.y, lens.z + s), (bx, by, z), (ax, ay, z)])
            mats.append(0)
        self.draw(quads, mats)


class Sparkle(_Effect):
    """小さな光るブロックが弾けて、縮みながら消える。"""

    def __init__(self, seed: int, color: str = "#ffffff", count: int = 30) -> None:
        super().__init__("sparkle", [
            _glow_material("sparkle_a", color, 1.0, 1.6), _glow_material("sparkle_b", "#ffffff", 1.0, 1.4),
        ])
        r = random.Random(seed)
        self.parts = []
        for _ in range(count):
            a, up = r.uniform(0, 2 * math.pi), r.uniform(-0.25, 1.0)
            direction = Vector((math.cos(a), math.sin(a), up)).normalized()
            self.parts.append((direction, r.uniform(0.7, 1.5), r.uniform(0.03, 0.065), r.uniform(0.45, 0.9)))

    def update(self, t: float, center: Vector, radius: float) -> None:
        quads, mats = [], []
        for i, (d, speed, size, life) in enumerate(self.parts):
            if not 0 <= t < life:
                continue
            p = center + d * (radius + speed * (1 - math.exp(-4 * t)) / 1.6) - Vector((0, 0, 0.5 * t * t))
            h = size * (1 - (t / life) ** 2)
            quads += face_quads((p.x - h, p.y - h, p.z - h), (p.x + h, p.y + h, p.z + h)).values()
            mats += [int(i % 3 == 0)] * 6
        self.draw(quads, mats)


def _hsv(h: float, s: float = 0.75, v: float = 1.0) -> str:
    import colorsys

    return "#" + "".join(f"{round(c * 255):02x}" for c in colorsys.hsv_to_rgb(h % 1, s, v))


def _cube(quads: list, mats: list[int], p, h: float, m: int) -> None:
    quads += face_quads((p[0] - h, p[1] - h, p[2] - h), (p[0] + h, p[1] + h, p[2] + h)).values()
    mats += [m] * 6


class Sparks(_Effect):
    """金属がぶつかった火花。命中のコマがいちばん大きく、すぐ飛び散って落ちる。"""

    def __init__(self, seed: int, scale: float = 1.0) -> None:
        super().__init__("sparks", [
            _glow_material("spark_core", "#fffbe0", 1.0, 3.0), _glow_material("spark_mid", "#ffc23a", 1.0, 2.4),
            _glow_material("spark_out", "#ff7a1f", 1.0, 2.0),
        ])
        r = random.Random(seed)
        self.scale = scale
        self.parts = [
            (Vector((r.gauss(0, 1), r.gauss(0, 1), r.gauss(0.25, 0.9))).normalized(), r.uniform(1.6, 5.2) * scale,
             r.uniform(0.018, 0.045) * scale, r.uniform(0.16, 0.5))
            for _ in range(int(34 * min(1.4, scale)))
        ]
        self.rays = [(r.uniform(0, 6.28), r.uniform(0.16, 0.34) * scale) for _ in range(9)]

    def update(self, t: float, at: Vector, away: Vector, right: Vector, up: Vector, front: Vector | None = None) -> None:
        """away は相手から離れる向き。right / up はカメラの向き（中心の光を正面に見せる）。"""
        quads, mats = [], []
        if 0 <= t < 0.10:  # 中心の閃光（十字のドット）
            k = 1 - t / 0.10
            core = front or at  # 拳や足に埋もれないよう、カメラ側に出す
            _cube(quads, mats, core, 0.075 * self.scale * k, 0)
            for a, length in self.rays:
                for i in range(1, 5):
                    p = core + (right * math.cos(a) + up * math.sin(a)) * (length * i / 4 * (1.25 - 0.25 * k))
                    _cube(quads, mats, p, 0.032 * self.scale * k * (1.1 - i / 6), 0 if i < 3 else 1)
        for i, (d, speed, size, life) in enumerate(self.parts):
            if not 0 <= t < life:
                continue
            v = d + away * 0.7
            p = at + v * (speed * (1 - math.exp(-3.5 * t)) / 3.5) - Vector((0, 0, 4.2 * t * t))
            _cube(quads, mats, p, size * (1 - (t / life) ** 3), i % 3)
        self.draw(quads, mats)


class Smoke(_Effect):
    """もくもく上がる黒煙のブロック。"""

    def __init__(self, seed: int, rate: float = 13.0) -> None:
        super().__init__("smoke", [
            _glow_material(f"smoke_{i}", c, a, 0.5)
            for i, (c, a) in enumerate((("#2a2a2e", 0.86), ("#3b3b40", 0.74), ("#55555b", 0.5)))
        ])
        self.seed, self.rate = seed, rate

    def update(self, t: float, at: Vector) -> None:
        quads, mats = [], []
        for n in range(max(0, int((t - 1.8) * self.rate)), int(max(0.0, t) * self.rate) + 1):
            age = t - n / self.rate
            if t < 0 or not 0 <= age < 1.8:
                continue
            r = random.Random(self.seed * 1000 + n)
            dx, dy = r.uniform(-0.22, 0.22), r.uniform(-0.22, 0.22)
            p = at + Vector((dx * (0.4 + age), dy * (0.4 + age), 0.75 * age + 0.06 * math.sin(5 * age + n)))
            grow = min(1.0, age / 0.35) * min(1.0, (1.8 - age) / 0.6)
            _cube(quads, mats, p, r.uniform(0.07, 0.13) * grow * (1 + 0.5 * age), min(2, int(age / 0.6)))
        self.draw(quads, mats)


class Aura(_Effect):
    """足元から立ちのぼる、虹色の光のブロック。"""

    COLORS = 7

    def __init__(self, seed: int) -> None:
        super().__init__("aura", [
            *(_glow_material(f"aura_{i}", _hsv(i / self.COLORS, 0.62), 0.85, 1.7) for i in range(self.COLORS)),
            *(_glow_material(f"aura_pillar_{i}", _hsv(i / self.COLORS, 0.7), 0.10, 1.5) for i in range(self.COLORS)),
        ])
        r = random.Random(seed)
        self.parts = [(r.uniform(0, 6.28), r.uniform(0.42, 0.95), r.uniform(0.5, 1.25), r.random(), r.uniform(0.018, 0.045))
                      for _ in range(64)]

    def update(self, t: float, at: Vector, height: float, eye: Vector | None = None) -> None:
        quads, mats = [], []
        if t >= 0:
            grow = min(1.0, t / 0.35)
            for i, (a, rad, speed, off, size) in enumerate(self.parts):
                u = (t * speed * 0.55 + off) % 1.0
                a2 = a + t * 0.7
                p = at + Vector((math.cos(a2) * rad, math.sin(a2) * rad, u * (height + 0.6)))
                _cube(quads, mats, p, size * grow * math.sin(math.pi * min(1, u * 1.1)) ** 0.5, int(i + t * 6) % self.COLORS)
            for i in range(14):  # 細い光の柱
                a = 2 * math.pi * i / 14 + t * 0.5
                x, y = at.x + math.cos(a) * 0.78, at.y + math.sin(a) * 0.78
                if eye and (x - at.x) * (eye.x - at.x) + (y - at.y) * (eye.y - at.y) > 0:
                    continue  # 本人の手前には立てない
                h = height * grow * (0.35 + 0.28 * math.sin(3.1 * t + i * 1.9))
                for q in list(face_quads((x - 0.05, y - 0.05, at.z), (x + 0.05, y + 0.05, at.z + h)).values())[:4]:
                    quads.append(q)
                    mats.append(self.COLORS + i % self.COLORS)
        self.draw(quads, mats)


class Eyes(_Effect):
    """目だけが虹色に光る。"""

    def __init__(self) -> None:
        super().__init__("eyes", [_glow_material(f"eye_{i}", _hsv(i / 6, 0.55), 1.0, 3.0) for i in range(6)])

    def update(self, on: bool, head: bpy.types.Object, spots: list[tuple[float, float, float, float]], y: float) -> None:
        quads, mats = [], []
        if on:
            for x0, z0, x1, z1 in spots:
                n = 6
                for i in range(n):
                    a, b = x0 + (x1 - x0) * i / n, x0 + (x1 - x0) * (i + 1) / n
                    quads.append([tuple(head.matrix_world @ Vector(p)) for p in ((a, y, z1), (a, y, z0), (b, y, z0), (b, y, z1))])
                    mats.append(i)
        self.draw(quads, mats)


class Veil:
    """画面全体をおおう色（白フラッシュ・暗転）。"""

    def __init__(self, color: str, strength: float) -> None:
        self.mat = _glow_material("veil", color, 0.5, strength)
        me = bpy.data.meshes.new("veil")
        me.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
        me.materials.append(self.mat)
        self.ob = bpy.data.objects.new("veil", me)
        self.ob["is_overlay"] = True
        for k in ("visible_shadow", "visible_diffuse", "visible_glossy"):
            setattr(self.ob, k, False)
        bpy.context.scene.collection.objects.link(self.ob)

    def update(self, alpha: float) -> None:
        self.ob.hide_render = alpha <= 0.003
        mix = next(n for n in self.mat.node_tree.nodes if n.type == "MIX_SHADER")
        mix.inputs[0].default_value = min(1.0, alpha)
        cam = bpy.context.scene.camera
        from mathutils import Matrix

        self.ob.matrix_world = cam.matrix_world @ Matrix.Translation((0, 0, -0.06)) @ Matrix.Scale(0.2, 4)

    def remove(self) -> None:
        me = self.ob.data
        bpy.data.objects.remove(self.ob, do_unlink=True)
        bpy.data.meshes.remove(me)


def cash_mesh() -> bpy.types.Mesh:
    """手に持つ札束（緑のお札を扇形に3枚）。"""
    me = bpy.data.meshes.get("cash")
    if me:
        return me
    verts, faces, mats = [], [], []
    for i, a in enumerate((-0.45, 0.0, 0.45)):
        for (x0, x1, z0, z1, m, e) in ((-0.085, 0.085, 0.02, 0.40, 0, 0.0), (-0.04, 0.04, 0.15, 0.27, 1, 0.004)):
            for q in face_quads((x0, -0.008 - e + i * 0.02, z0), (x1, 0.008 + e + i * 0.02, z1)).values():
                k = len(verts)
                verts += [(x * math.cos(a) + z * math.sin(a), y, -x * math.sin(a) + z * math.cos(a)) for x, y, z in q]
                faces.append((k, k + 1, k + 2, k + 3))
                mats.append(m)
    me = bpy.data.meshes.new("cash")
    me.from_pydata(verts, [], faces)
    me.use_fake_user = True
    me.materials.append(_glow_material("cash_a", "#4fae57", 1.0, 0.85))
    me.materials.append(_glow_material("cash_b", "#d6f2c0", 1.0, 0.9))
    me.polygons.foreach_set("material_index", mats)
    me.update()
    return me
