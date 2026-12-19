"""Markdown カット表のパーサ（第3.1節・第3.2節）。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from shortgen.utils.text_utils import normalize_for_match, sha256_text

_EMPTY_MARKERS = {"", "―", "-", "—", "―（字幕なし）", "―(字幕なし)", "(字幕なし)", "なし"}
_DIALOGUE_RE = re.compile(r"「[^」]*」")
_INLINE_SFX_RE = re.compile(r"SFX((?:「[^」]+」)+)")
_QUOTED_ITEM_RE = re.compile(r"「([^」]+)」")
_SEP_LINE_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")
_LOC_LINE_RE = re.compile(r"^\s*[-*]\s*`?([A-Za-z0-9_]+)`?\s*[:：=]\s*(.+?)\s*$")
_SFX_SPEC_RE = re.compile(
    r"^(?P<target>.+?)"
    r"(?:\s+@(?P<at>[0-9]+(?:\.[0-9]+)?)s?)?"
    r"(?:\s+vol=(?P<vol>[+-]?[0-9]+(?:\.[0-9]+)?)\s*(?:dB|db)?)?$"
)
_MOTION_SPEC_RE = re.compile(
    r"^(?:(?P<actor>[^=@]+?)\s*=\s*)?(?P<clip>[^\s@]+)"
    r"(?:\s*@(?P<start>[0-9]+)(?:-(?P<end>[0-9]+))?)?"
    r"(?:\s+x(?P<speed>[0-9]+(?:\.[0-9]+)?))?"
    r"(?:\s+(?P<loop>loop))?$"
)


@dataclass
class ParsedSubtitleSegment:
    """`／` で分割された 1 つの字幕セグメント。"""

    seg_index: int
    text: str
    is_dialogue: bool
    speaker_col_value: str | None = None
    voice_override_path: str | None = None


@dataclass
class ParsedSfxDirective:
    """SFX 指定（任意列 `SFX` または `画面で起きること` 内 `SFX「...」`）。"""

    name: str
    file: str | None = None
    at_sec: float | None = None
    volume_db: float | None = None
    source: str = "action_inline"  # "action_inline" | "sfx_col"


@dataclass
class ParsedMotionDirective:
    """`モーション` 列から読み取ったモーション指定。"""

    actor_name: str | None
    clip: str
    start_frame: int = 0
    end_frame: int | None = None
    speed: float = 1.0
    loop: bool = False


@dataclass
class ParsedCut:
    """カット表 1 行分の機械パース結果。"""

    cut_id: int
    duration_hint: float
    location: str | None
    camera_text: str
    action_text: str
    subtitle_text: str
    speaker_col: str | None = None
    sfx_col: str | None = None
    bgm_col: str | None = None
    motion_col: str | None = None
    voice_col: str | None = None
    subtitle_segments: list[ParsedSubtitleSegment] = field(default_factory=list)
    sfx_directives: list[ParsedSfxDirective] = field(default_factory=list)
    motion_directives: list[ParsedMotionDirective] = field(default_factory=list)
    voice_overrides: dict[int, str] = field(default_factory=dict)
    source_hash: str = ""


@dataclass
class ParsedCuttable:
    """カット表全体のパース結果。"""

    title: str
    locations: dict[str, str]
    cuts: list[ParsedCut]
    columns: list[str]
    warnings: list[str] = field(default_factory=list)


def _is_empty_cell(val: str) -> bool:
    return normalize_for_match(val) in {normalize_for_match(m) for m in _EMPTY_MARKERS}


def _split_md_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    cells: list[str] = []
    buf: list[str] = []
    escaped = False
    for ch in stripped:
        if escaped:
            buf.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == "|":
            cells.append("".join(buf).strip())
            buf.clear()
        else:
            buf.append(ch)
    cells.append("".join(buf).strip())
    return cells


def _canon_col(name: str) -> str:
    n = normalize_for_match(name).lower()
    mapping = {
        "#": "cut_id",
        "no": "cut_id",
        "カット": "cut_id",
        "秒": "duration",
        "秒数": "duration",
        "場所": "location",
        "カメラ": "camera",
        "画面で起きること": "action",
        "演出": "action",
        "字幕": "subtitle",
        "話者": "speaker",
        "sfx": "sfx",
        "bgm": "bgm",
        "モーション": "motion",
        "音声": "voice",
    }
    return mapping.get(n, n)


def _parse_voice_col(val: str | None) -> dict[int, str]:
    """`音声` 列（例: `seg2=voice/kocho_01.wav`）を `0始まりseg_index -> file` へ変換する。

    仕様第3.2節の例 `seg2=voice/kocho_01.wav` に従い、`seg1` を第1セグメント（index 0）、
    `seg2` を第2セグメント（index 1）として扱う。`seg0` が来た場合は index 0 として互換受理する。
    """
    if not val or _is_empty_cell(val):
        return {}
    result: dict[int, str] = {}
    for raw_part in re.split(r"[;,\n／/]+(?=\s*(?:seg\d+\s*=|$))", val.strip()):
        part = raw_part.strip()
        if not part:
            continue
        if "=" in part:
            k, path = part.split("=", 1)
            k_norm = normalize_for_match(k).lower()
            m = re.match(r"^(?:seg)?(\d+)$", k_norm)
            if m:
                num = int(m.group(1))
                idx = 0 if num == 0 else num - 1
                result[idx] = path.strip()
                continue
        result.setdefault(0, part)
    return result


def _parse_sfx_col(val: str | None) -> list[ParsedSfxDirective]:
    if not val or _is_empty_cell(val):
        return []
    items: list[ParsedSfxDirective] = []
    for raw_part in re.split(r"[;,、\n]+", val.strip()):
        part = raw_part.strip()
        if not part:
            continue
        m = _SFX_SPEC_RE.match(part)
        if not m:
            items.append(ParsedSfxDirective(name=part, source="sfx_col"))
            continue
        target = m.group("target").strip()
        at_sec = float(m.group("at")) if m.group("at") else None
        vol_db = float(m.group("vol")) if m.group("vol") else None
        if "/" in target or "\\" in target or re.search(r"\.(wav|mp3|ogg|flac)$", target, re.I):
            name = Path(target).stem
            items.append(
                ParsedSfxDirective(
                    name=name,
                    file=target,
                    at_sec=at_sec,
                    volume_db=vol_db,
                    source="sfx_col",
                )
            )
        else:
            items.append(
                ParsedSfxDirective(
                    name=target,
                    at_sec=at_sec,
                    volume_db=vol_db,
                    source="sfx_col",
                )
            )
    return items


def _parse_motion_col(val: str | None) -> list[ParsedMotionDirective]:
    if not val or _is_empty_cell(val):
        return []
    items: list[ParsedMotionDirective] = []
    for raw_part in re.split(r"[;,\n]+", val.strip()):
        part = raw_part.strip()
        if not part:
            continue
        m = _MOTION_SPEC_RE.match(part)
        if not m:
            items.append(ParsedMotionDirective(actor_name=None, clip=part))
            continue
        items.append(
            ParsedMotionDirective(
                actor_name=m.group("actor").strip() if m.group("actor") else None,
                clip=m.group("clip").strip(),
                start_frame=int(m.group("start")) if m.group("start") else 0,
                end_frame=int(m.group("end")) if m.group("end") else None,
                speed=float(m.group("speed")) if m.group("speed") else 1.0,
                loop=bool(m.group("loop")),
            )
        )
    return items


def _extract_inline_sfx(action_text: str) -> list[ParsedSfxDirective]:
    items: list[ParsedSfxDirective] = []
    for m in _INLINE_SFX_RE.finditer(action_text):
        block = m.group(1)
        for q in _QUOTED_ITEM_RE.finditer(block):
            items.append(ParsedSfxDirective(name=q.group(1).strip(), source="action_inline"))
    return items


def _split_subtitles(
    subtitle_text: str,
    speaker_col: str | None,
    voice_overrides: dict[int, str],
) -> list[ParsedSubtitleSegment]:
    if _is_empty_cell(subtitle_text):
        return []

    raw_segs = [s.strip() for s in subtitle_text.split("／") if s.strip()]
    speakers: list[str] = []
    if speaker_col and not _is_empty_cell(speaker_col):
        speakers = [s.strip() for s in speaker_col.split("／")]

    segments: list[ParsedSubtitleSegment] = []
    for idx, seg_text in enumerate(raw_segs):
        is_dialogue = bool(_DIALOGUE_RE.search(seg_text))
        spk: str | None = None
        if speakers:
            cand = speakers[idx] if idx < len(speakers) else speakers[-1]
            if not _is_empty_cell(cand):
                spk = cand
        segments.append(
            ParsedSubtitleSegment(
                seg_index=idx,
                text=seg_text,
                is_dialogue=is_dialogue,
                speaker_col_value=spk,
                voice_override_path=voice_overrides.get(idx),
            )
        )
    return segments


def parse_cuttable_markdown(text: str, *, default_title: str = "untitled") -> ParsedCuttable:
    """Markdown テキストからカット表をパースして返す。"""
    lines = text.splitlines()
    title = default_title
    locations: dict[str, str] = {}
    warnings: list[str] = []

    for line in lines:
        s = line.strip()
        if s.startswith("# ") and title == default_title:
            title = s[2:].strip()
        loc_m = _LOC_LINE_RE.match(s)
        if loc_m:
            loc_id = loc_m.group(1).strip()
            if len(loc_id) <= 8:
                locations[loc_id] = loc_m.group(2).strip()

    # Markdown テーブルのヘッダ・セパレータ行を探索
    header_idx: int | None = None
    col_keys: list[str] = []
    for i in range(len(lines) - 1):
        if "|" in lines[i] and _SEP_LINE_RE.match(lines[i + 1]):
            raw_cols = _split_md_row(lines[i])
            canon = [_canon_col(c) for c in raw_cols]
            if "cut_id" in canon and "duration" in canon and "subtitle" in canon:
                header_idx = i
                col_keys = canon
                break

    if header_idx is None:
        raise ValueError("Markdown 内に有効なカット表（| # | 秒 | 場所 | カメラ | 画面で起きること | 字幕 |）が見つかりません。")

    cuts: list[ParsedCut] = []
    for row_idx in range(header_idx + 2, len(lines)):
        line = lines[row_idx].strip()
        if not line or "|" not in line:
            if cuts:
                break
            continue
        cells = _split_md_row(line)
        if len(cells) < len(col_keys):
            cells.extend([""] * (len(col_keys) - len(cells)))
        row_map: dict[str, str] = {col_keys[k]: cells[k] for k in range(len(col_keys))}

        cut_id_raw = normalize_for_match(row_map.get("cut_id", ""))
        if not cut_id_raw.isdigit():
            warnings.append(f"行 {row_idx + 1}: カット番号が数値ではないためスキップしました ({cut_id_raw!r})。")
            continue
        cut_id = int(cut_id_raw)

        dur_raw = normalize_for_match(row_map.get("duration", "3.0"))
        try:
            duration_hint = max(0.1, float(dur_raw))
        except ValueError:
            warnings.append(f"カット {cut_id}: 秒数 {dur_raw!r} を解釈できず 3.0 秒としました。")
            duration_hint = 3.0

        loc_raw = row_map.get("location", "").strip()
        location: str | None = None if _is_empty_cell(loc_raw) else normalize_for_match(loc_raw)
        if location and location not in locations:
            locations[location] = location

        camera_text = row_map.get("camera", "").strip()
        action_text = row_map.get("action", "").strip()
        subtitle_text = row_map.get("subtitle", "").strip()
        speaker_col = row_map.get("speaker")
        sfx_col = row_map.get("sfx")
        bgm_col = row_map.get("bgm")
        motion_col = row_map.get("motion")
        voice_col = row_map.get("voice")

        voice_overrides = _parse_voice_col(voice_col)
        segments = _split_subtitles(subtitle_text, speaker_col, voice_overrides)
        sfx_directives = _extract_inline_sfx(action_text) + _parse_sfx_col(sfx_col)
        motion_directives = _parse_motion_col(motion_col)

        src_hash = sha256_text(
            str(cut_id),
            str(duration_hint),
            location or "",
            camera_text,
            action_text,
            subtitle_text,
            speaker_col or "",
            sfx_col or "",
            bgm_col or "",
            motion_col or "",
            voice_col or "",
        )[:16]

        cuts.append(
            ParsedCut(
                cut_id=cut_id,
                duration_hint=duration_hint,
                location=location,
                camera_text=camera_text,
                action_text=action_text,
                subtitle_text=subtitle_text,
                speaker_col=speaker_col.strip() if speaker_col else None,
                sfx_col=sfx_col.strip() if sfx_col else None,
                bgm_col=bgm_col.strip() if bgm_col else None,
                motion_col=motion_col.strip() if motion_col else None,
                voice_col=voice_col.strip() if voice_col else None,
                subtitle_segments=segments,
                sfx_directives=sfx_directives,
                motion_directives=motion_directives,
                voice_overrides=voice_overrides,
                source_hash=src_hash,
            )
        )

    return ParsedCuttable(
        title=title,
        locations=locations,
        cuts=cuts,
        columns=col_keys,
        warnings=warnings,
    )


def parse_cuttable_file(path: str | Path) -> ParsedCuttable:
    """Markdown ファイルを UTF-8 で読み込みパースする。"""
    p = Path(path)
    return parse_cuttable_markdown(p.read_text(encoding="utf-8"), default_title=p.stem)
