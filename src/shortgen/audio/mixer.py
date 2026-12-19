"""全セリフを時刻どおりに並べ、音量を整えた master.wav を作る（ffmpeg 使用）。"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

from shortgen.config import AppConfig


def _run(cmd: list[str], what: str) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"{what}に失敗しました:\n{proc.stderr[-3000:]}")
    return proc.stderr


def measure_lufs(path: Path, ffmpeg: str) -> float:
    log = _run([ffmpeg, "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-"], "音量の測定")
    return float(re.findall(r"I:\s+(-?[0-9.]+|-inf) LUFS", log)[-1])


def mix_master_audio(spec: dict[str, Any], *, out_dir: str | Path, config: AppConfig) -> Path:
    """長さが映像のコマ数とぴったり一致する 48kHz ステレオ WAV を出力する。"""
    ffmpeg = config.require_ffmpeg()
    out_path = Path(out_dir)
    master = out_path / "audio" / "master.wav"
    master.parent.mkdir(parents=True, exist_ok=True)
    rate, fps = config.sample_rate, int(spec["project"]["fps"])
    total_samples = spec["total_frames"] * rate // fps

    # (ファイル, 開始サンプル, 音量dB)
    clips: list[tuple[Path, int, float]] = []
    for cut in spec["cuts"]:
        for sub in cut["subtitles"]:
            if sub.get("audio_file"):
                clips.append((out_path / sub["audio_file"], sub["start_frame"] * rate // fps, 0.0))
        for sfx in cut.get("sfx") or []:
            clips.append((Path(sfx["file"]), sfx["start_frame"] * rate // fps, float(sfx.get("volume_db", 0.0))))

    cmd = [ffmpeg, "-y", "-hide_banner", "-f", "lavfi", "-i", f"anullsrc=r={rate}:cl=stereo"]
    graph: list[str] = [f"[0]atrim=end_sample={total_samples}[base]"]
    for i, (path, start, vol) in enumerate(clips, 1):
        cmd += ["-i", str(path)]
        graph.append(
            f"[{i}]aresample={rate},aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"volume={vol}dB,adelay={start}S:all=1[c{i}]"
        )
    inputs = "[base]" + "".join(f"[c{i}]" for i in range(1, len(clips) + 1))
    graph.append(f"{inputs}amix=inputs={len(clips) + 1}:duration=first:normalize=0[out]")
    raw = master.with_name("_mix.wav")
    _run([*cmd, "-filter_complex", ";".join(graph), "-map", "[out]", "-c:a", "pcm_f32le", str(raw)], "音声ミックス")

    # 音量は全体を一律に上げ、はみ出す山だけ抑える（声の大小が揺れない）
    filters: list[str] = []
    loudness = measure_lufs(raw, ffmpeg)
    if loudness > -69.0:  # 無音なら何もしない
        limit = 10 ** (config.peak_limit_db / 20)
        limiter = f"alimiter=limit={limit:.4f}:attack=2:release=60:level=disabled"
        gain = config.loudness_target_lufs - loudness
        probe = master.with_name("_probe.wav")
        _run(
            [ffmpeg, "-y", "-i", str(raw), "-af", f"volume={gain:.2f}dB,{limiter}", "-c:a", "pcm_f32le", str(probe)],
            "音量調整",
        )
        # 抑えた分だけ小さくなるので1回だけ補正する
        gain += config.loudness_target_lufs - measure_lufs(probe, ffmpeg)
        probe.unlink()
        filters = [f"volume={gain:.2f}dB", limiter]
    filters.append(f"apad,atrim=end_sample={total_samples}")
    _run(
        [ffmpeg, "-y", "-i", str(raw), "-af", ",".join(filters), "-ar", str(rate), "-ac", "2",
         "-c:a", "pcm_s16le", str(master)],
        "音量調整",
    )
    raw.unlink()
    return master
