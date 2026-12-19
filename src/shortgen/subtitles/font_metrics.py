"""TrueType フォントから文字幅と、ASS の Fontsize 換算率を読む（外部ライブラリ不要）。"""

from __future__ import annotations

import struct
from functools import lru_cache
from pathlib import Path


class FontMetrics:
    def __init__(self, path: str | Path) -> None:
        d = Path(path).read_bytes()
        tables: dict[str, int] = {}
        for i in range(struct.unpack_from(">H", d, 4)[0]):
            tag, _, offset, _ = struct.unpack_from(">4sIII", d, 12 + 16 * i)
            tables[tag.decode("latin-1")] = offset
        self._d = d
        self.upm = struct.unpack_from(">H", d, tables["head"] + 18)[0]
        win_asc, win_desc = struct.unpack_from(">HH", d, tables["OS/2"] + 74)
        # libass の Fontsize は「上下の余白を含む高さ」なので、実寸 px に掛けて換算する
        self.ass_size_ratio = (win_asc + win_desc) / self.upm
        self._hmtx = tables["hmtx"]
        self._n_hm = struct.unpack_from(">H", d, tables["hhea"] + 34)[0]
        self._cmap = self._read_cmap(tables["cmap"])

    def _read_cmap(self, base: int) -> dict[int, int]:
        d = self._d
        subtables: dict[int, int] = {}
        for i in range(struct.unpack_from(">H", d, base + 2)[0]):
            offset = struct.unpack_from(">HHI", d, base + 4 + 8 * i)[2]
            subtables[struct.unpack_from(">H", d, base + offset)[0]] = base + offset
        result: dict[int, int] = {}
        if 12 in subtables:
            o = subtables[12]
            for i in range(struct.unpack_from(">I", d, o + 12)[0]):
                start, end, gid = struct.unpack_from(">III", d, o + 16 + 12 * i)
                for c in range(start, end + 1):
                    result[c] = gid + c - start
        elif 4 in subtables:
            o = subtables[4]
            n = struct.unpack_from(">H", d, o + 6)[0] // 2
            ends, starts = o + 14, o + 16 + 2 * n
            deltas, ranges = starts + 2 * n, starts + 4 * n
            for i in range(n):
                end, start, delta, rng = (
                    struct.unpack_from(">H", d, t + 2 * i)[0] for t in (ends, starts, deltas, ranges)
                )
                for c in range(start, min(end, 0xFFFE) + 1):
                    gid = c
                    if rng:
                        gid = struct.unpack_from(">H", d, ranges + 2 * i + rng + 2 * (c - start))[0]
                        if gid == 0:
                            continue
                    result[c] = (gid + delta) & 0xFFFF
        else:
            raise ValueError("対応していないフォント形式です（cmap 4/12 がありません）。")
        return result

    def has(self, ch: str) -> bool:
        return self._cmap.get(ord(ch), 0) != 0

    def width_em(self, text: str) -> float:
        """全角1文字=約1.0 とした表示幅。フォントに無い文字は全角扱い。"""
        total = 0.0
        for ch in text:
            gid = self._cmap.get(ord(ch), 0)
            if gid == 0:
                total += 1.0
            else:
                idx = min(gid, self._n_hm - 1)
                total += struct.unpack_from(">H", self._d, self._hmtx + 4 * idx)[0] / self.upm
        return total


@lru_cache(maxsize=4)
def load_font_metrics(path: str) -> FontMetrics:
    return FontMetrics(path)
