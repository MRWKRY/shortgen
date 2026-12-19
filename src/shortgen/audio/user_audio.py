"""ユーザー指定音源の解決と実音声尺（秒数）の取得（第4.1節）。"""

from __future__ import annotations

import shutil
import subprocess
import wave
from pathlib import Path

from shortgen.audio.casting import CastConfig
from shortgen.config import AppConfig


def get_audio_duration_sec(path: str | Path, *, ffprobe_path: str | None = None) -> float:
    """音声ファイル（WAV / MP3 / OGG / FLAC）の実長（秒）を返す。"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"音声ファイルが見つかりません: {p}")

    if p.suffix.lower() == ".wav":
        with wave.open(str(p), "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            if rate <= 0:
                raise ValueError(f"WAV サンプルレートが不正です: {p}")
            return frames / float(rate)

    if ffprobe_path:
        proc = subprocess.run(
            [
                ffprobe_path,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(p),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return float(proc.stdout.strip())

    raise RuntimeError(
        f"非 WAV 音声 '{p.name}' の長さ取得には ffprobe が必要です（PATH または FFPROBE_PATH を設定するか .wav に変換してください）。"
    )


def convert_to_wav_if_needed(
    src_path: Path,
    dest_wav_path: Path,
    *,
    ffmpeg_path: str | None = None,
    sample_rate: int = 48000,
) -> Path:
    """ユーザー音声を `dest_wav_path` へ配置する（非 WAV の場合は ffmpeg で WAV 変換）。"""
    dest_wav_path.parent.mkdir(parents=True, exist_ok=True)
    if src_path.suffix.lower() == ".wav":
        if src_path.resolve() != dest_wav_path.resolve():
            shutil.copy2(src_path, dest_wav_path)
        return dest_wav_path
    if not ffmpeg_path:
        raise RuntimeError(
            f"非 WAV 音声 '{src_path}' を扱うには ffmpeg が必要です。"
        )
    proc = subprocess.run(
        [
            ffmpeg_path,
            "-y",
            "-i",
            str(src_path),
            "-ar",
            str(sample_rate),
            "-ac",
            "2",
            str(dest_wav_path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg による音声変換に失敗しました ({src_path}): {proc.stderr}")
    return dest_wav_path


def resolve_user_audio_path(
    *,
    explicit_path: str | None,
    cut_id: int,
    seg_index: int,
    speaker_role: str | None,
    cast: CastConfig,
    search_dirs: list[Path],
) -> Path | None:
    """明示指定または役ごとのファイル名規則からユーザー音声ファイルを探索する。"""
    candidates: list[str] = []
    if explicit_path:
        candidates.append(explicit_path)
    elif speaker_role and speaker_role in cast.roles:
        rc = cast.roles[speaker_role]
        if rc.audio_source == "user":
            pattern = rc.user_audio_pattern or "voice/{role}_{cut:02d}_{seg:02d}.wav"
            # 1始まりと0始まりの両規則を試行
            candidates.append(
                pattern.format(role=speaker_role, cut=cut_id, seg=seg_index + 1)
            )
            candidates.append(
                pattern.format(role=speaker_role, cut=cut_id, seg=seg_index)
            )
            candidates.append(f"voice/{speaker_role}_{cut_id}_{seg_index + 1}.wav")

    for cand in candidates:
        p = Path(cand)
        if p.is_absolute() and p.exists():
            return p
        for base in search_dirs:
            full = base / p
            if full.exists():
                return full
    return None
