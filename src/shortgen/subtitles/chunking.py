"""字幕を「1〜2行の短い塊」に区切る（大テロップ方式）。

1. BudouX で文節に分ける
2. 長い文節は「Aクラス｜ロボットの」のように文字種の境目でも切れるようにする
3. 読みやすさのコストが最小になる塊と改行の組み合わせを動的計画法で選ぶ
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

import budoux

NO_LINE_START = set("。、．，！？!?」』）)]】…―ー〜っゃゅょぁぃぅぇぉゎッャュョァィゥェォヮ・")
_SENTENCE_END = set("。！？!?")
_PUNCT_ONLY_RE = re.compile(r"^[。、！？!?…―「」『』・\s]+$")
# 単独では意味が通りにくく、直前の語とつなげて読ませたい語
_DEPENDENT_RE = re.compile(r"^(こと|ところ|とき|ため|よう|かわり|ない|なかった|なる|なった|いる|いた|ある|あった|中)")


@dataclass(frozen=True)
class Unit:
    text: str
    soft: bool  # True: 直前の Unit と同じ文節（できれば離したくない）


@dataclass(frozen=True)
class Chunk:
    source: str             # 元の文のこの塊にあたる部分（連結すると元の文に戻る）
    lines: tuple[str, ...]  # 画面に出す行
    scales: tuple[float, ...]  # 各行の横幅の倍率（1.0 = 詰めない）


@dataclass(frozen=True)
class ChunkStyle:
    width_em: Callable[[str], float]
    usable_px: float
    size_px: int
    min_scale_x: float
    max_lines: int = 2
    strip_trailing: str = "、。―"
    keep_brackets: bool = False
    protected: tuple[str, ...] = ()


@lru_cache(maxsize=1)
def _parser() -> budoux.Parser:
    return budoux.load_default_japanese_parser()


def _char_class(ch: str) -> str:
    if ch == "ー":
        return "kata"
    name = unicodedata.name(ch, "")
    for key, cls in (("HIRAGANA", "hira"), ("KATAKANA", "kata"), ("CJK", "kanji")):
        if key in name:
            return cls
    return "other"


def split_units(text: str, protected: tuple[str, ...] = ()) -> list[Unit]:
    """文節へ分割する。protected の語（読み替え辞書の見出し）の途中では切らない。"""
    phrases: list[str] = []
    lead = ""
    for ph in _parser().parse(text):
        # 記号だけ、または「よ……？」のような1文字の語尾は前の文節に含める
        if _PUNCT_ONLY_RE.match(ph) or (phrases and len(ph.rstrip("".join(NO_LINE_START))) <= 1
                                        and _char_class(ph[0]) == "hira"):
            if phrases:
                phrases[-1] += ph
            else:
                lead += ph
        else:
            phrases.append(lead + ph)
            lead = ""
    if lead:
        phrases.append(lead)

    inner: set[int] = set()
    ends: set[int] = set()
    if protected:
        pattern = "|".join(re.escape(k) for k in sorted(protected, key=len, reverse=True))
        for m in re.finditer(pattern, text):
            inner.update(range(m.start() + 1, m.end()))
            ends.add(m.end())

    units: list[Unit] = []
    pos = 0      # 文節の先頭
    start = 0    # まだ出力していない部分の先頭
    soft = False
    for ph in phrases:
        for i in range(1, len(ph)):
            at = pos + i
            if at in inner or ph[i] in NO_LINE_START or ph[i - 1] in "「『…":
                continue
            prev_cls, cls = _char_class(ph[i - 1]), _char_class(ph[i])
            boundary = (at in ends and cls != "hira") or {prev_cls, cls} == {"kata", "kanji"}
            if boundary and at - start >= 2:
                units.append(Unit(text[start:at], soft))
                start, soft = at, True
        pos += len(ph)
        if pos not in inner:
            units.append(Unit(text[start:pos], soft))
            follows_clause = text[pos - 1] not in NO_LINE_START
            start, soft = pos, follows_clause and bool(_DEPENDENT_RE.match(text[pos:]))
    return units


def display_text(text: str, style: ChunkStyle, *, chunk_end: bool) -> str:
    out = text.replace("――", "―")
    if not style.keep_brackets:
        out = out.translate(str.maketrans("", "", "「」『』"))
    # 行の途中で改行するときの「、」も見た目上は不要
    return out.rstrip(style.strip_trailing if chunk_end else "、").strip()


def _fit_line(line: str, style: ChunkStyle) -> tuple[str, float]:
    """1行に収まる表記と横幅の倍率を返す。入りきらないときだけ「……」を「…」に縮める。"""
    def scale(ln: str) -> float:
        return min(1.0, style.usable_px / max(0.01, style.width_em(ln) * style.size_px))

    if scale(line) < 1.0:
        line = line.replace("……", "…")
    return line, scale(line)


def _hard_split(unit: Unit, style: ChunkStyle) -> list[Unit]:
    """最小サイズでも1行に入らない文節だけ、禁則を守って文字単位で割る。"""
    limit = style.usable_px / style.size_px / style.min_scale_x
    parts: list[Unit] = []
    rest, soft = unit.text, unit.soft
    while style.width_em(display_text(rest, style, chunk_end=True).replace("……", "…")) > limit:
        # 半分に近く、できれば「ロボット｜だったのだ」のように文字種が変わる位置で切る
        half = min(limit, style.width_em(rest) / 2)

        def badness(i: int) -> float:
            same_class = _char_class(rest[i - 1]) == _char_class(rest[i])
            forbidden = rest[i] in NO_LINE_START
            okurigana = _char_class(rest[i - 1]) == "kanji" and _char_class(rest[i]) == "hira"  # 「集｜め」
            # 「取って｜あげようか」「買い集め｜ようとして」のような、言葉の切れ目
            joint = (rest[i - 1] in "てで" and rest[i] not in "いしき") or rest[i:].startswith("よう")
            return (abs(style.width_em(rest[:i]) - half) + 2.0 * same_class + 3.0 * okurigana - 3.0 * joint
                    + 100.0 * forbidden)

        fits = [i for i in range(1, len(rest)) if style.width_em(rest[:i]) <= limit]
        cut = min(fits, key=badness) if fits else 1
        parts.append(Unit(rest[:cut], soft))
        rest, soft = rest[cut:], True
    return [*parts, Unit(rest, soft)]


def _layout(units: list[Unit], style: ChunkStyle) -> tuple[float, tuple[str, ...], tuple[float, ...]] | None:
    """units を1つの塊として表示する最良の改行とコスト。入らなければ None。"""
    best: tuple[float, tuple[str, ...], tuple[float, ...]] | None = None
    breaks: list[int] = [0]  # 0 は改行なし
    if style.max_lines >= 2:
        breaks += range(1, len(units))
    for br in breaks:
        a = display_text("".join(u.text for u in units[:br]), style, chunk_end=False)
        b = display_text("".join(u.text for u in units[br:]), style, chunk_end=True)
        cost = 0.0
        if br == 0:
            lines = (b,)
        elif not a or not b:
            continue
        else:
            lines = (a, b)
            cost = 0.35 + (1.0 if units[br].soft else 0.0)
            cost += 0.12 * abs(style.width_em(a) - style.width_em(b))
            if units[br - 1].text[-1] == "、":
                cost -= 0.3
        # 「、」が行の途中に残る塊は間延びして見える
        cost += 0.8 * sum("、" in ln for ln in lines)
        fitted = [_fit_line(ln, style) for ln in lines]
        scales = tuple(sc for _, sc in fitted)
        if min(scales) < style.min_scale_x:
            continue
        cost += sum(12.0 * (1.0 - sc) for sc in scales)
        if best is None or cost < best[0]:
            best = (cost, tuple(ln for ln, _ in fitted), scales)
    return best


def chunk_text(text: str, style: ChunkStyle) -> list[Chunk]:
    units = [p for u in split_units(text.strip(), style.protected) for p in _hard_split(u, style)]
    n = len(units)
    costs = [0.0] + [float("inf")] * n
    choice: list[tuple[int, tuple[str, ...], tuple[float, ...]] | None] = [None] * (n + 1)
    for end in range(1, n + 1):
        for start in range(end - 1, max(-1, end - 8), -1):
            group = units[start:end]
            # 文の終わりをまたぐ塊は作らない
            if any(u.text.rstrip("」』")[-1:] in _SENTENCE_END for u in group[:-1]):
                break
            layout = _layout(group, style)
            if layout is None:
                continue
            cost, lines, scales = layout
            chars = sum(len(ln.replace("…", "")) for ln in lines)  # 「……」は読む文字に数えない
            cost += 1.0                                # 塊の数を増やしすぎない
            cost += 0.35 * max(0, 4 - chars)           # 一瞬で消える短い塊を避ける
            cost += 2.2 if units[start].soft else 0.0  # つながりの強い語の間で切り替えない
            if end < n and units[end - 1].text[-1] == "の":
                cost += 0.6                            # 「僕の」のような、次の語に掛かる語で終えない
            if units[end - 1].text[-1] == "、":
                cost -= 0.4                            # 読点は切り替えに向いた場所
            if costs[start] + cost < costs[end]:
                costs[end] = costs[start] + cost
                choice[end] = (start, lines, scales)

    chunks: list[Chunk] = []
    end = n
    while end > 0:
        picked = choice[end]
        if picked is None:
            raise ValueError(f"字幕を区切れませんでした: {text!r}")
        start, lines, scales = picked
        chunks.append(Chunk("".join(u.text for u in units[start:end]), lines, scales))
        end = start
    return chunks[::-1]
