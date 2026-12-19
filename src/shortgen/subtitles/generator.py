"""大テロップの ASS（焼き込み用）と SRT（投稿用）を出力する。"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from shortgen.config import get_project_root
from shortgen.subtitles.chunking import ChunkStyle, chunk_text
from shortgen.subtitles.font_metrics import FontMetrics, load_font_metrics
from shortgen.subtitles.timing import chunk_start_times

BASE_WIDTH = 1080


def _srt_ts(sec: float) -> str:
    ms = max(0, round(sec * 1000))
    return f"{ms // 3_600_000:02d}:{ms % 3_600_000 // 60_000:02d}:{ms % 60_000 // 1000:02d},{ms % 1000:03d}"


def frame_to_ass_ts(frame: int, fps: int) -> str:
    """コマ番号を ASS 時刻にする。切り捨てなので、必ずそのコマから切り替わる。"""
    cs = frame * 100 // fps
    return f"{cs // 360_000}:{cs % 360_000 // 6000:02d}:{cs % 6000 // 100:02d}.{cs % 100:02d}"


def hex_to_ass_bgr(color_hex: str) -> str:
    s = color_hex.strip().lstrip("#").upper()
    if len(s) != 6:
        raise ValueError(f"色は #RRGGBB で指定してください: {color_hex!r}")
    return f"&H00{s[4:6]}{s[2:4]}{s[0:2]}"


def resolve_font_path(sub_cfg: dict[str, Any]) -> Path:
    p = Path(sub_cfg["font"]["path"])
    p = p if p.is_absolute() else get_project_root() / p
    if not p.exists():
        raise FileNotFoundError(f"字幕フォントが見つかりません: {p}")
    return p


def make_chunk_style(sub_cfg: dict[str, Any], metrics: FontMetrics, protected: tuple[str, ...] = ()) -> ChunkStyle:
    font, safe, chunk = sub_cfg["font"], sub_cfg["safe_area"], sub_cfg["chunking"]
    return ChunkStyle(
        width_em=metrics.width_em,
        usable_px=BASE_WIDTH - safe["margin_left_px"] - safe["margin_right_px"] - 2 * font["outline_px"],
        size_px=int(font["size_px"]),
        min_scale_x=float(font["min_scale_x"]),
        max_lines=int(chunk["max_lines"]),
        strip_trailing=str(chunk["strip_trailing"]),
        keep_brackets=bool(chunk["keep_brackets"]),
        protected=protected,
    )


def add_chunks(
    spec: dict[str, Any],
    *,
    out_dir: str | Path,
    sub_cfg: dict[str, Any],
    protected: tuple[str, ...],
    count_moras: Callable[[str], int],
) -> None:
    """各セグメントに、表示する塊 `chunks`（行・横幅の倍率・開始/終了コマ）を書き込む。"""
    fps = int(spec["project"]["fps"])
    style = make_chunk_style(sub_cfg, load_font_metrics(str(resolve_font_path(sub_cfg))), protected)
    for cut in spec["cuts"]:
        subs = cut["subtitles"]
        for i, sub in enumerate(subs):
            chunks = chunk_text(sub["text"], style)
            query = None
            if sub.get("mora_file"):
                query = json.loads((Path(out_dir) / sub["mora_file"]).read_text(encoding="utf-8"))
            seg_sec = sub["audio_duration_sec"] or (sub["end_frame"] - sub["start_frame"]) / fps
            times = chunk_start_times(
                [c.source for c in chunks], query=query, actual_sec=seg_sec, count_moras=count_moras
            )
            # 次の字幕（またはカットの終わり）まで表示し続け、ちらつきを防ぐ
            seg_end = subs[i + 1]["start_frame"] if i + 1 < len(subs) else cut["start_frame"] + cut["frames"]
            starts = [sub["start_frame"] + round(t * fps) for t in times]
            for k in range(1, len(starts)):
                starts[k] = max(starts[k], starts[k - 1] + 1)
            sub["chunks"] = [
                {"lines": list(c.lines), "scales": [round(x, 3) for x in c.scales], "start_frame": s, "end_frame": e}
                for c, s, e in zip(chunks, starts, [*starts[1:], seg_end])
            ]


def write_ass(spec: dict[str, Any], path: Path, sub_cfg: dict[str, Any]) -> Path:
    width, height, fps = (int(spec["project"][k]) for k in ("width", "height", "fps"))
    font, safe, anim, color = (sub_cfg[k] for k in ("font", "safe_area", "animation", "color"))
    # 1080 幅の座標系で書き、実際の解像度への拡縮は libass に任せる
    play_h = round(BASE_WIDTH * height / width)
    ratio = load_font_metrics(str(resolve_font_path(sub_cfg))).ass_size_ratio
    cx = (safe["margin_left_px"] + BASE_WIDTH - safe["margin_right_px"]) / 2
    cy = play_h * float(safe["center_y_ratio"])

    def scale_tags(sx: float) -> str:
        """横幅の倍率 sx を保ったままポップさせる。"""
        def at(percent: float) -> str:
            return f"\\fscx{percent * sx:.1f}\\fscy{percent:g}"

        if not anim["pop"]:
            return at(100)
        a = int(anim["rise_ms"])
        b = a + int(anim["settle_ms"])
        return f"{at(anim['start_scale'])}\\t(0,{a},{at(anim['overshoot_scale'])})\\t({a},{b},{at(100)})"

    pitch = font["size_px"] * float(font["line_pitch"])
    events: list[str] = []
    for sub in (s for c in spec["cuts"] for s in c["subtitles"]):
        use_role = color["use_role_colors"] and sub["is_dialogue"]
        text_color = hex_to_ass_bgr(sub["subtitle_color"] if use_role else color["text"])
        for ch in sub["chunks"]:
            top = cy - pitch * (len(ch["lines"]) - 1) / 2
            span = f"{frame_to_ass_ts(ch['start_frame'], fps)},{frame_to_ass_ts(ch['end_frame'], fps)}"
            for li, (line, sx) in enumerate(zip(ch["lines"], ch["scales"])):
                tags = (
                    f"\\an5\\pos({cx:g},{top + pitch * li:g})\\c{text_color}&{scale_tags(sx)}"
                )
                events.append(f"Dialogue: 0,{span},Telop,,0,0,0,,{{{tags}}}{line}")

    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {BASE_WIDTH}",
        f"PlayResY: {play_h}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Telop,{font['name']},{font['size_px'] * ratio:.1f},{hex_to_ass_bgr(color['text'])},&H000000FF,"
        f"{hex_to_ass_bgr(color['outline'])},&HFF000000,-1,0,0,0,100,100,0,0,1,{font['outline_px']},0,5,0,0,0,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    path.write_text("\n".join([*header, *events, ""]), encoding="utf-8")
    return path


def write_srt(spec: dict[str, Any], path: Path) -> Path:
    """投稿サイトに添付する字幕。こちらは塊ではなく元の文のまま出す。"""
    fps = int(spec["project"]["fps"])
    subs = [s for c in spec["cuts"] for s in c["subtitles"]]
    path.write_text(
        "\n".join(
            f"{i}\n{_srt_ts(s['start_frame'] / fps)} --> {_srt_ts(s['end_frame'] / fps)}\n{s['text']}\n"
            for i, s in enumerate(subs, 1)
        ),
        encoding="utf-8",
    )
    return path
