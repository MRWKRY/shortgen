"""ブロック調ロボット。F〜A は大きさ・配色・装甲で差をつけ、分析ロボは頭が画面になっている。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import bpy
import numpy as np

from shortgen.blender.boxmodel import FACES, PX, Box, Joint, Puppet, build_puppet, face_dims, face_quads
from shortgen.blender.materials import make_image, pixel_material
from shortgen.blender.pixelfont import glyph, text_mask
from shortgen.blender.textures import rgb, rng_for

Paint = Callable[[np.ndarray, np.ndarray], None]  # (色, 発光) を直接書き換える


@dataclass(frozen=True)
class Palette:
    main: str
    sub: str
    frame: str
    glow: str


RANKS: dict[str, Palette] = {
    "F": Palette("#c9d3d8", "#8fb7c4", "#69757d", "#8ff0ff"),
    "E": Palette("#8f9c55", "#c9c38b", "#4f5540", "#ffe27a"),
    "D": Palette("#d98236", "#efd9b0", "#57504c", "#fff2a8"),
    "C": Palette("#3f7fd0", "#e8edf2", "#454f63", "#7ff4ff"),
    "B": Palette("#6f4bb0", "#d9d3ea", "#34303f", "#ff9df2"),
    "A": Palette("#c22f35", "#e9b94a", "#26272e", "#ffd45e"),
}
RANK_GLOW = {
    "F": "#b8c4cc", "E": "#a9d15a", "D": "#ffa23d", "C": "#4fb4ff", "B": "#c77dff", "A": "#ff4d4d", "?": "#ffffff",
    "S": "#ffffff",  # 実際の色は RAINBOW（列ごとに変える）
}


RAINBOW = ("#ff5d6c", "#ffb13d", "#f4ec4a", "#4fe08a", "#4fb4ff", "#b57bff")


class _Painter:
    """箱の全面を1枚のテクスチャに並べながら塗る。"""

    def __init__(self, name: str, width: int = 256) -> None:
        self.name, self.width = name, width
        self.color = np.zeros((1024, width, 3))
        self.emit = np.zeros((1024, width, 3))
        self.x = self.y = self.row = 0

    def _slot(self, w: int, h: int) -> tuple[int, int]:
        if self.x + w > self.width:
            self.x, self.y, self.row = 0, self.y + self.row, 0
        pos = (self.x, self.y)
        self.x += w
        self.row = max(self.row, h)
        return pos

    def box(self, lo, size, base: str, features: dict[str, Paint] | None = None, rivets: bool = True) -> Box:
        uv = {}
        for f in FACES:
            w, h = face_dims(size, f)
            x, y = self._slot(w, h)
            uv[f] = (x, y, w, h)
            c = self.color[y:y + h, x:x + w]
            e = self.emit[y:y + h, x:x + w]
            r = rng_for(f"{self.name}{x},{y}")
            c[:] = rgb(base) * (1 + (np.round(r.random((h, w)) * 3) / 3 - 0.5) * 0.07)[..., None]
            if w >= 4 and h >= 4:
                c[0, :] *= 1.18
                c[:, 0] *= 1.10
                c[-1, :] *= 0.68
                c[:, -1] *= 0.76
                if rivets and w >= 7 and h >= 7:
                    for yy, xx in ((1, 1), (1, w - 2), (h - 2, 1), (h - 2, w - 2)):
                        c[yy, xx] *= 0.60
            if features and f in features:
                features[f](c, e)
        return Box(lo, size, uv)

    def painter_for(self, region: tuple[int, int, int, int], make: Callable[[str], Paint]) -> Callable[[str], None]:
        """あとから文字を描き替えるための関数を返す。"""
        x, y, w, h = region

        def repaint(text: str) -> None:
            make(text)(self.color[y:y + h, x:x + w], self.emit[y:y + h, x:x + w])
            rows = self.y + self.row
            for img, data in zip(self.images, (self.color, self.emit)):
                rgba = np.ones((rows, self.width, 4), np.float32)
                rgba[..., :3] = np.clip(data[:rows], 0, 1)
                img.pixels.foreach_set(rgba[::-1].ravel())
                img.update()

        return repaint

    def material(self) -> tuple[bpy.types.Material, tuple[int, int]]:
        h = self.y + self.row
        col = make_image(f"{self.name}_color", np.clip(self.color[:h], 0, 1))
        em = make_image(f"{self.name}_emit", np.clip(self.emit[:h], 0, 1))
        self.images = (col, em)
        mat = pixel_material(self.name, col, roughness=0.42, metallic=0.25, emission=2.2, emission_image=em)
        return mat, (self.width, h)


def _glow(c: np.ndarray, e: np.ndarray, ys, xs, color: str) -> None:
    c[ys, xs] = rgb(color)
    e[ys, xs] = rgb(color)


def _visor(glow: str, eyes: bool = True) -> Paint:
    """黒いバイザーに光る目。"""
    def paint(c, e):
        h, w = c.shape[:2]
        y0, y1 = int(h * 0.30), int(h * 0.72)
        c[y0:y1, 1:w - 1] = rgb("#14171f")
        c[y0, 1:w - 1] = rgb("#2b303c")
        if eyes:
            ew, m = max(1, round(w * 0.2)), max(2, round(w * 0.2))
            for x in (m, w - m - ew):
                _glow(c, e, slice(y0 + 1, max(y0 + 2, y1 - 1)), slice(x, x + ew), glow)
        else:
            _glow(c, e, slice((y0 + y1) // 2, (y0 + y1) // 2 + 1), slice(2, w - 2), glow)
    return paint


def _chest(rank: str, pal: Palette, text: str | None = None) -> Paint:
    """胸のランク表示と通気口。text が空なら未鑑定（何も出ない）。"""
    text = rank if text is None else text or " "

    def paint(c, e):
        h, w = c.shape[:2]
        pw, ph = 7, 9
        x0 = (w - pw) // 2
        y0 = 7 if rank in "AB" else max(1, (h - ph) // 2 - 1)  # A・B は胸の装甲の下
        if w >= 11 and h >= 12:
            c[y0:y0 + ph, x0:x0 + pw] = rgb("#14171f")
            e[y0:y0 + ph, x0:x0 + pw] = 0
            ys, xs = np.nonzero(glyph(text))
            _glow(c, e, ys + y0 + 1, xs + x0 + 1, pal.glow)
            for yy in range(h - 3, h - 1):
                c[yy, 2:w - 2:2] = rgb(pal.frame)
        else:
            _glow(c, e, slice(h // 2 - 1, h // 2 + 1), slice(w // 2 - 1, w // 2 + 1), pal.glow)
    return paint


def _vents(color: str) -> Paint:
    def paint(c, e):
        h, w = c.shape[:2]
        for yy in range(2, h - 2, 2):
            c[yy, 2:w - 2] = rgb(color)
    return paint


def _band(color: str, at: float) -> Paint:
    def paint(c, e):
        y = int(c.shape[0] * at)
        c[y:y + 2] = rgb(color)
    return paint


@dataclass(frozen=True)
class Build:
    """人型ロボの寸法（ドット）。"""

    torso: tuple[int, int, int]
    head: tuple[int, int, int]
    arm: tuple[int, int, int]
    leg: tuple[int, int, int]
    shoulder: tuple[int, int, int]
    crest: int = 0


BUILDS: dict[str, Build] = {
    "E": Build((10, 7, 9), (8, 7, 6), (4, 4, 10), (4, 5, 7), (5, 5, 4)),
    "D": Build((12, 8, 10), (8, 7, 7), (4, 5, 12), (5, 6, 9), (6, 7, 5)),
    "C": Build((14, 9, 13), (9, 8, 8), (5, 5, 15), (5, 6, 13), (7, 8, 6)),
    "B": Build((18, 11, 16), (10, 9, 9), (6, 7, 19), (7, 8, 16), (9, 10, 8), 3),
    "A": Build((22, 13, 19), (11, 10, 10), (8, 8, 23), (8, 10, 20), (12, 13, 10), 5),
}


def build_humanoid(name: str, rank: str) -> Puppet:
    pal, b = RANKS[rank], BUILDS[rank]
    p = _Painter(name)
    tw, td, th = b.torso
    hw, hd, hh = b.head
    aw, ad, ah = b.arm
    lw, ld, lh = b.leg
    sw, sd, sh = b.shoulder
    foot_h = max(3, lh // 4)
    waist = lh + 2
    torso = [
        p.box((-tw / 2, -td / 2, 2), (tw, td, th), pal.main,
              {"front": _chest(rank, pal), "back": _vents(pal.frame), "left": _band(pal.sub, 0.5), "right": _band(pal.sub, 0.5)}),
        p.box((-tw / 2 + 2, -td / 2 + 1, 0), (tw - 4, td - 2, 2), pal.frame),
        p.box((-tw / 2 + 2, td / 2, 4), (tw - 4, 3, th - 4), pal.frame, {"back": _vents(pal.glow if rank in "AB" else pal.sub)}),
    ]
    if rank in "AB":  # 胸の増加装甲
        torso.append(p.box((-tw / 2 - 1, -td / 2 - 2, th - 5), (tw + 2, td + 3, 6), pal.sub))
    head = [
        p.box((-hw / 2, -hd / 2, 1), (hw, hd, hh), pal.sub if rank in "CB" else pal.main,
              {"front": _visor(pal.glow, eyes=rank not in "AB")}),
        p.box((-2, -2, 0), (4, 4, 1), pal.frame),
        p.box((-hw / 2 - 1, -1.5, 3), (1, 3, 4), pal.frame),
        p.box((hw / 2, -1.5, 3), (1, 3, 4), pal.frame),
    ]
    if b.crest:
        head.append(p.box((-1, -hd / 2 - 1, hh - 1), (2, hd, b.crest), pal.sub))
        for sx in (-1, 1):
            head.append(p.box((sx * (hw / 2) - 1, -1, hh), (2, 3, b.crest + 1), pal.sub))
    else:
        head.append(p.box((hw / 2 - 3, 0, hh + 1), (1, 1, 4), pal.frame))
        head.append(p.box((hw / 2 - 3.5, -0.5, hh + 5), (2, 2, 2), pal.glow))

    def arm(side: int) -> list[Box]:
        cx = side * aw / 2
        fist = max(4, ah // 4)
        return [
            p.box((cx - aw / 2, -ad / 2, -ah * 0.55), (aw, ad, round(ah * 0.55)), pal.frame),
            p.box((cx - aw / 2 - 0.5, -ad / 2 - 0.5, -ah + 1), (aw + 1, ad + 1, round(ah * 0.45)), pal.main,
                  {f: _band(pal.sub, 0.15) for f in ("front", "back", "left", "right")}),
            p.box((cx - aw / 2, -ad / 2, -ah - fist + 1), (aw, ad, fist), pal.sub),
            p.box((cx - sw / 2, -sd / 2, -sh + 3), (sw, sd, sh), pal.sub if rank in "DAB" else pal.main),
        ]

    def leg() -> list[Box]:
        return [
            p.box((-lw / 2, -ld / 2 + 1, -lh * 0.5), (lw, ld - 1, round(lh * 0.5)), pal.frame),
            p.box((-lw / 2 - 0.5, -ld / 2, -lh + foot_h), (lw + 1, ld, round(lh * 0.5) - foot_h + 1), pal.main),
            p.box((-lw / 2 - 1, -ld / 2 - 2, -lh), (lw + 2, ld + 3, foot_h), pal.sub),
        ]

    gap = 1 if rank in "AB" else 0.5
    shoulder_z = waist + th - sh / 2 + (1 if rank in "AB" else 0)
    joints = [
        Joint("hips", None, (0, 0, lh), [p.box((-tw / 2 + 1, -td / 2 + 1, 0), (tw - 2, td - 2, 2), pal.frame)]),
        Joint("body", "hips", (0, 0, waist - 0.0), torso),
        Joint("head", "body", (0, 0, waist + th + 2), head),
        Joint("arm_r", "body", (-tw / 2 - gap, 0, shoulder_z), arm(-1)),
        Joint("arm_l", "body", (tw / 2 + gap, 0, shoulder_z), arm(1)),
        Joint("leg_r", "hips", (-tw / 4 - 0.5, 0, lh), leg()),
        Joint("leg_l", "hips", (tw / 4 + 0.5, 0, lh), leg()),
    ]
    mat, size = p.material()
    puppet = build_puppet(name, joints, size, mat)
    puppet.paints["chest"] = p.painter_for(torso[0].uv["front"], lambda text: _chest(rank, pal, text))
    puppet.painted["chest"] = rank
    return puppet


def build_f(name: str) -> Puppet:
    """F クラス: 宙に浮く小さな箱型。"""
    pal = RANKS["F"]
    p = _Painter(name, 128)

    def face(c, e):
        h, w = c.shape[:2]
        c[1:h - 2, 1:w - 1] = rgb("#1b2430")
        for x in (3, w - 4):
            _glow(c, e, slice(2, 5), x, pal.glow)
        _glow(c, e, 6, slice(w // 2 - 1, w // 2 + 1), pal.glow)

    def jet(c, e):
        _glow(c, e, slice(1, -1), slice(1, -1), pal.glow)

    joints = [
        Joint("body", None, (0, 0, 4), [
            p.box((-5, -4, 0), (10, 8, 9), pal.main, {"front": face, "back": _vents(pal.frame)}, rivets=False),
            p.box((-3, -3, -2), (6, 6, 2), pal.frame),
            p.box((-2, -2, -3), (4, 4, 1), pal.sub, {"bottom": jet}),
            p.box((-0.5, -0.5, 9), (1, 1, 3), pal.frame),
            p.box((-1, -1, 12), (2, 2, 2), "#ff8a5c"),
        ]),
        Joint("arm_r", "body", (-5, 0, 9), [p.box((-2, -1.5, -5), (2, 3, 6), pal.sub)]),
        Joint("arm_l", "body", (5, 0, 9), [p.box((0, -1.5, -5), (2, 3, 6), pal.sub)]),
    ]
    mat, size = p.material()
    return build_puppet(name, joints, size, mat)


def screen_paint(lines: list[str], color: str = "#7dffb0") -> Paint:
    """分析ロボの顔: 暗い画面に文字を出す。"""
    def paint(c, e):
        h, w = c.shape[:2]
        c[:] = rgb("#e6ebee")
        e[:] = 0
        c[2:h - 2, 2:w - 2] = rgb("#0c1a1c")
        c[3:h - 3:2, 3:w - 3] = rgb("#10272a")
        masks = [text_mask(t) for t in lines]
        if len(lines) == 1 and len(lines[0]) == 1:  # 1文字だけなら大きく出す
            masks = [np.kron(masks[0], np.ones((5, 5), bool))]
        total = sum(m.shape[0] for m in masks) + 2 * (len(masks) - 1)
        y = (h - total) // 2
        for m in masks:
            x = (w - m.shape[1]) // 2
            if x < 2:
                raise ValueError(f"画面に入らない文字です: {lines}")
            ys, xs = np.nonzero(m)
            _glow(c, e, ys + y, xs + x, color)
            y += m.shape[0] + 2
    return paint


_ANALYZER_SCALE = 1.15
# 胸のレンズの位置（body 関節から見た座標、m）
ANALYZER_LENS = tuple(v * PX * _ANALYZER_SCALE for v in (0, -6.2, 11))


def build_analyzer(name: str, lines: list[str], color: str = "#7dffb0") -> Puppet:
    white, teal, dark = "#eef2f3", "#1fa7a0", "#3a4450"
    p = _Painter(name, 512)

    def lens(c, e):
        h, w = c.shape[:2]
        c[1:-1, 1:-1] = rgb("#10272a")
        _glow(c, e, slice(2, h - 2), slice(2, w - 2), "#ff5a5a")

    # 画面は文字を読めるよう、他の部位の3倍の細かさで塗る
    head_lo, head_size, fine = (-13, -6, 0), (26, 10, 18), 3
    head = p.box(head_lo, head_size, white)
    w, h = 26 * fine, 18 * fine
    x, y = p._slot(w, h)
    screen_paint(lines, color)(p.color[y:y + h, x:x + w], p.emit[y:y + h, x:x + w])
    head.uv["front"] = (x, y, w, h)

    joints = [
        Joint("base", None, (0, 0, 0), [
            p.box((-9, -9, 0), (18, 18, 4), dark, {f: _vents("#23282f") for f in ("front", "left", "right", "back")}),
            p.box((-7, -7, 4), (14, 14, 3), teal),
            p.box((-3, -3, 7), (6, 6, 6), dark),
        ]),
        Joint("body", "base", (0, 0, 13), [
            p.box((-8, -5, 0), (16, 10, 16), white, {"front": _band(teal, 0.7), "back": _vents(dark)}),
            p.box((-3, -6, 8), (6, 1, 6), dark, {"front": lens}),
            p.box((-9, -6, 13), (18, 12, 3), teal),
            p.box((-2, -2, 16), (4, 4, 3), dark),
        ]),
        Joint("head", "body", (0, 0, 32), [
            head,
            p.box((-9, 4, 3), (18, 4, 12), dark, {"back": _vents("#23282f")}),
            p.box((-14, -3, 5), (1, 5, 7), teal),
            p.box((13, -3, 5), (1, 5, 7), teal),
            p.box((7, -1, 18), (1, 1, 6), dark),
            p.box((6.5, -1.5, 24), (2, 2, 2), "#ff5a5a"),
        ]),
        Joint("arm_r", "body", (-9, 0, 27), [p.box((-4, -2, -13), (4, 4, 14), white), p.box((-5, -3, -17), (6, 6, 5), teal)]),
        Joint("arm_l", "body", (9, 0, 27), [p.box((0, -2, -13), (4, 4, 14), white), p.box((-1, -3, -17), (6, 6, 5), teal)]),
    ]
    mat, size = p.material()
    puppet = build_puppet(name, joints, size, mat, scale=_ANALYZER_SCALE)
    # 「|」で改行
    puppet.paints["screen"] = p.painter_for((x, y, w, h), lambda text: screen_paint(text.split("|"), color))
    return puppet


def build_robot(name: str, rank: str) -> Puppet:
    return build_f(name) if rank == "F" else build_humanoid(name, rank)


def set_badge(robot: Puppet, emphasis: float = 0.0, text: str | None = None, pop: float = 1.0) -> None:
    """頭上のランク文字。0 = ふだん（小さく控えめ）、1 = 鑑定の場面（大きく光る）。"""
    ob = robot.badges.get(text) if text is not None else next(iter(robot.badges.values()), None)
    if ob is None:
        return
    size = (0.55 + 1.15 * emphasis) * pop
    ob.scale = (size, size, size)
    ob.location = (0, 0, robot.height + 0.14 + 0.10 * emphasis)
    for mat in ob.data.materials:
        if mat.name.endswith("_f"):
            mat.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 0.15 + 1.05 * emphasis


def add_badge(robot: Puppet, rank: str) -> None:
    ob = robot.badges[rank] = rank_letter(f"{robot.name}_rank_{rank}", rank)
    ob.parent = robot.root
    set_badge(robot, text=rank)


def rank_letter(name: str, text: str, cell: float = 0.055) -> bpy.types.Object:
    """頭上に浮かぶ立体ドット文字。暗い縁取りで明るい空でも読める。"""
    color = RANK_GLOW[text[0]]
    mask = text_mask(text)
    fat = np.pad(mask, 1)
    m = fat.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            m |= np.roll(np.roll(fat, dy, 0), dx, 1)
    verts, faces, mats = [], [], []
    for grid, y0, y1, mi in ((np.pad(mask, 1), -1.2, 0.6, 0), (m, 0.0, 1.2, 1)):
        rows, cols = grid.shape
        for r, c in zip(*np.nonzero(grid)):
            lo = ((c - cols / 2) * cell, y0 * cell, (rows - r - 1) * cell)
            hi = ((c + 1 - cols / 2) * cell, y1 * cell, (rows - r) * cell)
            for quad in face_quads(lo, hi).values():
                i = len(verts)
                verts += quad
                faces.append((i, i + 1, i + 2, i + 3))
                mats.append(mi if mi or text != "S" else 2 + (r + c) % len(RAINBOW))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    front = np.ones((1, 1, 3)) * rgb(color)
    me.materials.append(pixel_material(f"{name}_f", make_image(f"{name}_f", front), emission=0.9))
    me.materials.append(pixel_material(f"{name}_b", make_image(f"{name}_b", np.ones((1, 1, 3)) * rgb("#15171d"))))
    if text == "S":
        for i, c in enumerate(RAINBOW):
            me.materials.append(pixel_material(f"{name}_{i}_f", make_image(f"{name}_{i}_f", np.ones((1, 1, 3)) * rgb(c)), emission=0.9))
    me.polygons.foreach_set("material_index", mats)
    ob = bpy.data.objects.new(name, me)
    ob["is_overlay"] = True
    bpy.context.scene.collection.objects.link(ob)
    return ob
