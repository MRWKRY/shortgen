"""設定の読み込みと ffmpeg の検出。"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shortgen.utils.yaml_io import load_yaml


def get_project_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").exists() and (parent / "configs").exists():
            return parent
    raise RuntimeError("プロジェクトルート（pyproject.toml と configs/ のある場所）が見つかりません。")


def load_config_file(path: str | Path | None, default_name: str) -> dict[str, Any]:
    """明示パス、無ければ configs/<default_name> を辞書として読む。"""
    target = Path(path) if path else get_project_root() / "configs" / default_name
    if not target.exists():
        raise FileNotFoundError(f"設定ファイルが見つかりません: {target}")
    data = load_yaml(target) or {}
    if not isinstance(data, dict):
        raise ValueError(f"設定ファイルの形式が不正です: {target}")
    return data


def find_tool(name: str, configured: str | None = None) -> str | None:
    """設定値 → 環境変数（FFMPEG_PATH 等）→ PATH → WinGet の順に実行ファイルを探す。"""
    candidates = [configured, os.environ.get(f"{name.upper()}_PATH"), shutil.which(name)]
    local_app = os.environ.get("LOCALAPPDATA")
    if os.name == "nt" and local_app:
        candidates.append(str(Path(local_app) / "Microsoft/WinGet/Links" / f"{name}.exe"))
    for cand in candidates:
        if cand and Path(cand).is_file():
            return str(cand)
    return None


@dataclass
class AppConfig:
    ffmpeg_path: str | None = None
    ffprobe_path: str | None = None
    fps: int = 30
    width: int = 1080
    height: int = 1920
    preview_width: int = 540
    preview_height: int = 960
    crf: int = 18
    voicevox_url: str = "http://127.0.0.1:50021"
    voicevox_timeout_sec: float = 30.0
    cache_dir: str = ".cache/voice"
    sample_rate: int = 48000
    loudness_target_lufs: float = -14.0
    peak_limit_db: float = -2.0
    cut_margin_before_sec: float = 0.1
    cut_margin_after_sec: float = 0.1
    segment_gap_sec: float = 0.05
    tighten_to_audio: bool = True
    min_cut_duration_sec: float = 1.5
    max_total_sec: float = 180.0
    llm_model: str = "gemini-3.8-flash"
    llm_api_key_env: str = "GEMINI_API_KEY"
    llm_timeout_sec: float = 180.0

    @classmethod
    def load(cls, path: str | Path | None = None) -> "AppConfig":
        raw = load_config_file(path, "config.yaml")
        flat: dict[str, Any] = {}
        for section in ("video", "audio", "timeline"):
            flat.update(raw.get(section) or {})
        vv = raw.get("voicevox") or {}
        for src, dst in (("url", "voicevox_url"), ("timeout_sec", "voicevox_timeout_sec"), ("cache_dir", "cache_dir")):
            if src in vv:
                flat[dst] = vv[src]
        flat.update({f"llm_{k}": v for k, v in (raw.get("llm") or {}).items()})
        unknown = set(flat) - set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError(f"config.yaml に不明な項目があります: {sorted(unknown)}")
        flat["ffmpeg_path"] = find_tool("ffmpeg", flat.get("ffmpeg_path"))
        flat["ffprobe_path"] = find_tool("ffprobe")
        return cls(**flat)

    @property
    def cache_path(self) -> Path:
        p = Path(self.cache_dir)
        return p if p.is_absolute() else get_project_root() / p

    def require_ffmpeg(self) -> str:
        if not self.ffmpeg_path:
            raise RuntimeError(
                "ffmpeg が見つかりません。インストールするか config.yaml の video.ffmpeg_path を設定してください。"
            )
        return self.ffmpeg_path
