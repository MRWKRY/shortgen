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
