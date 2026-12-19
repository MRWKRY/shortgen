"""最初から入っている仮スキン（主人公・通行人など）を描く。校長は draw_principal.py。

python tools/draw_placeholders.py  →  assets/skins/placeholder_*.png と .face.json
"""

from __future__ import annotations

import json
import random
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "assets" / "skins"

# skin 肌 / hair 髪 / eye 瞳 / top 上着 / accent 差し色 / legs 脚 / shoes 靴 / sleeve 袖の長さ(ドット) / long 後ろ髪の長さ / hat 帽子の色
PEOPLE = {
    "hero": dict(skin="#e8b894", hair="#2b3a63", eye="#2f7fb8", top="#2f8fa3", accent="#f2efe6", legs="#3b3f4e", shoes="#e9e6dd", sleeve=10, front="hoodie"),
    "star": dict(skin="#f0c6a4", hair="#7a3fa0", eye="#2c9a6b", top="#e9b83a", accent="#fff6dc", legs="#4a2f66", shoes="#3a2533", sleeve=9, long=9, front="jacket"),
    "mother": dict(skin="#e3b18c", hair="#8a4b2c", eye="#5a3a24", top="#5f9a6e", accent="#f3ead2", legs="#d9c9a4", shoes="#7a5238", sleeve=11, long=3, front="jacket"),
    "child": dict(skin="#f2c9a6", hair="#b5672e", eye="#3b6fb0", top="#d94f43", accent="#f7f1e2", legs="#3f62a8", shoes="#f2c53d", sleeve=4, hat="#f2c53d", front="stripes"),
    "mystery": dict(skin="#5b6172", hair="#23263a", eye="#e8f6ff", top="#33305a", accent="#6f68b8", legs="#24223d", shoes="#15141f", sleeve=12, hat="#23213c", front="coat", shades=True),
    "idol": dict(skin="#f4cfae", hair="#f08a3c", eye="#b0395f", top="#fbf3ee", accent="#f2688a", legs="#f2688a", shoes="#fbf3ee", sleeve=3, long=5, front="star", bare_leg=4),
    "rich": dict(skin="#d9a27a", hair="#d9d4cc", eye="#3d2c22", top="#6a2f7d", accent="#f0c24b", legs="#3b2148", shoes="#1d1622", sleeve=11, hat="#3b2148", front="jacket", moustache=True),
    "poor": dict(skin="#d8a480", hair="#6a5a3c", eye="#3d3226", top="#a78f62", accent="#5f87a0", legs="#7d6a4c", shoes="#d8a480", sleeve=6, front="patches", messy=True),
    "mob_a": dict(skin="#c98f66", hair="#1f1b22", eye="#2a211d", top="#e07b39", accent="#f4ead8", legs="#4f5a66", shoes="#2b2d33", sleeve=5, front="stripes"),
    "mob_b": dict(skin="#efc3a0", hair="#4c2f25", eye="#3f5d46", top="#8db4dd", accent="#ffffff", legs="#7b3346", shoes="#33262a", sleeve=8, long=2, front="jacket"),
}


