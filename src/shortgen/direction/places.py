"""舞台と、その中の「立ち位置」の登録簿。

立ち位置（Place）は、カメラがまず構える向き（front）と、人が動ける広さを持つ。
人の配置は「画面の右へ sx、奥へ depth」で考え、ここで世界の座標へ直す。
自作の舞台は assets/stages/*.yaml に書く（書き方は docs/差し替え手順書.md）。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from shortgen.config import get_project_root
from shortgen.utils.yaml_io import load_yaml

# 自作の舞台で使えるブロック（見た目は blender/textures.py）
BLOCKS: dict[str, str] = {
    "pave_light": "明るい石畳", "pave_warm": "茶色の石畳", "pave_dark": "暗い石畳", "curb": "縁石", "grass": "草",
    "dirt": "土", "dirt_dark": "暗い土", "gravel": "砂利", "turf_light": "芝（明）", "turf_dark": "芝（暗）",
    "line_white": "白線", "track": "赤い競技トラック", "concrete": "コンクリート", "water": "水",
    "brick_red": "赤レンガ", "brick_tan": "黄土色のレンガ", "brick_teal": "青緑のレンガ",
    "wall_white": "白い壁", "wall_yellow": "黄色い壁", "wall_coral": "珊瑚色の壁", "wall_mint": "ミント色の壁", "wall_blue": "青い壁",
    "trim_white": "白い飾り板", "trim_dark": "黒い飾り板", "trim_wood": "木の飾り板", "roof": "灰色の屋根", "roof_red": "赤い屋根",
    "planks_old": "古い木の板", "crate": "木箱", "log": "丸太", "leaves": "葉（濃）", "leaves_light": "葉（明）", "flower": "花",
    "glass": "窓ガラス", "glass_dark": "暗い窓ガラス", "glass_lit": "明かりのついた窓", "metal": "金属", "metal_dark": "暗い金属",
    "rust": "錆びた鉄", "gold": "金", "seat_red": "赤い樹脂", "seat_blue": "青い樹脂", "lamp": "光る照明",
    "neon_cyan": "水色に光る板", "neon_pink": "桃色に光る板", "neon_blue": "青く光る板", "gate_light": "まぶしい光",
    "awning_red": "赤白の布", "awning_blue": "青白の布", "awning_green": "緑白の布", "ring_mat": "白い床マット", "chalkboard": "黒板の緑の面",
}


@dataclass(frozen=True)
class Place:
    name: str
    set: str
    at: tuple[float, float, float]
    about: str
    front: float = 0.0                   # 「手前」の向き。0 = -y
    width: float = 4.0                   # 左右に動ける幅（片側 m）
    depth: tuple[float, float] = (-6.0, 8.0)  # 手前（負）〜奥（正）
    floor: float | None = None           # カメラが下がれる最低の床。省略時は at の高さ
    lanes: tuple[tuple[float, float], ...] = ()  # 通行人の列: (画面の右へのずれ, 向き)
    ring: float = 0.0                    # 人だかりの輪の半径（0 なら作れない）
    seat: bool = False                   # 椅子があり、必ず座る
    audience: tuple[tuple[float, float, float, float], ...] = ()  # 客席の列: (x0, x1, y, z)
    duel: tuple[float, float, float] | None = None   # 遠くで試合をさせる場所
    marks: dict[str, dict[str, Any]] = field(default_factory=dict)
    panels: dict[str, tuple[int, int, str]] = field(default_factory=dict)  # 画面: (横ドット, 縦ドット, 説明)
    sun: tuple[float, float] | None = None

    def world(self, sx: float, depth: float) -> tuple[float, float]:
        h = math.radians(self.front)
        return (
            round(self.at[0] + sx * math.cos(h) - depth * math.sin(h), 3),
            round(self.at[1] + sx * math.sin(h) + depth * math.cos(h), 3),
        )

    def local(self, x: float, y: float) -> tuple[float, float]:
        h, dx, dy = math.radians(self.front), x - self.at[0], y - self.at[1]
        return dx * math.cos(h) + dy * math.sin(h), -dx * math.sin(h) + dy * math.cos(h)

    @property
    def low(self) -> float:
        return self.at[2] if self.floor is None else self.floor


_STADIUM_MARKS = {"board": {"lo": [-8.5, -43.4, 8.9], "hi": [8.5, -43.2, 16.3], "face": 180, "about": "大型ボード"}}
_STADIUM_PANELS = {"board": (110, 48, "大型ボード"), "gate": (60, 18, "入場ゲートの看板"), "timetable": (150, 86, "黒板")}

BUILTIN: tuple[Place, ...] = (
    Place("大通り", "town", (0, 10, 0), "店が並ぶ広い歩行者天国。奥に巨大ドーム。町の紹介や日常に", width=3.6, depth=(-10, 30),
          lanes=((-4.8, 0), (5.0, 180)), ring=4.6),
    Place("店先", "town", (4.2, 13, 0), "大通りの店の前。立ち話や買い物に", front=-90, width=4.5, depth=(-7, 1.2), ring=0),
    Place("路地のリング", "alley", (0, 6, 0.8), "路地にある小さなリングの上。賭け試合に", width=2.6, depth=(-2.6, 2.6), floor=0, ring=5.1,
          marks={"ring": {"lo": [-1.6, 5.2, 0.8], "hi": [1.6, 6.8, 2.6], "about": "リング全体"}}),
    Place("路地", "alley", (0, -4, 0), "建物にはさまれた路地。内緒話や待ち伏せに", width=3.4, depth=(-8, 5)),
    Place("ドーム前", "dome_front", (0, 80, 0), "巨大ドームの正面広場。大型スクリーンがある", width=4.0, depth=(-10, 18),
          lanes=((-5.2, 180), (5.4, 180)), ring=5.0,
          marks={"screen": {"lo": [-11, 106, 14], "hi": [11, 109, 27], "about": "ドームの大型スクリーン"}},
          panels={"screen_c": (110, 55, "中央のスクリーン"), "screen_l": (70, 40, "左のスクリーン"), "screen_r": (70, 40, "右のスクリーン")}),
    Place("豪邸の前", "homes", (-9, 0, 0), "白い豪邸の玄関前。裕福さを見せるとき", width=3.0, depth=(-8, 2.5)),
    Place("ボロ家の前", "homes", (9, 0, 0), "傾いたボロ家の前。貧しさを見せるとき", width=3.0, depth=(-8, 2.5)),
    Place("競技場のフィールド", "stadium", (0, -12, 0), "学校のスタジアムの芝の上。練習や試合に", width=9, depth=(-9, 9), ring=5.2, duel=(6.5, -3, 0),
          marks=_STADIUM_MARKS, panels=_STADIUM_PANELS),
    Place("黒板の前", "stadium", (13, -2.2, 0), "フィールド脇の授業用の黒板の前。授業や説明に", width=4.0, depth=(-6, 1.2),
          marks={"timetable": {"lo": [10.5, 0.1, 1.1], "hi": [15.5, 0.5, 4.1], "about": "黒板"}}, panels=_STADIUM_PANELS),
    Place("観客席", "stadium", (0.5, 25.4, 5), "スタジアムの観客席。ここの人は全員すわる。試合を眺めるとき", width=4.0, depth=(0, 0), floor=3, seat=True,
          audience=((-8.5, -3.5, 23.4, 4), (5.5, 9.5, 23.4, 4), (-8.5, -3.5, 21.4, 3), (4.5, 9.5, 21.4, 3)), duel=(0.8, -13, 0),
          marks=_STADIUM_MARKS, panels=_STADIUM_PANELS),
    Place("客席前の広場", "stadium", (0, 14, 3), "観客席の前の広い通路。対決や人だかりに", width=5.0, depth=(-5, 4), ring=4.3,
          panels=_STADIUM_PANELS),
    Place("入場ゲート", "stadium", (-9.5, 13.8, 3), "スタジアムの入口。奥から光が差す。誰かが登場するとき", front=90, width=2.0, depth=(-7, 8),
          sun=(70, 34), panels=_STADIUM_PANELS),
    Place("闘技場", "arena", (0, 0, 0), "巨大ドームの中。満員の客席に囲まれた大舞台", width=7, depth=(-7, 7), ring=0, duel=None,
          marks={"money": {"lo": [-10.8, 25, 13], "hi": [10.8, 26, 24], "about": "大型スクリーン"}}, panels={"money": (100, 45, "大型スクリーン")}),
)


class StageError(ValueError):
    pass


def _nums(v: Any, n: int, what: str) -> list[float]:
    if not isinstance(v, list) or len(v) != n or not all(isinstance(i, (int, float)) and not isinstance(i, bool) for i in v):
        raise StageError(f"{what} は数を {n} 個並べて書いてください: {v!r}")
    return v


def check_stage(data: Any, key: str) -> dict[str, Any]:
    """自作の舞台の書き間違いを、描画する前に見つける。"""
    if not isinstance(data, dict):
        raise StageError(f"舞台「{key}」の形式が正しくありません。")
    where = f"舞台「{key}」"
    g = data.get("ground") or {}
    _nums(g.get("area"), 4, f"{where}の ground.area [左, 手前, 右, 奥]")
    used = [g.get("block"), *([g["block2"]] if g.get("block2") else [])]
    for i, b in enumerate(data.get("blocks") or []):
        if not isinstance(b, list) or len(b) != 7:
            raise StageError(f"{where}の blocks {i + 1} 行目は [x0, y0, z0, x1, y1, z1, ブロック名] です: {b!r}")
        x0, y0, z0, x1, y1, z1 = _nums(b[:6], 6, f"{where}の blocks {i + 1} 行目")
        if not (x0 < x1 and y0 < y1 and z0 < z1):
            raise StageError(f"{where}の blocks {i + 1} 行目は、後ろの座標を前より大きくしてください: {b!r}")
        if max(abs(v) for v in b[:6]) > 120:
            raise StageError(f"{where}の blocks {i + 1} 行目は、±120 の範囲で書いてください: {b!r}")
        used.append(b[6])
    unknown = sorted({str(u) for u in used} - set(BLOCKS))
    if unknown:
        raise StageError(f"{where}に無いブロック名があります: {', '.join(unknown)}")
    for k in ("trees", "lamps"):
        for p in data.get(k) or []:
            _nums(p, 2, f"{where}の {k}")
    for name, s in (data.get("screens") or {}).items():
        _nums(s.get("lo"), 3, f"{where}の screens.{name}.lo")
        _nums(s.get("hi"), 3, f"{where}の screens.{name}.hi")
        if not (s["lo"][0] < s["hi"][0] and s["lo"][1] < s["hi"][1] and s["lo"][2] < s["hi"][2]):
            raise StageError(f"{where}の screens.{name} は、hi を lo より大きくしてください。")
    if not data.get("places"):
        raise StageError(f"{where}に places（立ち位置）がありません。")
    for name, p in data["places"].items():
        _nums(p.get("at"), 3, f"{where}の places.{name}.at")
    return data


def _screen_dots(s: dict[str, Any]) -> tuple[int, int]:
    dots = int(s.get("dots", 90))
    return dots, max(9, round(dots * (s["hi"][2] - s["lo"][2]) / (s["hi"][0] - s["lo"][0])))


def stage_places(key: str, data: dict[str, Any]) -> list[Place]:
    screens = data.get("screens") or {}
    marks = {n: {"lo": s["lo"], "hi": s["hi"], "about": s.get("about", "画面")} for n, s in screens.items()}
    panels = {n: (*_screen_dots(s), s.get("about", "画面")) for n, s in screens.items()}
    out = []
    for name, p in data["places"].items():
        out.append(Place(
            str(name), key, tuple(p["at"]), str(p.get("about") or data.get("about") or ""), front=float(p.get("front", 0)),
            width=float(p.get("width", 3.0)), depth=tuple(p.get("depth", (-5, 4))), ring=float(p.get("ring", 0)),
            seat=bool(p.get("seat", False)), marks=marks, panels=panels,
            lanes=tuple(tuple(v) for v in p.get("lanes") or ()), sun=tuple(p["sun"]) if p.get("sun") else None,
        ))
    return out


def load_stages(folder: Path | None = None) -> dict[str, dict[str, Any]]:
    folder = folder or get_project_root() / "assets" / "stages"
    out = {}
    for f in sorted(folder.glob("*.yaml")):
        if f.stem in {p.set for p in BUILTIN}:
            raise StageError(f"舞台のファイル名 {f.name} は、最初から入っている舞台と同じです。別の名前にしてください。")
        out[f.stem] = check_stage(load_yaml(f), f.stem)
    return out


@lru_cache(maxsize=1)
def _custom() -> dict[str, dict[str, Any]]:
    return load_stages()


def custom_stages() -> dict[str, dict[str, Any]]:
    return _custom()


def all_places(stages: dict[str, dict[str, Any]] | None = None) -> dict[str, Place]:
    out: dict[str, Place] = {p.name: p for p in BUILTIN}
    for key, data in (custom_stages() if stages is None else stages).items():
        for p in stage_places(key, data):
            if p.name in out:
                raise StageError(f"立ち位置の名前「{p.name}」が重複しています（舞台 {key}）。")
            out[p.name] = p
    return out


def places_text(places: dict[str, Place]) -> str:
    """AI に渡す、立ち位置の一覧。"""
    lines = []
    for p in places.values():
        extra = []
        if p.marks:
            extra.append("写せる物: " + "、".join(f"{k}（{m['about']}）" for k, m in p.marks.items()))
        if p.panels:
            extra.append("文字を出せる画面: " + "、".join(f"{k}（{d}）" for k, (_w, _h, d) in p.panels.items()))
        crowd = [n for n, ok in (("passersby", p.lanes), ("onlookers", p.ring), ("audience", p.audience), ("far_duel", p.duel)) if ok]
        extra.append("使える crowd: " + ("、".join(crowd) if crowd else "なし"))
        lines.append(f"- {p.name}: {p.about}。{'。'.join(extra)}")
    return "\n".join(lines)
