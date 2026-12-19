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


def attach_bgm(spec: dict[str, Any], sounds_cfg: dict[str, Any], root: Path, override: str | None = None) -> None:
    """使う BGM を spec に入れる。override は曲名（sounds.yaml）か音声ファイルのパス。"""
    cfg = sounds_cfg.get("bgm") or {}
    tracks = cfg.get("tracks") or {}
    name = override or cfg.get("default_track")
    if not name:
        return
    if name in tracks:
        track, file = dict(tracks[name]), root / tracks[name]["file"]
    elif override:
        # 音量などの決まりは既定の曲と同じにする
        track, file = dict(tracks.get(cfg.get("default_track")) or {}), Path(override).resolve()
        track["credit"] = f"BGM: {file.stem}"
        if not file.exists():
            raise FileNotFoundError(f"BGM が見つかりません: {override}")
    else:
        raise ValueError(f"sounds.yaml に無い BGM です: {name}")
    if not file.exists():
        spec["warnings"].append(f"BGM のファイルがありません: {file}")
        return
    spec["bgm_tracks"] = [{**track, "id": name, "file": str(file), "exists": True}]


def _bgm_graph(index: int, gain: float, t: dict[str, Any], total_sec: float, rate: int, voices: list[tuple[float, float]]) -> str:
    """BGM の音量変化。声の少し前から下げ始め、声が終わったらゆっくり戻す。"""
    duck = 10 ** (-float(t.get("ducking_db", 0)) / 20)
    # 0（声なし）〜1（声あり）。近い声どうしの間では戻しきらない
    parts = [f"clip((t-{a - 0.15:.3f})/0.15,0,1)*clip(({b + 0.5:.3f}-t)/0.5,0,1)" for a, b in voices]
    on = "0"
    for p in parts:
        on = f"max({on},{p})"
    fade_in, fade_out = float(t.get("fade_in_sec", 0)), float(t.get("fade_out_sec", 0))
    return (
        f"[{index}]aresample={rate},aformat=sample_fmts=fltp:channel_layouts=stereo,atrim=end={total_sec:.4f},"
        f"volume={gain:.2f}dB,volume='1-{1 - duck:.4f}*{on}':eval=frame,"
        f"afade=t=in:d={fade_in},afade=t=out:st={max(0.0, total_sec - fade_out):.3f}:d={fade_out}"
    )


def _merge(spans: list[tuple[float, float]], gap: float = 0.6) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for a, b in sorted(spans):
        if out and a - out[-1][1] < gap:
            out[-1] = (out[-1][0], max(b, out[-1][1]))
        else:
            out.append((a, b))
    return out


def _add_bgm(raw: Path, track: dict[str, Any], spec: dict[str, Any], rate: int, ffmpeg: str) -> None:
    """声と効果音の WAV に BGM を重ねる。"""
    fps = int(spec["project"]["fps"])
    voices = _merge([
        (s["start_frame"] / fps, s["start_frame"] / fps + s["audio_duration_sec"])
        for c in spec["cuts"] for s in c["subtitles"] if s.get("audio_file")
    ])
    voice_lufs = measure_lufs(raw, ffmpeg)
    if voice_lufs < -69.0:  # 声が無い動画
        voice_lufs = -20.0
    gain = voice_lufs - float(track.get("below_voice_db", 11)) - measure_lufs(Path(track["file"]), ffmpeg)
    tmp = raw.with_name("_mix_bgm.wav")
    loop = ["-stream_loop", "-1"] if track.get("loop") else []
    graph = _bgm_graph(1, gain, track, spec["total_frames"] / fps, rate, voices)
    _run(
        [ffmpeg, "-y", "-hide_banner", "-i", str(raw), *loop, "-i", track["file"], "-filter_complex",
         f"{graph}[b];[0][b]amix=inputs=2:duration=first:normalize=0[out]", "-map", "[out]", "-c:a", "pcm_f32le", str(tmp)],
        "BGM の合成",
    )
    tmp.replace(raw)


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
    tracks = [t for t in spec.get("bgm_tracks") or [] if t.get("exists")]
    _run([*cmd, "-filter_complex", ";".join(graph), "-map", "[out]", "-c:a", "pcm_f32le", str(raw)], "音声ミックス")

    if tracks:
        _add_bgm(raw, tracks[0], spec, rate, ffmpeg)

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
