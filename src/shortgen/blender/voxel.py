"""ブロックを積んで舞台を作る。見える面だけをメッシュにし、角の陰り（AO）を頂点色に焼き込む。"""

from __future__ import annotations

from collections.abc import Callable

import bpy
import numpy as np

from shortgen.blender.boxmodel import face_quads
from shortgen.blender.materials import make_image, pixel_material
from shortgen.blender.pixelfont import text_mask
from shortgen.blender.textures import BlockLook, build_block_looks, rgb

# 面 -> (法線, 面内の軸1, 面内の軸2)
_DIRS = {
    "front": ((0, -1, 0), (1, 0, 0), (0, 0, 1)),
    "back": ((0, 1, 0), (1, 0, 0), (0, 0, 1)),
    "right": ((-1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "left": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "top": ((0, 0, 1), (1, 0, 0), (0, 1, 0)),
    "bottom": ((0, 0, -1), (1, 0, 0), (0, 1, 0)),
}
_AO = (0.50, 0.68, 0.84, 1.0)


def _uv(face: str, p) -> tuple[float, float]:
    """ワールド座標をそのままテクスチャ座標に使う（1ブロック = 16ドット）。"""
    x, y, z = p
    return {"front": (x, z), "back": (-x, z), "right": (-y, z), "left": (y, z), "top": (x, y), "bottom": (x, -y)}[face]


class VoxelStage:
    def __init__(self, name: str) -> None:
        self.name = name
        self.blocks: dict[tuple[int, int, int], str] = {}
        self.boxes: list[tuple[tuple, tuple, str]] = []
        self.looks: dict[str, BlockLook] = build_block_looks()
        self.markers: dict[str, tuple[float, float, float]] = {}
        self.half: int | None = None   # 通りの半分の幅（建物を並べる舞台だけ使う）
        self.indoor = False
        self.floor: Callable[[float, float], float] = lambda x, y: 0.0   # 足元の高さ
        self.panels: dict[str, Callable[[str], None]] = {}  # 文字を描き替えられる画面
        self.objects: list[bpy.types.Object] = []

    def screen(
        self, name: str, lo, hi, dots: int, color: str, *, face: str = "front", bg: str = "#0c1420",
    ) -> None:
        """文字の出る画面。dots は横のドット数。文字の「|」で改行。"""
        wide = (hi[1] - lo[1]) if face in ("left", "right") else (hi[0] - lo[0])
        rows = max(9, round(dots * (hi[2] - lo[2]) / wide))
        ob = image_panel(name, np.ones((rows, dots, 3)) * rgb(bg), lo, hi, (face,), emission=0.9)
        img = next(n.image for n in ob.data.materials[0].node_tree.nodes if n.type == "TEX_IMAGE")
        shown: list[str] = []

        def show(text: str) -> None:
            if shown and shown[0] == text:
                return
            shown[:] = [text]
            px = np.ones((rows, dots, 3)) * rgb(bg)
            px[::3] *= 1.18
            masks = [text_mask(t) for t in text.split("|")]
            big = max(1, min(dots // (max(m.shape[1] for m in masks) + 4), rows // (sum(m.shape[0] + 3 for m in masks))))
            masks = [np.kron(m, np.ones((big, big), bool)) for m in masks]
            y = (rows - sum(m.shape[0] for m in masks) - 3 * big * (len(masks) - 1)) // 2
            for m in masks:
                x = (dots - m.shape[1]) // 2
                if x < 0 or y < 0 or y + m.shape[0] > rows:
                    raise ValueError(f"画面に入らない文字です: {text}")
                ys, xs = np.nonzero(m)
                px[ys + y, xs + x] = rgb(color)
                y += m.shape[0] + 3 * big
            rgba = np.ones((rows, dots, 4), np.float32)
            rgba[..., :3] = np.clip(px, 0, 1)
            img.pixels.foreach_set(rgba[::-1].ravel())
            img.update()

        self.panels[name] = show

    def show(self, on: bool) -> None:
        for ob in self.objects:
            ob.hide_render = ob.hide_viewport = not on

    def set(self, x: int, y: int, z: int, block: str | None) -> None:
        if block is None:
            self.blocks.pop((x, y, z), None)
        else:
            self.blocks[(x, y, z)] = block

    def fill(self, lo: tuple[int, int, int], hi: tuple[int, int, int], block: str | None) -> None:
        """lo から hi まで（hi を含む）。"""
        for x in range(lo[0], hi[0] + 1):
            for y in range(lo[1], hi[1] + 1):
                for z in range(lo[2], hi[2] + 1):
                    self.set(x, y, z, block)

    def box(self, lo, hi, block: str) -> None:
        """1ブロック未満の細かい部品（ひさし、ポール、縁など）。"""
        self.boxes.append((tuple(lo), tuple(hi), block))

    def build(self) -> bpy.types.Object:
        verts: list = []
        uvs: list = []
        ao: list = []
        mats: list[int] = []
        slots: dict[tuple[str, bool], int] = {}
        solid = self.blocks

        def slot(block: str, face: str) -> int:
            return slots.setdefault((block, face == "top" and self.looks[block].top is not None), len(slots))

        for (x, y, z), block in solid.items():
            quads = None
            for face, (n, a, b) in _DIRS.items():
                nx, ny, nz = x + n[0], y + n[1], z + n[2]
                if (nx, ny, nz) in solid or (face == "bottom" and z <= 0):
                    continue
                quads = quads or face_quads((x, y, z), (x + 1, y + 1, z + 1))
                for p in quads[face]:
                    # 角ごとに隣接3ブロックの有無を見る
                    sa = 1 if (p[0] - x) * a[0] + (p[1] - y) * a[1] + (p[2] - z) * a[2] else -1
                    sb = 1 if (p[0] - x) * b[0] + (p[1] - y) * b[1] + (p[2] - z) * b[2] else -1
                    s1 = (nx + a[0] * sa, ny + a[1] * sa, nz + a[2] * sa) in solid
                    s2 = (nx + b[0] * sb, ny + b[1] * sb, nz + b[2] * sb) in solid
                    c = (nx + a[0] * sa + b[0] * sb, ny + a[1] * sa + b[1] * sb, nz + a[2] * sa + b[2] * sb) in solid
                    ao.append(_AO[0 if s1 and s2 else 3 - (s1 + s2 + c)])
                    verts.append(p)
                    uvs.append(_uv(face, p))
                mats.append(slot(block, face))
        for lo, hi, block in self.boxes:
            for face, quad in face_quads(lo, hi).items():
                verts += quad
                uvs += [_uv(face, p) for p in quad]
                ao += [1.0] * 4
                mats.append(slot(block, face))

        me = bpy.data.meshes.new(self.name)
        me.from_pydata(verts, [], [(i, i + 1, i + 2, i + 3) for i in range(0, len(verts), 4)])
        me.uv_layers.new(name="uv").data.foreach_set("uv", np.array(uvs, np.float32).ravel())
        attr = me.color_attributes.new("ao", "FLOAT_COLOR", "CORNER")
        col = np.ones((len(ao), 4), np.float32)
        col[:, :3] = np.array(ao, np.float32)[:, None]
        attr.data.foreach_set("color", col.ravel())
        for (block, is_top) in slots:
            look = self.looks[block]
            name = f"{block}{'_top' if is_top else ''}"
            me.materials.append(pixel_material(
                name, make_image(name, look.top if is_top else look.side),
                roughness=look.roughness, metallic=look.metallic, emission=look.emission, use_ao=True,
            ))
        me.polygons.foreach_set("material_index", mats)
        me.update()
        ob = bpy.data.objects.new(self.name, me)
        bpy.context.scene.collection.objects.link(ob)
        return ob


def image_panel(name: str, pixels: np.ndarray, lo, hi, faces: tuple[str, ...], emission: float = 0.8) -> bpy.types.Object:
    """看板: 箱の指定した面に絵を貼る。残りの面は左上の画素の色になる。"""
    verts, uvs = [], []
    h, w = pixels.shape[:2]
    for face, quad in face_quads(lo, hi).items():
        verts += quad
        if face in faces:
            uvs += [(0, 1), (0, 0), (1, 0), (1, 1)]
        else:
            uvs += [(0.5 / w, 1 - 0.5 / h)] * 4
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], [(i, i + 1, i + 2, i + 3) for i in range(0, len(verts), 4)])
    me.uv_layers.new(name="uv").data.foreach_set("uv", np.array(uvs, np.float32).ravel())
    me.materials.append(pixel_material(name, make_image(name, pixels), emission=emission))
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob
