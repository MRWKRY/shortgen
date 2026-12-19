"""映像（または黒画面）＋大テロップ＋音声を ffmpeg で 1 本の MP4 にする。"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from shortgen.config import AppConfig


def _run_ffmpeg(cmd: list[str], *, cwd: Path, what: str) -> None:
    proc = subprocess.run(
        cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
    )
    if proc.returncode != 0:
        raise RuntimeError(f"{what}に失敗しました:\n{proc.stderr[-3000:]}")


def compose_video(
    spec: dict[str, Any],
    *,
    out_dir: str | Path,
    master_wav: Path,
    ass_path: Path,
    font_path: Path,
    config: AppConfig,
    cut_video_clips: list[Path] | None = None,
) -> Path:
    out_path = Path(out_dir)
    final = out_path / "final.mp4"
    width, height, fps = (int(spec["project"][k]) for k in ("width", "height", "fps"))

    if cut_video_clips:
        concat = out_path / "_concat.txt"
        paths = [p.resolve().as_posix().replace("'", r"'\''") for p in cut_video_clips]
        concat.write_text("".join(f"file '{p}'\n" for p in paths), encoding="utf-8")
        video_in = ["-f", "concat", "-safe", "0", "-i", concat.name]
    else:
        video_in = ["-f", "lavfi", "-i", f"color=c=black:s={width}x{height}:r={fps}"]

    fonts_dir = font_path.parent.resolve().as_posix().replace(":", r"\:")
    _run_ffmpeg(
        [
            config.require_ffmpeg(), "-y", *video_in, "-i", str(master_wav.resolve()),
            "-map", "0:v", "-map", "1:a",
            "-vf", f"ass={ass_path.name}:fontsdir='{fonts_dir}',format=yuv420p",
            "-frames:v", str(spec["total_frames"]), "-r", str(fps),
            "-c:v", "libx264", "-preset", "medium", "-crf", str(config.crf),
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
            "-c:a", "aac", "-b:a", "192k", "-ar", str(config.sample_rate),
            "-movflags", "+faststart", str(final.resolve()),
        ],
        cwd=out_path,
        what="動画の合成",
    )
    return final


def make_sheet(
    video: Path, frames: list[int], out_png: Path, *, config: AppConfig, columns: int = 10, thumb_width: int = 180
) -> Path:
    """動画の指定コマを並べた一覧画像を作る（目視チェック用）。"""
    frames = sorted(set(frames))
    rows = -(-len(frames) // columns)
    # コマの指定が長くなるので、コマンドラインではなくファイルで渡す
    script = out_png.with_suffix(".filter.txt")
    select = "+".join(f"eq(n,{f})" for f in frames)
    script.write_text(
        f"select='{select}',scale={thumb_width}:-2,tile={columns}x{rows}:padding=4:color=gray", encoding="utf-8"
    )
    try:
        _run_ffmpeg(
            [config.require_ffmpeg(), "-y", "-i", str(video.resolve()), "-/filter:v", script.name,
             "-frames:v", "1", "-fps_mode", "passthrough", out_png.name],
            cwd=out_png.parent,
            what="一覧画像の作成",
        )
    finally:
        script.unlink()
    return out_png


def tile_images(files: list[Path], out: Path, *, columns: int, width: int, config: AppConfig) -> None:
    """画像を並べて1枚にする。"""
    listing = out.with_suffix(".txt")
    listing.write_text("".join(f"file '{f.as_posix()}'\nduration 1\n" for f in files), encoding="utf-8")
    rows = -(-len(files) // columns)
    proc = subprocess.run(
        [config.require_ffmpeg(), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-vf",
         f"scale={width}:-2,tile={columns}x{rows}:padding=4", "-frames:v", "1", str(out)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    listing.unlink()
    if proc.returncode != 0:
        raise RuntimeError(f"画像の並べ替えに失敗しました: {proc.stderr[-1000:]}")
