"""ドット絵テクスチャをコードで生成する（numpy のみ、外部画像は使わない）。

色は sRGB の 0〜1。配列は [行(上から), 列, RGB]。
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass

import numpy as np

SIZE = 16


def rgb(hex_color: str) -> np.ndarray:
    s = hex_color.lstrip("#")
    return np.array([int(s[i:i + 2], 16) / 255 for i in (0, 2, 4)])


def rng_for(name: str) -> np.random.Generator:
    return np.random.default_rng(zlib.crc32(name.encode()))


def noise(name: str, base: str, amp: float = 0.10, levels: int = 5, coarse: float = 0.5) -> np.ndarray:
    """数段階の明るさだけを使う、マイクラ風のざらつき。"""
    r = rng_for(name)
    fine = r.random((SIZE, SIZE))
    big = np.kron(r.random((SIZE // 4, SIZE // 4)), np.ones((4, 4)))
    v = fine * (1 - coarse) + big * coarse
    v = (v - v.min()) / (v.max() - v.min())
    v = np.round(v * (levels - 1)) / (levels - 1)
    return np.clip(rgb(base)[None, None] * (1 + amp * (2 * v - 1))[..., None], 0, 1)


def bricks(name: str, base: str, mortar: str, bw: int = 8, bh: int = 4) -> np.ndarray:
    t = noise(name, base, 0.07)
    r = rng_for(name + "b")
    m = rgb(mortar)
    for row in range(SIZE // bh):
        shift = (row % 2) * bw // 2
        for col in range(-1, SIZE // bw + 1):
            x0 = col * bw + shift
            tone = 1 + (r.random() - 0.5) * 0.18
            for x in range(max(0, x0), min(SIZE, x0 + bw)):
                t[row * bh:(row + 1) * bh, x] *= tone
            if 0 <= x0 < SIZE:
                t[row * bh:(row + 1) * bh, x0] = m
        t[(row + 1) * bh - 1] = m
    return np.clip(t, 0, 1)


def tiles(name: str, base: str, n: int = 2, line: float = 0.80) -> np.ndarray:
    t = noise(name, base, 0.05)
    s = SIZE // n
    r = rng_for(name + "t")
    for i in range(n):
        for j in range(n):
            cell = t[i * s:(i + 1) * s, j * s:(j + 1) * s]
            cell *= 1 + (r.random() - 0.5) * 0.10
            cell[0, :] *= 1.06
            cell[:, 0] *= 1.06
            cell[-1, :] *= line
            cell[:, -1] *= line
    return np.clip(t, 0, 1)


def planks(name: str, base: str) -> np.ndarray:
    t = noise(name, base, 0.08, coarse=0.2)
    for row in range(4):
        t[row * 4 + 3] *= 0.70
        x = (5 + row * 7) % SIZE
        t[row * 4:row * 4 + 3, x] *= 0.78
    return t


def stripes(name: str, a: str, b: str, width: int = 4) -> np.ndarray:
    ta, tb = noise(name, a, 0.05), noise(name + "2", b, 0.05)
    mask = (np.arange(SIZE) // width) % 2 == 0
    return np.where(mask[None, :, None], ta, tb)


def window(name: str, frame: str, glass: str, lit: bool = False) -> np.ndarray:
    t = np.empty((SIZE, SIZE, 3))
    g = rgb(glass)
    for y in range(SIZE):
        t[y, :] = g * (1.10 - 0.25 * y / SIZE)
    if not lit:
        for y in range(SIZE):  # 斜めの反射
            for x in range(SIZE):
                if (x + y) % 16 in (5, 6, 9):
                    t[y, x] = np.clip(t[y, x] * 1.28 + 0.05, 0, 1)
    f = rgb(frame)
    t[0, :] = t[:, 0] = f * 1.1
    t[-1, :] = t[:, -1] = f * 0.8
    return np.clip(t, 0, 1)


def panel(name: str, base: str, seam: float = 0.72, rivets: bool = True) -> np.ndarray:
    t = noise(name, base, 0.035)
    t[0, :] *= 1.12
    t[:, 0] *= 1.12
    t[-1, :] *= seam
    t[:, -1] *= seam
    if rivets:
        for y, x in ((2, 2), (2, 13), (13, 2), (13, 13)):
            t[y, x] *= 0.62
    return np.clip(t, 0, 1)


def leaves(name: str, base: str) -> np.ndarray:
    t = noise(name, base, 0.28, levels=4, coarse=0.25)
    return t


def log_side(name: str, base: str) -> np.ndarray:
    r = rng_for(name)
    cols = 1 + (r.random(SIZE) - 0.5) * 0.35
    return np.clip(noise(name, base, 0.06) * cols[None, :, None], 0, 1)


@dataclass(frozen=True)
class BlockLook:
    side: np.ndarray
    top: np.ndarray | None = None
    roughness: float = 0.95
    metallic: float = 0.0
    emission: float = 0.0


def build_block_looks() -> dict[str, BlockLook]:
    b: dict[str, BlockLook] = {
        # 地面
        "pave_light": BlockLook(tiles("pave_light", "#cfcabd", 2, 0.90)),
        "pave_warm": BlockLook(tiles("pave_warm", "#c2ab92", 2, 0.90)),
        "pave_dark": BlockLook(tiles("pave_dark", "#939ca5", 2, 0.88)),
        "curb": BlockLook(tiles("curb", "#b4b8ba", 1, 0.7)),
        "grass": BlockLook(noise("grass", "#6fae45", 0.16)),
        "dirt": BlockLook(noise("dirt", "#86603f", 0.14)),
        # 壁
        "brick_red": BlockLook(bricks("brick_red", "#b4573f", "#d3bfae")),
        "brick_tan": BlockLook(bricks("brick_tan", "#cf9f63", "#e6d3b3")),
        "brick_teal": BlockLook(bricks("brick_teal", "#3f8f92", "#a9cfca")),
        "wall_white": BlockLook(noise("wall_white", "#eee9dd", 0.035)),
        "wall_yellow": BlockLook(noise("wall_yellow", "#f2c65a", 0.05)),
        "wall_coral": BlockLook(noise("wall_coral", "#ea8a6c", 0.05)),
        "wall_mint": BlockLook(noise("wall_mint", "#93d0b4", 0.05)),
        "wall_blue": BlockLook(noise("wall_blue", "#5f93cf", 0.05)),
        "trim_white": BlockLook(panel("trim_white", "#f5f1e8", 0.82, False)),
        "trim_dark": BlockLook(panel("trim_dark", "#4a4f5c", 0.75, False)),
        "trim_wood": BlockLook(planks("trim_wood", "#9a6b3f")),
        "roof": BlockLook(tiles("roof", "#6d7480", 2, 0.7)),
        # ガラス・金属
        "glass": BlockLook(window("glass", "#f4f1ea", "#6fb4dc"), roughness=0.18),
        "glass_dark": BlockLook(window("glass_dark", "#3d424e", "#3f7ba6"), roughness=0.18),
        "glass_lit": BlockLook(window("glass_lit", "#4a4038", "#ffd98a", True), emission=0.7),
        "metal": BlockLook(panel("metal", "#aab3bd"), roughness=0.45, metallic=0.4),
        "metal_dark": BlockLook(panel("metal_dark", "#525a68"), roughness=0.5, metallic=0.4),
        "dome": BlockLook(panel("dome", "#cfdae4", 0.90, False), roughness=0.5, metallic=0.1),
        "dome_blue": BlockLook(panel("dome_blue", "#3f8bd0", 0.88, False), roughness=0.4),
        "dome_glow": BlockLook(panel("dome_glow", "#7de8ff", 0.95, False), emission=1.6),
        # 布・植物
        "awning_red": BlockLook(stripes("awning_red", "#d9423b", "#f7f2ea")),
        "awning_blue": BlockLook(stripes("awning_blue", "#2f74c9", "#f7f2ea")),
        "awning_green": BlockLook(stripes("awning_green", "#3b9b5b", "#f7f2ea")),
        "log": BlockLook(log_side("log", "#6f4c2d")),
        "chalkboard": BlockLook(noise("chalkboard", "#2c6b52", 0.05)),
        "leaves": BlockLook(leaves("leaves", "#5a9a48")),
        "leaves_light": BlockLook(leaves("leaves_light", "#7dbb48")),
        "flower": BlockLook(leaves("flower", "#e8719a")),
        "cloud": BlockLook(np.ones((SIZE, SIZE, 3)) * 0.98, emission=0.25),
        "lamp": BlockLook(panel("lamp", "#fff0b8", 0.95, False), emission=1.2),
    }
    plain = {
        "turf_light": ("#78b84c", 0.10), "turf_dark": ("#62a340", 0.10), "line_white": ("#f1f3ee", 0.03),
        "track": ("#c4674a", 0.07), "concrete": ("#b9bec4", 0.05), "gravel": ("#8d7c69", 0.18), "dirt_dark": ("#6f5136", 0.14),
        "mob_green": ("#7fa877", 0.06), "mob_brown": ("#7a4f35", 0.06), "mob_orange": ("#e08a3c", 0.10), "mob_skin_a": ("#f0c9a8", 0.03),
        "mob_teal": ("#12a5a5", 0.06), "mob_navy": ("#43409a", 0.06), "mob_hair": ("#3a2618", 0.10), "mob_skin_b": ("#b5805f", 0.04),
        "water": ("#4fb3e8", 0.08), "ring_mat": ("#e9e4d6", 0.05),
    }
    for name, (base, amp) in plain.items():
        b[name] = BlockLook(noise(name, base, amp))
    for name, base in {
        "deck_a": "#d5d9dd", "deck_b": "#c3c9d0", "arena_a": "#59617a", "arena_b": "#4d546b", "arena_line": "#e8c65a",
        "arena_step": "#3c4462", "arena_step2": "#323957", "arena_roof": "#252b45",
    }.items():
        b[name] = BlockLook(tiles(name, base, 1, 0.86))
    for name, base in {"seat_blue": "#2f74c9", "seat_red": "#d9483f", "gold": "#e9b94a", "crate": "#b98a52"}.items():
        b[name] = BlockLook(panel(name, base, 0.75, name == "crate"), roughness=0.5 if name == "gold" else 0.9)
    for name, base in {"neon_cyan": "#5fe6ff", "neon_pink": "#ff6bd0", "neon_blue": "#4f7dff", "gate_light": "#fff6da"}.items():
        b[name] = BlockLook(panel(name, base, 0.95, False), emission=3.0 if name == "gate_light" else 1.6)
    b["planks_old"] = BlockLook(planks("planks_old", "#86705a"))
    b["roof_red"] = BlockLook(bricks("roof_red", "#a8433a", "#7d2f2a"))
    b["rust"] = BlockLook(stripes("rust", "#9c6242", "#7c4c36", 2))
    b["grass"] = BlockLook(b["dirt"].side, b["grass"].side)
    return b
