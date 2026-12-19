"""文字列正規化・ハッシュ・カット番号レンジ解析ユーティリティ。"""

from __future__ import annotations

import hashlib
import re
import unicodedata


def sha256_text(*parts: str) -> str:
    """複数文字列から決定論的な SHA-256（16進数）を返す。"""
    h = hashlib.sha256()
    for part in parts:
        h.update(part.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def normalize_for_match(text: str) -> str:
    """検索・辞書マッチ向けに全角英数・空白を半角へ正規化する。"""
    if not text:
        return ""
    nfkc = unicodedata.normalize("NFKC", text)
    return re.sub(r"\s+", " ", nfkc).strip()


def parse_cut_range(spec: str | None) -> set[int] | None:
    """`"5,12-16"` のようなカット指定文字列を `set[int]` に展開する。"""
    if spec is None:
        return None
    cleaned = spec.strip()
    if not cleaned:
        return None
    result: set[int] = set()
    for token in cleaned.split(","):
        part = token.strip()
        if not part:
            continue
        if "-" in part:
            pieces = part.split("-", 1)
            start = int(pieces[0].strip())
            end = int(pieces[1].strip())
            if end < start:
                raise ValueError(f"カット範囲の指定が逆転しています: {part!r}")
            result.update(range(start, end + 1))
        else:
            result.add(int(part))
    return result
