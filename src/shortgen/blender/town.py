"""ロケーション A: 町の大通り。+Y 方向にまっすぐ伸び、突き当たりに巨大ドームがある。

通りの幅は x = -8〜8（歩行者天国）。建物はその外側。
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from shortgen.blender.pixelfont import plate
from shortgen.blender.textures import rgb
from shortgen.blender.voxel import VoxelStage, image_panel

HALF = 8          # 通りの半分の幅
Y_NEAR, Y_FAR = -30, 92
DOME_Y, DOME_R = 160, 50


@dataclass(frozen=True)
class Style:
    wall: str
    trim: str
    glass: str
    awning: str
    sign: str
    sign_bg: str


STYLES = [
    Style("wall_white", "trim_dark", "glass_dark", "awning_red", "ROBO", "#d9423b"),
    Style("brick_red", "trim_white", "glass", "awning_green", "PARTS", "#2c7a4b"),
    Style("wall_yellow", "trim_white", "glass", "awning_blue", "REPAIR", "#2f62b5"),
    Style("brick_teal", "trim_white", "glass", "awning_red", "CAFE", "#7a3d2a"),
    Style("wall_coral", "trim_white", "glass", "awning_blue", "BATTLE", "#3b2f6b"),
    Style("brick_tan", "trim_wood", "glass", "awning_green", "ENERGY", "#b5561f"),
    Style("wall_mint", "trim_white", "glass", "awning_red", "ARMOR", "#33414f"),
    Style("wall_blue", "trim_white", "glass", "awning_green", "TUNE UP", "#8a2f5a"),
]


def _building(st: VoxelStage, side: int, y0: int, width: int, floors: int, s: Style, rnd: random.Random) -> None:
    depth, base_h = 8, 5
    half = st.half or HALF
    height = base_h + floors * 4

    def bx(b: int) -> int:
        return half + b if side > 0 else -half - 1 - b

    def xr(b0: float, b1: float) -> tuple[float, float]:
        """通りへの張り出し（負の値）も含む、細かい部品用の x 範囲。"""
        return (half + b0, half + b1) if side > 0 else (-half - b1, -half - b0)

    def detail(b0, b1, ya, yb, za, zb, block) -> None:
        x0, x1 = xr(b0, b1)
        st.box((x0, ya, za), (x1, yb, zb), block)

    y1 = y0 + width - 1
    for z in range(height):
        for b in range(depth):
            for y in range(y0, y1 + 1):
                if b in (0, depth - 1) or y in (y0, y1) or z == height - 1:
                    st.set(bx(b), y, z, s.wall)
    st.fill((min(bx(1), bx(depth - 2)), y0 + 1, height - 1), (max(bx(1), bx(depth - 2)), y1 - 1, height - 1), "roof")
    # 1階: ショーウィンドウと入口（1ブロック奥まらせて影を出す）
    door = y0 + width // 2
    for y in range(y0 + 1, y1):
        if (y - y0) % 4 == 0 and y != door:
            continue
        for z in range(0, 3):
            if z == 0 and y != door:
                continue
            st.set(bx(0), y, z, None)
            detail(0.35, 0.5, y, y + 1, z, z + 1, "trim_wood" if y == door else "glass_lit")
    for y in range(y0, y1 + 1):
        st.set(bx(0), y, 0, s.trim) if (bx(0), y, 0) in st.blocks else None
    # ひさし（3段の階段状）と看板
    for i in range(3):
        detail(-0.6 * (i + 1), -0.6 * i, y0 + 0.5, y1 + 0.5, 3.45 - i * 0.22, 3.65 - i * 0.22, s.awning)
    text = plate(s.sign, rgb("#fff7e0"), rgb(s.sign_bg))
    h = 1.1
    w = min(h * text.shape[1] / text.shape[0], width - 1)
    cy = y0 + width / 2
    x0, x1 = xr(-0.18, 0.0)
    image_panel(f"sign_{side}_{y0}", text, (x0, cy - w / 2, 3.85), (x1, cy + w / 2, 3.85 + h),
                ("right",) if side > 0 else ("left",), emission=0.35)
    # 縦の袖看板
    if rnd.random() < 0.75:
        vt = plate(s.sign.replace(" ", ""), rgb("#fff7e0"), rgb(s.sign_bg), vertical=True)
        vh = min(0.11 * vt.shape[0], height - base_h - 1)
        vw = vh * vt.shape[1] / vt.shape[0]
        x0, x1 = xr(-0.15 - vw, -0.15)
        image_panel(f"vsign_{side}_{y0}", vt, (x0, y0 + 0.9, 5.6), (x1, y0 + 1.15, 5.6 + vh), ("front", "back"), 0.5)
        detail(-0.2, 0, y0 + 0.95, y0 + 1.1, 5.9, 6.0, "metal_dark")
    # 上の階: 奥まった窓と、階ごとの出っ張り
    pitch = 3 if width % 3 == 1 else 4
    for f in range(floors):
        z = base_h + f * 4
        detail(-0.22, 0, y0, y1 + 1, z, z + 0.3, s.trim)
        for y in range(y0 + 1, y1 - 1, pitch):
            if y + 1 >= y1:
                continue
            lit = rnd.random() < 0.12
            for yy in (y, y + 1):
                for zz in (z + 1, z + 2):
                    st.set(bx(0), yy, zz, None)
                    detail(0.25, 0.4, yy, yy + 1, zz, zz + 1, "glass_lit" if lit else s.glass)
            detail(-0.2, 0, y - 0.15, y + 2.15, z + 0.82, z + 1.0, s.trim)
            if rnd.random() < 0.35:  # 窓辺の花
                detail(-0.38, -0.02, y + 0.1, y + 1.9, z + 1.0, z + 1.3, rnd.choice(["flower", "leaves_light"]))
    # 屋上
    for y in range(y0, y1 + 1):
        st.set(bx(0), y, height, s.trim)
    r = rnd.random()
    mid = (y0 + y1) // 2
    if r < 0.35:
        st.fill((min(bx(3), bx(5)), mid - 1, height + 1), (max(bx(3), bx(5)), mid + 1, height + 3), "trim_wood")
        st.fill((bx(4), mid, height + 4), (bx(4), mid, height + 4), "roof")
        st.fill((bx(4), mid, height), (bx(4), mid, height), "metal_dark")
    elif r < 0.7:
        st.fill((min(bx(2), bx(3)), mid, height), (max(bx(2), bx(3)), mid + 1, height), "metal")
        detail(4, 4.15, mid + 2, mid + 2.15, height, height + 5, "metal_dark")
        detail(3.5, 4.65, mid + 2, mid + 2.15, height + 4, height + 4.15, "metal_dark")


def _tree(st: VoxelStage, x: int, y: int, rnd: random.Random) -> None:
    st.box((x - 0.3, y - 0.3, 0), (x + 1.3, y + 1.3, 0.45), "curb")
    st.box((x - 0.15, y - 0.15, 0.4), (x + 1.15, y + 1.15, 0.5), "grass")
    h = rnd.choice([3, 4])
    st.fill((x, y, 0), (x, y, h), "log")
    leaf = rnd.choice(["leaves", "leaves", "leaves_light"])
    for dz, r in ((0, 2), (1, 2), (2, 1), (3, 1)):
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                if abs(dx) == r and abs(dy) == r and (r == 1 and dz == 3 or rnd.random() < 0.5):
                    continue
                if (x + dx, y + dy, h + dz) not in st.blocks:
                    st.set(x + dx, y + dy, h + dz, leaf)


def _lamp(st: VoxelStage, x: float, y: float) -> None:
    st.box((x - 0.2, y - 0.2, 0), (x + 0.2, y + 0.2, 0.4), "metal_dark")
    st.box((x - 0.08, y - 0.08, 0.4), (x + 0.08, y + 0.08, 3.6), "metal_dark")
    st.box((x - 0.25, y - 0.25, 3.6), (x + 0.25, y + 0.25, 4.1), "lamp")
    st.box((x - 0.32, y - 0.32, 4.1), (x + 0.32, y + 0.32, 4.22), "metal_dark")


def _dome(st: VoxelStage) -> None:
    """中空の半球。縦の青い筋と、光る帯で巨大さを出す。"""
    import math

    r = DOME_R
    wall = 14  # 立ち上がりの高さ
    for x in range(-r - 1, r + 2):
        for y in range(-r - 1, 2):  # 手前側だけ作る
            d = math.hypot(x, y)
            if d > r + 0.5:
                continue
            ang = math.degrees(math.atan2(x, -y))
            if d > r - 1.2:
                for z in range(wall):
                    block = "dome_glow" if z in (wall - 2,) else "dome_blue" if abs((ang + 90) % 15 - 7.5) < 1.6 else "dome"
                    if z < 8 and abs(x) <= 6:
                        block = "glass_lit" if z < 6 and abs(x) <= 4 else "dome_blue"
                    st.set(x, DOME_Y + y, z, block)
            h = math.sqrt(max(0.0, r * r - d * d)) * 0.86
            inner = math.sqrt(max(0.0, r * r - min(r, d + 1.0) ** 2)) * 0.86
            for z in range(int(inner) - 1, int(h) + 1):
                if z < 0:
                    continue
                stripe = abs((ang + 90) % 15 - 7.5) < 1.0 and d > 8
                ring = z in (20, 21)
                st.set(x, DOME_Y + y, wall + z, "dome_glow" if ring else "dome_blue" if stripe else "dome")


def build_town(seed: int = 7) -> VoxelStage:
    rnd = random.Random(seed)
    st = VoxelStage("town")
    # 舗装: 中央に模様の入った石畳、両脇は暗い石
    for y in range(Y_NEAR, DOME_Y - DOME_R + 2):
        wide = HALF + 8 if y < Y_FAR else 46
        for x in range(-wide, wide):
            edge = abs(x + 0.5)
            if edge > HALF - 2 and y < Y_FAR:
                b = "pave_dark"
            elif edge > HALF - 3 and y < Y_FAR:
                b = "curb"
            elif (y // 2) % 6 == 0 or ((x + 8) // 4 + y // 4) % 2 == 0:
                b = "pave_warm"
            else:
                b = "pave_light"
            st.set(x, y, -1, b)
    # 両側の建物。隣と高さ・色が揃わないようにする
    for side in (-1, 1):
        y, prev = Y_NEAR, -1
        while y < Y_FAR - 6:
            width = rnd.choice([9, 10, 11, 13])
            i = rnd.randrange(len(STYLES))
            while i == prev:
                i = rnd.randrange(len(STYLES))
            prev = i
            _building(st, side, y, width, rnd.choice([1, 2, 2, 3, 3, 4]), STYLES[i], rnd)
            y += width
    for side in (-1, 1):
        for k, y in enumerate(range(Y_NEAR + 4, Y_FAR - 4, 9)):
            x = 6 if side > 0 else -7
            if k % 4 == (1 if side > 0 else 3):
                _tree(st, x, y, rnd)
            else:
                _lamp(st, x + 0.5, y)
    _dome(st)
    # ドット雲
    for _ in range(26):
        cx, cy, cz = rnd.randrange(-130, 130), rnd.randrange(60, 330), rnd.randrange(78, 120)
        for _ in range(rnd.randrange(3, 6)):
            dx, dy, w, d = rnd.randrange(-10, 10), rnd.randrange(-5, 5), rnd.randrange(8, 20), rnd.randrange(6, 12)
            st.box((cx + dx, cy + dy, cz), (cx + dx + w, cy + dy + d, cz + 4), "cloud")
    st.markers = {
        "street_center": (0.0, 0.0, 0.0),
        "corner_analyzer": (4.6, 6.0, 0.0),
        "parent_child": (-2.0, 12.0, 0.0),
        "hero_alone": (0.0, 20.0, 0.0),
    }
    return st
