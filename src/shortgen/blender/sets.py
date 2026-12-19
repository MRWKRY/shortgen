"""大通り以外の舞台。どれもブロックを積んで作る。座標の考え方は大通りと同じ（手前が -y、奥が +y、Z が上）。

alley      路地のリング          リングの床 z=0.8、中心 (0, 6)
dome_front ドーム前の広場        ドームの壁は y≈110
homes      豪邸（左）とボロ家（右）  玄関前 (-9, 0) と (9, 0)
stadium    学校のスタジアム      フィールド z=0、デッキ z=3（y 8〜19）、客席 n 列目 y=20+2n・床 z=3+n
arena      ドーム内の闘技場      床 z=0、半径 12。客席がすり鉢状に囲む
"""

from __future__ import annotations

import math
import random

from shortgen.blender.town import DOME_R, DOME_Y, STYLES, _building, _dome, _lamp, _tree, build_town
from shortgen.blender.voxel import VoxelStage

DECK = 3


def _clouds(st: VoxelStage, rnd: random.Random, n: int = 22) -> None:
    for _ in range(n):
        cx, cy, cz = rnd.randrange(-130, 130), rnd.randrange(60, 330), rnd.randrange(78, 120)
        for _ in range(rnd.randrange(3, 6)):
            dx, dy, w, d = rnd.randrange(-10, 10), rnd.randrange(-5, 5), rnd.randrange(8, 20), rnd.randrange(6, 12)
            st.box((cx + dx, cy + dy, cz), (cx + dx + w, cy + dy + d, cz + 4), "cloud")


def person(st: VoxelStage, x: float, y: float, z: float, facing: int, kind: int, arms: float = 0.0, sit: bool = True) -> None:
    """遠くの観客（動かないブロック人形）。見た目は2種類のモブに合わせる。facing: 0 = -y 向き、1 = +y、2 = +x、3 = -x。"""
    shirt, pants, hair, skin = (
        ("mob_green", "mob_brown", "mob_orange", "mob_skin_a"), ("mob_teal", "mob_navy", "mob_hair", "mob_skin_b"),
    )[kind]

    def box(lx0, lx1, f0, f1, z0, z1, block) -> None:
        """lx は左右、f は前方向の範囲。"""
        c = {0: ((x + lx0, y - f1), (x + lx1, y - f0)), 1: ((x + lx0, y + f0), (x + lx1, y + f1)),
             2: ((x + f0, y + lx0), (x + f1, y + lx1)), 3: ((x - f1, y + lx0), (x - f0, y + lx1))}[facing]
        st.box((*c[0], z + z0), (*c[1], z + z1), block)

    h = 0.45 if sit else 0.68
    box(-0.22, 0.22, -0.1, 0.5 if sit else 0.12, h - 0.45 + (0.35 if sit else 0), h + (0.12 if sit else 0), pants)
    box(-0.22, 0.22, -0.11, 0.11, h + 0.1, h + 0.75, shirt)
    box(-0.2, 0.2, -0.2, 0.2, h + 0.75, h + 1.0, skin)
    box(-0.22, 0.22, -0.22, 0.22, h + 1.0, h + 1.2, hair)
    box(-0.22, 0.22, -0.22, -0.1, h + 0.75, h + 1.0, hair)
    for s in (-1, 1):
        a, b = sorted((s * 0.23, s * 0.42))
        if arms > 0.5:  # 両手を上げて応援
            box(a, b, -0.1, 0.1, h + 0.6, h + 1.35, skin)
        else:
            box(a, b, -0.1, 0.1, h + 0.1, h + 0.75, skin)