def rgb(color: str) -> tuple[int, ...]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def png(img: list[list[list[int]]]) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    raw = b"".join(b"\0" + bytes(v for px in row for v in px) for row in img)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def draw(name: str, p: dict) -> list[list[list[int]]]:
    img = [[[0, 0, 0, 0] for _ in range(64)] for _ in range(64)]
    rng = random.Random(name)

    def fill(x: int, y: int, w: int, h: int, color: str, shade: float = 1.0, grain: float = 0.08) -> None:
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                k = shade * (1 + (rng.random() - 0.5) * grain)
                img[yy][xx] = [*(max(0, min(255, int(c * k))) for c in rgb(color)), 255]

    skin, hair, top, accent = p["skin"], p["hair"], p["top"], p["accent"]
    # 頭（右・正面・左・後ろ・上・下）
    fill(0, 8, 32, 8, skin)
    fill(8, 0, 8, 8, hair)
    fill(16, 0, 8, 8, skin, 0.82)
    fill(0, 8, 8, 4, hair), fill(16, 8, 8, 4, hair)
    fill(0, 12, 4, 3, hair, 0.92), fill(20, 12, 4, 3, hair, 0.92)
    fill(24, 8, 8, 7, hair, 0.95)
    fill(8, 8, 8, 2, hair)
    for x, h in enumerate((3, 1, 2, 0, 1, 2, 1, 3) if not p.get("messy") else (2, 4, 0, 2, 1, 0, 3, 1)):
        if h:
            fill(8 + x, 10, 1, h - 1 or 1, hair, 0.95)
    if p.get("shades"):
        fill(8, 12, 8, 2, "#101018", grain=0)
        fill(9, 12, 2, 1, p["eye"], grain=0), fill(13, 12, 2, 1, p["eye"], grain=0)
    else:
        for x in (9, 13):
            fill(x, 12, 2, 1, "#f7f4ee", grain=0)
        fill(10, 12, 1, 1, p["eye"], grain=0), fill(13, 12, 1, 1, p["eye"], grain=0)
        fill(9, 11, 2, 1, hair, 0.8), fill(13, 11, 2, 1, hair, 0.8)
        fill(11, 14, 2, 1, "#b06a5c", grain=0)
    if p.get("moustache"):
        fill(10, 13, 4, 1, hair, 1.05)
    # 胴（右・正面・左・後ろ・上・下）
    fill(16, 20, 24, 12, top)
    fill(16, 31, 24, 1, top, 0.8)
    fill(20, 16, 8, 4, top), fill(28, 16, 8, 4, p["legs"], 0.8)
    style = p["front"]
    if style == "hoodie":
        fill(20, 20, 8, 2, top, 0.8), fill(23, 20, 2, 1, skin)
        fill(22, 21, 1, 4, accent, grain=0), fill(25, 21, 1, 4, accent, grain=0)
        fill(21, 27, 6, 3, top, 0.86)
        fill(32, 20, 8, 4, top, 0.84)
    elif style == "jacket":
        fill(23, 20, 2, 11, accent), fill(22, 20, 4, 3, accent)
        fill(22, 23, 1, 8, top, 0.82), fill(25, 23, 1, 8, top, 0.82)
    elif style == "stripes":
        for y in range(21, 31, 3):
            fill(16, y, 24, 1, accent)
    elif style == "coat":
        fill(23, 20, 2, 12, accent, 0.7), fill(20, 20, 8, 1, accent)
    elif style == "star":
        for x, y, w in ((23, 22, 2), (21, 23, 6), (22, 24, 4), (22, 25, 1), (25, 25, 1)):
            fill(x, y, w, 1, accent, grain=0)
        fill(16, 29, 24, 3, accent)
    elif style == "patches":
        fill(21, 22, 3, 3, accent), fill(25, 27, 2, 3, "#8a5f52"), fill(34, 24, 3, 3, accent)
    # 腕と脚
    for x, y in ((40, 16), (32, 48)):
        fill(x, y + 4, 16, 12, skin)
        fill(x, y + 4, 16, p["sleeve"], top, 0.96)
        fill(x, y + 3 + p["sleeve"], 16, 1, accent if style != "coat" else top, 0.9)
        fill(x + 4, y, 4, 4, top), fill(x + 8, y, 4, 4, skin if p["sleeve"] < 12 else top, 0.85)
    for x, y in ((0, 16), (16, 48)):
        fill(x, y + 4, 16, 12, p["legs"])
        if p.get("bare_leg"):
            fill(x, y + 8, 16, p["bare_leg"], skin)
        fill(x, y + 14, 16, 2, p["shoes"])
        fill(x + 4, y, 4, 4, p["legs"]), fill(x + 8, y, 4, 4, p["shoes"], 0.8)
    if p.get("bare_leg"):  # ふわりと広がるスカート（外側のレイヤー）
        fill(0, 36, 16, 4, accent), fill(0, 52, 16, 4, accent)
    if style == "coat":
        fill(0, 36, 16, 8, top, 0.9), fill(0, 52, 16, 8, top, 0.9)
    # 外側のレイヤー: 帽子と後ろ髪
    if p.get("hat"):
        fill(40, 0, 8, 8, p["hat"])
        fill(32, 8, 32, 3, p["hat"])
        fill(32, 10, 32, 1, accent if name != "child" else p["hat"], 0.85)
    if p.get("long"):
        n = p["long"]
        fill(56, 8, 8, 8, hair), fill(32, 8, 3, 8, hair), fill(53, 8, 3, 8, hair)
        fill(32, 36, 8, min(n, 12), hair, 0.95)
    # 口とまぶたの色見本（顔のデータが使う、余白の点）
    for x, c in ((1, "#4a1d1c"), (3, skin), (5, hair)):
        fill(x, 1, 1, 1, c, grain=0)
    return img


def face(p: dict) -> list[dict]:
    """口とまぶた。大きさ0で置き、形ごとに (横半分, 上, 下) だけ広がる。単位はドット。"""
    def quad(cx: float, z: float, y: float, uv: int, shapes: dict[str, tuple[float, float, float]]) -> dict:
        signs = [(-1, 1), (1, 1), (1, -1), (-1, -1)]
        return {"base": [[cx, y, z]] * 4, "uv": [uv, 1],
                "shapes": {k: [[sx * w, 0, up if sz > 0 else -down] for sx, sz in signs] for k, (w, up, down) in shapes.items()}}

    out = [quad(0, 1.4, -4.03, 1, {"a": (1.0, .45, .75), "i": (1.2, .18, .18), "u": (.5, .3, .3), "e": (1.0, .28, .35), "o": (.7, .45, .55)})]
    if not p.get("shades"):
        for cx in (-2, 2):
            out += [quad(cx, 4, -4.02, 3, {"blink": (1.0, 0, 1.0)}), quad(cx, 3.2, -4.03, 5, {"blink": (1.0, 0, .2)})]
    return out


for key, person in PEOPLE.items():
    OUT.joinpath(f"placeholder_{key}.png").write_bytes(png(draw(key, person)))
    if not key.startswith("mob") and key != "mystery":  # 口の無い人は、話す間うなずく
        OUT.joinpath(f"placeholder_{key}.face.json").write_text(json.dumps(face(person)), encoding="utf-8")
print(f"仮スキン {len(PEOPLE)} 人分を書き出しました: {OUT}")
