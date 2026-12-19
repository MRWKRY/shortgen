"""校長のスキン（スーツ・眼鏡・白髪まじりの中年男性）を描く。

python tools/draw_principal.py  →  assets/skins/principal.png と principal.face.json
"""

from __future__ import annotations

import json
import random
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "assets" / "skins"
C = {
    "s": "#dba985", "S": "#c48f6d", "n": "#d09a76", "l": "#a9695a",           # 肌・影・鼻・唇
    "h": "#4a484b", "H": "#39373b", "g": "#85848a", "w": "#c9c8cd",           # 髪・白髪
    "W": "#f4f2ee", "e": "#2c2320", "F": "#17181d", "f": "#8d7a45",           # 白目・瞳・眼鏡
    "j": "#2d3650", "J": "#242b41", "k": "#3c476a", "b": "#b79a52",           # 上着・影・襟・ボタン
    "c": "#eef0f2", "t": "#9c2a38", "T": "#7a1e2b", "p": "#e9d9a8",           # シャツ・ネクタイ・胸ポケット
    "q": "#262d42", "Q": "#313a55", "x": "#1b1412", "X": "#33251f",           # ズボン・靴
}
img = [[[0, 0, 0, 0] for _ in range(64)] for _ in range(64)]
rng = random.Random(3)


def put(x: int, y: int, rows: list[str]) -> None:
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch == ".":
                continue
            grain = 1.0 if ch in "WeFtTclb" else 1 + (rng.random() - 0.5) * 0.07
            img[y + dy][x + dx] = [*(min(255, int(int(C[ch][i:i + 2], 16) * grain)) for i in (1, 3, 5)), 255]


# 頭: 右側面・正面・左側面・後ろ、上・下
put(8, 8, ["hhghwghh", "hhghwghg", "gwssssgw", "gggssggg", "sWesseWs", "SssnnssS", "sSsllsSs", "SssssssS"])
put(0, 8, ["hhhghhgh", "hhhghhgg", "hhhgghgw", "HhhgggwS", "Hhhgswss", "HhhgSsss", "HHhSssss", "SSSSssss"])
put(16, 8, ["hghhghhh", "gghhghhh", "wghgghhh", "SwggghhH", "sswsghhH", "sssSghhH", "ssssShHH", "ssssSSSS"])
put(24, 8, ["hhghhghh", "hhghhghh", "hhghhghh", "hhHhhHhh", "HhHhhHhH", "HhHhhHhH", "gHHHHHHg", "SSSSSSSS"])
put(8, 0, ["hhghwghh"] * 8)
put(16, 0, ["SSSSSSSS"] * 8)
# 上着・シャツ・ネクタイ
put(20, 20, ["kccttcck", "jkcttckj", "jkcTtckj", "jjkttkpp", "jjkTtkjj", "jjjkkjjj", "jjjbjjjj", "jjjJjjjj", "jjjbjjjj", "jjjJjjjj", "jjjJjjjj", "JJJJJJJJ"])
put(32, 20, ["kkkkkkkk"] + ["jjjjjjjj"] * 10 + ["JJJJJJJJ"])
put(16, 20, ["jjjj"] * 10 + ["jjjj", "JJJJ"])
put(28, 20, ["jjjj"] * 10 + ["jjjj", "JJJJ"])
put(20, 16, ["jjjjjjjj", "jjkkkkjj", "jkcccckj", "jkcssckj"])
put(28, 16, ["JJJJJJJJ"] * 4)
arm = ["jjjj"] * 8 + ["JJJJ", "cccc", "ssss", "sSsS"]
leg = ["qQqq", "qQqq"] * 5 + ["xXxx", "xxxx"]
for x0, y0, rows, top, bottom in ((40, 16, arm, "j", "S"), (32, 48, arm, "j", "S"), (0, 16, leg, "q", "x"), (16, 48, leg, "q", "x")):
    for side in range(4):
        put(x0 + side * 4, y0 + 4, rows)
    put(x0 + 4, y0, [top * 4] * 4)
    put(x0 + 8, y0, [bottom * 4] * 4)
# 外側レイヤー: 上着のすそを少しだけ脚にかぶせる
for x0, y0 in ((0, 32), (0, 48)):
    for side in range(4):
        put(x0 + side * 4, y0 + 4, ["jjjj", "JJJJ"])
# 表情用の色見本（スキンとしては使われない余白）。VRM と同じ位置に置く
for x, color in ((1, "#4a1d1c"), (3, C["s"]), (5, C["H"]), (7, C["F"])):
    img[1][x] = [*(int(color[i:i + 2], 16) for i in (1, 3, 5)), 255]


def chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


raw = b"".join(b"\0" + bytes(v for px in row for v in px) for row in img)
OUT.joinpath("principal.png").write_bytes(
    b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 6, 0, 0, 0))
    + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
)


def quad(cx: float, z: float, y: float, uv: int, shapes: dict[str, tuple[float, float, float]]) -> dict:
    """中心 (cx, z) に大きさ0で置き、形ごとに (横半分, 上, 下) だけ広がる面。単位はドット。"""
    signs = [(-1, 1), (1, 1), (1, -1), (-1, -1)]
    return {
        "base": [[cx, y, z]] * 4, "uv": [uv, 1],
        "shapes": {k: [[sx * w, 0, up if sz > 0 else -down] for sx, sz in signs] for k, (w, up, down) in shapes.items()},
    }


mouth = {"a": (1.0, .45, .75), "i": (1.2, .18, .18), "u": (.5, .3, .3), "e": (1.0, .28, .35), "o": (.7, .45, .55)}
face = [quad(0, 1.4, -4.03, 1, mouth)]
for cx in (-2, 2):
    face.append(quad(cx, 4, -4.02, 3, {"blink": (1.0, 0, 1.0)}))
    face.append(quad(cx, 3.2, -4.03, 5, {"blink": (1.0, 0, .2)}))


def bar(x0: float, x1: float, z0: float, z1: float, y: float = -4.35) -> dict:
    """眼鏡のフレーム（動かない細い面）。1ドット幅だと覆面に見えるので、ドットより細く作る。"""
    return {"base": [[x0, y, z1], [x1, y, z1], [x1, y, z0], [x0, y, z0]], "uv": [7, 1], "shapes": {}}


T = 0.28
for side in (-1, 1):
    a, b = sorted((side * 0.75, side * 3.25))
    face += [bar(a, b, 4.35, 4.35 + T), bar(a, b, 2.45 - T, 2.45), bar(a - T, a, 2.45 - T, 4.35 + T), bar(b, b + T, 2.45 - T, 4.35 + T)]
    x = side * 4.12  # 耳へ伸びるつる
    face.append({"base": [[x, -4.35, 3.9], [x, -0.5, 3.9], [x, -0.5, 3.6], [x, -4.35, 3.6]], "uv": [7, 1], "shapes": {}})
    a, b = sorted((side * 3.4, side * 4.12))
    face.append(bar(a, b, 3.6, 3.9))
face.append(bar(-0.6, 0.6, 3.5, 3.8))
OUT.joinpath("principal.face.json").write_text(json.dumps(face), encoding="utf-8")
print("principal.png / principal.face.json を書き出しました")