def build_alley() -> VoxelStage:
    """建物にはさまれた路地。中央にロープを張った小さなリング。"""
    rnd = random.Random(21)
    st = VoxelStage("alley")
    st.half = 7
    for y in range(-16, 34):
        for x in range(-9, 9):
            st.set(x, y, -1, "pave_dark" if (x * 3 + y * 5) % 11 else "curb")
    for side, order in ((-1, (1, 5, 3, 6)), (1, (2, 7, 0, 4))):
        y = -16
        for i, k in enumerate(order):
            _building(st, side, y, 12, (2, 3, 2, 3)[i], STYLES[k], rnd)
            y += 12
    # 突き当たりの塀と、その奥の街並み
    for x in range(-9, 9):
        for z in range(4):
            st.set(x, 24, z, "brick_tan" if z < 3 else "trim_white")
    _dome(st)
    _clouds(st, rnd)
    # リング
    x0, x1, y0, y1, top = -3.2, 3.2, 2.8, 9.2, 0.8
    st.box((x0, y0, 0), (x1, y1, top - 0.15), "planks_old")
    st.box((x0 - 0.1, y0 - 0.1, top - 0.15), (x1 + 0.1, y1 + 0.1, top), "ring_mat")
    for i, px in enumerate((x0, x1)):
        for j, py in enumerate((y0, y1)):
            st.box((px - 0.14, py - 0.14, top), (px + 0.14, py + 0.14, top + 1.5), "seat_red" if i == j else "seat_blue")
    for h, b in ((0.5, "awning_red"), (0.9, "trim_white"), (1.3, "seat_blue")):
        for py in (y0, y1):
            st.box((x0, py - 0.035, top + h), (x1, py + 0.035, top + h + 0.07), b)
        for px in (x0, x1):
            st.box((px - 0.035, y0, top + h), (px + 0.035, y1, top + h + 0.07), b)
    # 木箱・樽・街灯・電球の飾り
    for x, y, n in ((-6, 11, 2), (5, 13, 2), (-6, -2, 1), (5, -3, 2), (-5, 12, 1), (4, 14, 1)):
        for z in range(n):
            st.set(x, y, z, "crate")
    for x, y in ((-6, 4), (6, 8), (-6, 18), (6, 20)):
        _lamp(st, x, y)
    for yy in (0, 6, 12):
        for i in range(27):
            x = -6.5 + i * 0.5
            z = 6.2 - 1.3 * (1 - (x / 6.5) ** 2)
            st.box((x - 0.26, yy - 0.02, z), (x + 0.26, yy + 0.02, z + 0.04), "metal_dark")
            if i % 2:
                st.box((x - 0.09, yy - 0.09, z - 0.18), (x + 0.09, yy + 0.09, z), ("lamp", "neon_pink", "dome_glow")[i // 2 % 3])
    return st


def build_dome_front() -> VoxelStage:
    """巨大ドームの真下。外壁に大型スクリーンが3枚。"""
    st = build_town()
    st.name = "dome_front"
    front = DOME_Y - DOME_R
    for name, x, w, h, z in (("screen_c", 0, 22, 11, 15), ("screen_l", -23, 14, 8, 13), ("screen_r", 23, 14, 8, 13)):
        y = front - 2.5 + (abs(x) / 23) ** 2 * 5.0
        st.box((x - w / 2 - 0.6, y, z - 0.6), (x + w / 2 + 0.6, y + 1.2, z + h + 0.6), "metal_dark")
        st.box((x - w / 2 - 0.6, y - 0.1, z - 1.0), (x + w / 2 + 0.6, y + 1.2, z - 0.6), "neon_cyan")
        st.screen(name, (x - w / 2, y - 0.12, z), (x + w / 2, y, z + h), 110 if w > 20 else 70, "#ffd45e" if w > 20 else "#7ff4ff")
        for sx in (-1, 1):
            st.box((x + sx * w * 0.3 - 0.4, y + 0.3, 0), (x + sx * w * 0.3 + 0.4, y + 1.1, z - 0.6), "metal")
    for name, text in (("screen_c", "WELCOME"), ("screen_l", "DOME"), ("screen_r", "DOME")):  # プランで指定が無いときの表示
        st.panels[name](text)
    for sx in (-1, 1):  # 入口の脇の旗
        for k in range(3):
            x = sx * (8 + k * 3)
            st.box((x - 0.08, front - 8, 0), (x + 0.08, front - 7.84, 7), "metal_dark")
            st.box((x + 0.08, front - 7.96, 4.6), (x + 1.6, front - 7.88, 6.9), ("seat_red", "gold", "seat_blue")[k])
    return st


def _mansion(st: VoxelStage, cx: int, y: int) -> None:
    w, h, d = 9, 9, 8
    for x in range(cx - w, cx + w + 1):
        for z in range(h):
            st.set(x, y, z, "trim_white" if z in (0, 4, h - 1) else "wall_white")
        for yy in range(y + 1, y + d):
            if x in (cx - w, cx + w):
                for z in range(h):
                    st.set(x, yy, z, "wall_white")
            st.set(x, yy, h - 1, "roof_red")
    for i in range(5):  # 切妻の屋根
        for x in range(cx - w - 1 + i * 2, cx + w + 2 - i * 2):
            for yy in (y - 1, y, y + 1):
                st.set(x, yy, h + i, "roof_red")
    for x in (cx - 7, cx - 4, cx + 4, cx + 7):  # 窓（金の縁）
        for z0 in (1, 5):
            st.box((x - 0.2, y - 0.16, z0 - 0.2), (x + 1.2, y - 0.02, z0 + 2.2), "gold")
            for z in (z0, z0 + 1):
                st.set(x, y, z, None)
                st.box((x, y + 0.1, z), (x + 1, y + 0.2, z + 1), "glass_lit")
    for x in (cx - 1, cx, cx + 1):  # 大扉
        for z in range(3):
            st.set(x, y, z, None)
            st.box((x, y + 0.15, z), (x + 1, y + 0.3, z + 1), "trim_wood")
    st.box((cx - 1.2, y - 0.1, 3), (cx + 2.2, y + 0.1, 3.3), "gold")
    for x in (cx - 3, cx + 3):  # 円柱と玄関の屋根
        st.box((x + 0.1, y - 2.9, 0), (x + 0.9, y - 2.1, 4), "trim_white")
        st.box((x - 0.1, y - 3.1, 0), (x + 1.1, y - 1.9, 0.4), "gold")
        st.box((x - 0.1, y - 3.1, 3.7), (x + 1.1, y - 1.9, 4), "gold")
    st.box((cx - 3.4, y - 3.3, 4), (cx + 4.4, y, 4.5), "trim_white")
    st.box((cx - 3.5, y - 3.4, 4.5), (cx + 4.5, y, 4.65), "gold")
    for i in range(2):
        st.box((cx - 3 - i * 0.4, y - 3.4 - i * 0.5, 0), (cx + 4 + i * 0.4, y - 2.9, 0.3 - i * 0.15), "trim_white")
    for x in range(cx - w, cx + w + 1):  # 生け垣
        if abs(x - cx) > 4:
            st.box((x, y - 5, 0), (x + 1, y - 4.2, 0.9), "leaves")
            if x % 2:
                st.box((x + 0.2, y - 5.05, 0.6), (x + 0.6, y - 4.9, 0.95), "flower")


def _shack(st: VoxelStage, cx: int, y: int, rnd: random.Random) -> None:
    for x in range(cx - 4, cx + 5):
        for z in range(4):
            if (x, z) in ((cx - 3, 3), (cx + 3, 1), (cx + 4, 3)) or (abs(x - cx) <= 0 and z < 3):
                continue  # 壁の穴と、戸の無い入口
            st.set(x, y, z, "planks_old" if rnd.random() < 0.8 else "trim_wood")
        for yy in range(y + 1, y + 6):
            if x in (cx - 4, cx + 4):
                for z in range(3):
                    st.set(x, yy, z, "planks_old")
        st.set(x, y + 6, 0, "planks_old")
    st.box((cx, y + 2, 0), (cx + 1, y + 2.2, 3), "metal_dark")
    for x in (cx - 3, cx + 2):  # ひびの入った窓に板を打ち付ける
        st.box((x, y - 0.06, 1.2), (x + 1.2, y - 0.01, 2.3), "glass_dark")
        st.box((x - 0.2, y - 0.16, 1.5), (x + 1.4, y - 0.06, 1.75), "trim_wood")
        st.box((x - 0.1, y - 0.16, 1.95), (x + 1.3, y - 0.06, 2.15), "planks_old")
    for i in range(10):  # 傾いて穴の開いたトタン屋根
        x = cx - 5 + i * 1.1
        if i == 6:
            continue
        st.box((x, y - 1, 4.0 + i * 0.10), (x + 1.1, y + 6, 4.2 + i * 0.10), "rust" if i % 3 else "metal")
    st.box((cx + 2.6, y + 2, 4.5), (cx + 3.1, y + 2.5, 6.0), "rust")
    for x, yy, b, s in (
        (cx - 4, y - 2, "crate", 0.9), (cx - 3, y - 2.4, "crate", 0.6), (cx + 4, y - 1.8, "rust", 0.8), (cx + 5, y - 2.6, "crate", 0.7),
        (cx + 3.4, y - 3.2, "metal", 0.35), (cx - 5, y - 3.4, "rust", 0.4),
    ):
        st.box((x, yy, 0), (x + s, yy + s, s), b)
    for x in range(cx - 8, cx + 8):  # 折れた柵
        if abs(x - cx) > 3 and rnd.random() < 0.75:
            st.box((x + 0.3, y - 5, 0), (x + 0.5, y - 4.85, rnd.uniform(0.4, 1.0)), "planks_old")


def build_homes() -> VoxelStage:
    rnd = random.Random(33)
    st = VoxelStage("homes")
    for y in range(-30, 60):
        for x in range(-34, 34):
            if x < 0:
                b = "pave_light" if abs(x + 9) <= 2 and y < 6 else "turf_light" if (x // 2 + y // 2) % 2 else "turf_dark"
            else:
                b = "dirt" if (x // 2 * 7 + y // 2 * 3) % 5 else "dirt_dark"
            st.set(x, y, -1, b)
    _mansion(st, -10, 8)
    _shack(st, 9, 7, rnd)
    for y in range(-6, 14):  # 境目の塀: 豪邸側だけ立派
        st.box((-0.3, y, 0), (0.3, y + 1, 1.8), "trim_white")
        st.box((-0.4, y, 1.8), (0.4, y + 1, 2.0), "gold")
    for x, y in ((-18, 2), (-20, 12), (-3, 3)):
        _tree(st, x, y, rnd)
    # 噴水
    st.box((-16.5, -1.5, 0), (-13.5, 1.5, 0.5), "trim_white")
    st.box((-16.2, -1.2, 0.5), (-13.8, 1.2, 0.55), "water")
    st.box((-15.3, -0.3, 0.5), (-14.7, 0.3, 1.6), "gold")
    st.box((-15.7, -0.7, 1.5), (-14.3, 0.7, 1.65), "water")
    # 枯れ木
    st.fill((17, 4, 0), (17, 4, 4), "log")
    for x, y, z in ((16, 4, 3), (18, 4, 4), (15, 4, 4), (19, 4, 5)):
        st.set(x, y, z, "log")
    # 遠くの街並み: 左は高いビル、右は低い家
    for x in range(-34, 34, 5):
        h = rnd.randrange(9, 17) if x < 0 else rnd.randrange(3, 7)
        wall = rnd.choice(("wall_blue", "wall_mint", "brick_teal", "wall_coral") if x < 0 else ("brick_tan", "planks_old", "brick_red"))
        st.fill((x, 34, 0), (x + 4, 35, h), wall)
        for z in range(2, h, 3):
            for xx in (x + 1, x + 3):
                st.set(xx, 34, z, "glass_lit" if rnd.random() < 0.3 else "glass")
    _dome(st)
    _clouds(st, rnd)
    return st


def build_stadium() -> VoxelStage:
    rnd = random.Random(5)
    st = VoxelStage("stadium")
    st.floor = lambda x, y: min(float(DECK), max(0.0, (y - 2) * 0.5))
    half_x, near, far = 22, -26, 2   # フィールドの範囲
    for y in range(near - 18, 64):
        for x in range(-44, 44):
            b = "concrete"
            if abs(x + 0.5) < half_x and near <= y < far:
                b = "turf_light" if ((y - near) // 4) % 2 else "turf_dark"
                if abs(x + 0.5) > half_x - 1 or y in (near, far - 1) or y == -12:
                    b = "line_white"
                elif abs(math.hypot(x + 0.5, y + 11.5) - 5) < 0.55:
                    b = "line_white"
            elif abs(x + 0.5) < half_x + 4 and near - 4 <= y < far + 3:
                b = "track"
            st.set(x, y, -1, b)
    # デッキ（観客席の前の広い通路）と、フィールドから上がる階段
    st.fill((-24, 8, 0), (24, 19, DECK - 2), "concrete")
    for x in range(-24, 25):
        for y in range(8, 20):
            st.set(x, y, DECK - 1, "deck_a" if (x // 2 + y // 2) % 2 else "deck_b")
    for x in range(-24, 25):  # デッキの縁と手すり
        st.box((x, 7.8, DECK - 0.25), (x + 1, 8.0, DECK + 0.02), "neon_cyan" if abs(x) > 3 else "trim_white")
        if abs(x + 0.5) > 3.6:
            st.box((x, 8.05, DECK), (x + 1, 8.12, DECK + 0.75), "glass")
            st.box((x, 8.0, DECK + 0.75), (x + 1, 8.17, DECK + 0.85), "metal")
    for i in range(12):
        st.box((-3, 2 + i * 0.5, 0), (4, 8, (i + 1) * 0.25), "curb" if i % 2 else "trim_white")
    for x in (-3.3, 4.0):
        st.box((x, 2, 0), (x + 0.3, 8, 0.3), "metal")
        for i in range(7):
            st.box((x + 0.1, 2 + i, i * 0.5), (x + 0.2, 2.1 + i, i * 0.5 + 1.0), "metal")
    # 主役側の観客席（8列）。中央 x=-1〜1 は通路の階段
    rows = 8
    for n in range(rows):
        y, z = 20 + 2 * n, DECK + n
        st.fill((-24, y, 0), (24, y + 1, z - 1), "concrete")
        for x in range(-24, 25):
            if -2 <= x <= -1:
                st.box((x, y - 0.5, z - 1), (x + 1, y, z - 0.5), "trim_white")
                continue
            st.box((x + 0.06, y + 1.05, z), (x + 0.94, y + 1.75, z + 0.45), "seat_blue" if (x // 6) % 2 else "seat_red")
            st.box((x + 0.06, y + 1.72, z), (x + 0.94, y + 1.84, z + 1.0), "seat_blue" if (x // 6) % 2 else "seat_red")
            if n >= 4 and not (abs(x) < 5 and n < 7) and rnd.random() < 0.72:  # 後ろの列は動かない観客
                person(st, x + 0.5, y + 1.3, z, 0, rnd.randrange(2), rnd.random())
    top = DECK + rows
    for x in range(-24, 25):  # 最上段の壁と屋根
        for z in range(0, top + 6):
            st.set(x, 36, z, "wall_blue" if z < top + 4 else "trim_white")
    st.box((-25, 29, top + 6), (26, 37, top + 6.6), "trim_white")
    st.box((-25, 28.6, top + 5.6), (26, 29, top + 6.7), "neon_cyan")
    for x in range(-24, 25, 8):
        st.box((x, 35.4, top), (x + 0.5, 36, top + 6), "metal")
    # 向かい側と左右の観客席
    for n in range(6):
        y, z = near - 6 - 2 * n, 1 + n
        st.fill((-26, y - 1, 0), (25, y, z - 1), "concrete")
        for x in range(-26, 26):
            st.box((x + 0.06, y - 0.8, z), (x + 0.94, y - 0.1, z + 0.45), "seat_red" if (x // 6) % 2 else "gold")
            if rnd.random() < 0.7:
                person(st, x + 0.5, y - 0.4, z, 1, rnd.randrange(2), rnd.random())
        for side in (-1, 1):
            xx = 27 + 2 * n
            lo, hi = (xx, xx + 1) if side > 0 else (-xx - 2, -xx - 1)
            st.fill((lo, near - 4, 0), (hi, 5, z - 1), "concrete")
            for yy in range(near - 4, 6):
                cx = side * (xx + 1)
                if rnd.random() < 0.6:
                    person(st, cx, yy + 0.5, z, 3 if side > 0 else 2, rnd.randrange(2), rnd.random())
    for x in range(-26, 26):
        for z in range(0, 10):
            st.set(x, near - 19, z, "wall_blue" if z < 8 else "trim_white")
    # 大型ボードと照明塔
    st.box((-9, near - 18.4, 8.4), (9, near - 17.4, 16.8), "metal_dark")
    st.screen("board", (-8.5, near - 17.4, 8.9), (8.5, near - 17.25, 16.3), 110, "#7ff4ff", face="back")
    for sx in (-1, 1):
        for y in (near - 16, 33):
            x = sx * 29
            st.box((x - 0.4, y - 0.4, 0), (x + 0.4, y + 0.4, 24), "metal")
            st.box((x - 2.5, y - 0.5, 22), (x + 2.5, y + 0.5, 26), "metal_dark")
            for i in range(4):
                for k in range(2):
                    st.box((x - 2.2 + i * 1.2, y - 0.6, 22.4 + k * 1.8), (x - 1.3 + i * 1.2, y + 0.6, 23.6 + k * 1.8), "lamp")
    # 入場ゲート（デッキの左端）。奥は明るい外
    gx = -13
    for y in range(8, 20):
        for z in range(DECK, DECK + 8):
            inside = 11 <= y <= 16 and z < DECK + 5
            for x in (gx - 1, gx):
                st.set(x, y, z, None if inside else "wall_blue" if z < DECK + 6 else "trim_white")
    for y0, y1, z0, z1 in ((10.7, 11, 0, 5.3), (17, 17.3, 0, 5.3), (10.7, 17.3, 5, 5.3)):
        st.box((gx + 1, y0, DECK + z0), (gx + 1.2, y1, DECK + z1), "gold")
    st.screen("gate", (gx + 1.0, 11.2, DECK + 5.5), (gx + 1.15, 16.8, DECK + 7.2), 60, "#ffd45e", face="left")
    for x in range(-24, gx - 1):
        for z in range(DECK, DECK + 6):
            for y in (9, 18):
                st.set(x, y, z, "concrete")
    st.box((-23.5, 10, DECK), (-23.2, 18, DECK + 6), "gate_light")
    # デッキの右端の壁
    for y in range(8, 20):
        for z in range(DECK, DECK + 5):
            st.set(14, y, z, "wall_blue" if z < DECK + 4 else "trim_white")
    for y in (10, 14, 18):
        st.box((13.6, y - 0.5, DECK + 1), (14, y + 0.5, DECK + 3.4), "seat_red")
        st.box((13.5, y - 0.3, DECK + 1.6), (13.6, y + 0.3, DECK + 2.8), "gold")
    st.panels["board"]("A VS B")  # プランで指定が無いカットでの表示
    st.panels["gate"]("ENTRANCE")
    # 時間割ボード（フィールドの脇）
    for x in (10.7, 15.1):
        st.box((x, 0.3, 0), (x + 0.2, 0.5, 1.2), "metal_dark")
    st.box((10.5, 0.25, 1.1), (15.5, 0.5, 4.1), "trim_wood")
    st.screen("timetable", (10.65, 0.15, 1.25), (15.35, 0.25, 3.95), 150, "#f4f7e8", bg="#1d4a3a")
    _dome(st)
    _clouds(st, rnd)
    return st


def build_arena() -> VoxelStage:
    """ドームの中。すり鉢状の客席と、正面の大スクリーン。"""
    rnd = random.Random(9)
    st = VoxelStage("arena")
    floor, rows = 12, 11
    outer = floor + 2 + rows * 2
    for x in range(-outer - 1, outer + 1):
        for y in range(-outer - 1, outer + 1):
            d = math.hypot(x + 0.5, y + 0.5)
            if d < floor:
                b = "arena_line" if abs(d - 9) < 0.5 or d < 1.2 else "arena_a" if (x // 3 + y // 3) % 2 else "arena_b"
                st.set(x, y, -1, b)
            elif d < floor + 1.2:
                for z in range(-1, 3):
                    st.set(x, y, z, "metal_dark" if z < 2 else "neon_cyan")
            elif d < outer:
                n = int((d - floor - 1.2) // 2)
                z = 2 + n
                for zz in (z, z - 1):
                    st.set(x, y, zz, "arena_step" if n % 2 else "arena_step2")
            elif d < outer + 1.3:
                for z in range(0, 22):
                    st.set(x, y, z, "neon_pink" if z == 17 else "arena_step2")
    for n in range(rows):  # 観客。中心を向く（4方向）
        rad = floor + 2.3 + 2 * n
        count = int(2 * math.pi * rad / 1.0)
        for i in range(count):
            a = 2 * math.pi * i / count
            x, y = rad * math.sin(a), -rad * math.cos(a)
            if rnd.random() < 0.22:
                continue
            facing = (1 if y < 0 else 0) if abs(y) > abs(x) else (2 if x < 0 else 3)
            person(st, x, y, 3 + n, facing, rnd.randrange(2), rnd.random() * 1.3, sit=False)
    # 天井: 暗い半球に光る骨組み
    r = outer + 2
    for x in range(-r, r + 1):
        for y in range(-r, r + 1):
            d = math.hypot(x, y)
            if d > r:
                continue
            h, inner = math.sqrt(max(0.0, r * r - d * d)) * 0.5, math.sqrt(max(0.0, r * r - min(r, d + 1) ** 2)) * 0.5
            ang = math.degrees(math.atan2(x, -y))
            rib = abs((ang + 180) % 30 - 15) < 1.4 and d > 6
            for z in range(int(inner), int(h) + 1):
                st.set(x, y, 21 + z, "neon_blue" if rib or abs(d - 20) < 0.6 else "arena_roof")
    # 正面の大スクリーンと、左右の小さい画面
    y = 25.5
    st.box((-11, y, 13.4), (11, y + 1, 24), "metal_dark")
    st.box((-11, y - 0.2, 13.0), (11, y + 1, 13.4), "neon_pink")
    st.screen("money", (-10.4, y - 0.15, 14), (10.4, y, 23.4), 100, "#ffd45e")
    st.panels["money"]("BATTLE")
    # 照明
    for i in range(12):
        a = 2 * math.pi * i / 12
        x, yy = 15 * math.sin(a), 15 * math.cos(a)
        st.box((x - 1, yy - 1, 33), (x + 1, yy + 1, 33.6), "lamp")
    st.indoor = True
    return st


def build_custom(name: str, data: dict) -> VoxelStage:
    """assets/stages/*.yaml に書かれた自作の舞台。"""
    rnd = random.Random(name)
    st = VoxelStage(name)
    g = data["ground"]
    x0, y0, x1, y1 = (int(v) for v in g["area"])
    for x in range(x0, x1):
        for y in range(y0, y1):
            st.set(x, y, -1, g["block2"] if g.get("block2") and (x // 2 + y // 2) % 2 else g["block"])
    for *b, block in data.get("blocks") or []:
        if all(float(v).is_integer() for v in b):  # 整数どうしなら、継ぎ目の陰りが付く本物のブロックにする
            x0, y0, z0, x1, y1, z1 = (int(v) for v in b)
            st.fill((x0, y0, z0), (x1 - 1, y1 - 1, z1 - 1), block)
        else:
            st.box(b[:3], b[3:], block)
    for x, y in data.get("trees") or []:
        _tree(st, int(x), int(y), rnd)
    for x, y in data.get("lamps") or []:
        _lamp(st, x, y)
    for key, s in (data.get("screens") or {}).items():
        st.screen(key, s["lo"], s["hi"], int(s.get("dots", 90)), s.get("color", "#ffd45e"), bg=s.get("bg", "#0c1420"))
        st.panels[key](s.get("text", ""))
    if data.get("dome"):
        _dome(st)
    if data.get("clouds", True):
        _clouds(st, rnd)
    return st


BUILDERS = {
    "town": build_town, "alley": build_alley, "dome_front": build_dome_front, "homes": build_homes,
    "stadium": build_stadium, "arena": build_arena,
}
