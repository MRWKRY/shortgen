"""箱を組み合わせた人形（演者・ロボット共通）。関節ごとにオブジェクトを分け、回転でポーズを付ける。

寸法はドット単位。人物の正面は -Y、体の右側は -X。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import bpy
import numpy as np
from mathutils import Vector

PX = 1.8 / 32  # 1ドットの長さ(m)。身長 32 ドット = 1.8m

FACES = ("front", "back", "right", "left", "top", "bottom")


def face_quads(lo, hi) -> dict[str, list[tuple[float, float, float]]]:
    """各面の頂点を、テクスチャの左上・左下・右下・右上の順で返す（外から見て反時計回り）。"""
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    return {
        "front": [(x0, y0, z1), (x0, y0, z0), (x1, y0, z0), (x1, y0, z1)],
        "back": [(x1, y1, z1), (x1, y1, z0), (x0, y1, z0), (x0, y1, z1)],
        "right": [(x0, y1, z1), (x0, y1, z0), (x0, y0, z0), (x0, y0, z1)],
        "left": [(x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)],
        "top": [(x0, y1, z1), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1)],
        "bottom": [(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)],
    }


def face_dims(size, face: str) -> tuple[int, int]:
    w, d, h = (int(round(s)) for s in size)
    return {"front": (w, h), "back": (w, h), "right": (d, h), "left": (d, h), "top": (w, d), "bottom": (w, d)}[face]


@dataclass
class Box:
    """関節に付く1つの箱。lo はピボットから見た最小の角、size は (幅X, 奥行Y, 高さZ)。"""

    lo: tuple[float, float, float]
    size: tuple[float, float, float]
    uv: dict[str, tuple[float, float, float, float]]  # 面 -> (x, y, 幅, 高さ) テクスチャ画素
    inflate: float = 0.0
    cutout: bool = False


@dataclass
class Joint:
    name: str
    parent: str | None
    pivot: tuple[float, float, float]  # モデル全体の座標（足元中央が原点）
    boxes: list[Box] = field(default_factory=list)


class Puppet:
    """組み上がった人形。root を動かして配置し、joints を回して動かす。"""

    def __init__(self, name: str, root: bpy.types.Object, joints: dict[str, bpy.types.Object], height: float) -> None:
        self.name, self.root, self.joints, self.height = name, root, joints, height
        self.face: bpy.types.Object | None = None   # 口・まぶた（シェイプキー付き）
        self.badges: dict[str, bpy.types.Object] = {}  # 頭上のランク文字（文字 → 立体文字）
        self.paints: dict[str, Callable[[str], None]] = {}  # 胸や画面の文字を描き替える処理
        self.painted: dict[str, str] = {}

    def place(self, x: float, y: float, z: float = 0.0, heading_deg: float = 0.0) -> "Puppet":
        """heading 0 で -Y（手前）を向く。正の値で体の左（+X）へ向きを変える。"""
        self.root.location = (x, y, z)
        self.root.rotation_euler = (0, 0, np.radians(heading_deg))
        return self

    def rotate(self, joint: str, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> None:
        if joint in self.joints:
            self.joints[joint].rotation_euler = tuple(np.radians((x, y, z)))

    def show(self, on: bool) -> None:
        for ob in (*(bpy.data.objects[n] for n in self.objects), *self.badges.values()):
            ob.hide_render = ob.hide_viewport = not on

    def repaint(self, region: str, text: str) -> None:
        """胸のランクや分析ロボの画面を、別の文字に描き替える。"""
        if region in self.paints and self.painted.get(region) != text:
            self.paints[region](text)
            self.painted[region] = text

    def has_mouth(self) -> bool:
        return self.face is not None and "a" in self.face.data.shape_keys.key_blocks

    def express(self, shape: str | None, amount: float = 1.0) -> None:
        """口の形 a i u e o。None で閉じる。"""
        if self.face:
            for k in self.face.data.shape_keys.key_blocks[1:]:
                if k.name != "blink":
                    k.value = amount if k.name == shape else 0.0

    def blink(self, amount: float) -> None:
        if self.face and "blink" in self.face.data.shape_keys.key_blocks:
            self.face.data.shape_keys.key_blocks["blink"].value = amount

    def corners(self, *joints: str) -> list[tuple[float, float, float]]:
        """指定した関節（省略時は全身）の外接箱の角をワールド座標で返す。"""
        names = joints or tuple(self.joints)
        out = []
        for j in names:
            ob = self.joints[j]
            if ob.type == "MESH" and ob.data.vertices:
                out += [tuple(ob.matrix_world @ Vector(c)) for c in ob.bound_box]
        return out

    @property
    def objects(self) -> set[str]:
        return {n for o in self.joints.values() for n in (o.name, *(c.name for c in o.children))}


def build_puppet(
    name: str,
    joints: list[Joint],
    tex_size: tuple[int, int],
    solid: bpy.types.Material,
    cutout: bpy.types.Material | None = None,
    scale: float = 1.0,
) -> Puppet:
    col = bpy.context.scene.collection
    root = bpy.data.objects.new(name, None)
    col.objects.link(root)
    objs: dict[str, bpy.types.Object] = {}
    pivots: dict[str, np.ndarray] = {}
    k = PX * scale
    tw, th = tex_size
    top = 0.0

    def mesh(ob_name: str, boxes: list[Box], pivot, mat: bpy.types.Material) -> bpy.types.Object:
        nonlocal top
        verts: list[tuple[float, float, float]] = []
        faces, uvs = [], []
        for b in boxes:
            lo = np.array(b.lo, float) - b.inflate
            hi = np.array(b.lo, float) + np.array(b.size, float) + b.inflate
            top = max(top, (pivot[2] + hi[2]) * k)
            for f, quad in face_quads(lo * k, hi * k).items():
                if f not in b.uv:
                    continue
                u, v, w, h = b.uv[f]
                i = len(verts)
                verts += quad
                faces.append((i, i + 1, i + 2, i + 3))
                # 画素の境目をまたがないよう、わずかに内側を参照する
                e = 0.02
                u0, u1, v0, v1 = (u + e) / tw, (u + w - e) / tw, 1 - (v + e) / th, 1 - (v + h - e) / th
                uvs += [(u0, v0), (u0, v1), (u1, v1), (u1, v0)]
        me = bpy.data.meshes.new(ob_name)
        me.from_pydata(verts, [], faces)
        me.materials.append(mat)
        layer = me.uv_layers.new(name="uv")
        if uvs:
            layer.data.foreach_set("uv", np.array(uvs, dtype=np.float32).ravel())
        me.update()
        ob = bpy.data.objects.new(ob_name, me)
        col.objects.link(ob)
        return ob

    for j in joints:
        ob = mesh(f"{name}.{j.name}", [b for b in j.boxes if not b.cutout], j.pivot, solid)
        outer = [b for b in j.boxes if b.cutout]
        if outer and cutout:
            shell = mesh(f"{name}.{j.name}.outer", outer, j.pivot, cutout)
            shell.parent = ob
            shell.visible_shadow = False  # 前髪や袖の影で顔が暗くなるのを防ぐ
        piv = np.array(j.pivot, float) * k
        ob.parent = objs[j.parent] if j.parent else root
        ob.location = piv - (pivots[j.parent] if j.parent else 0)
        objs[j.name], pivots[j.name] = ob, piv
    return Puppet(name, root, objs, top)
