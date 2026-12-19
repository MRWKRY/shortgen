"""VOICEVOX クレジット・使用音源クレジット生成（第4.3節・第10節）。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from shortgen.audio.casting import CastConfig
from shortgen.audio.pipeline import AudioPipelineStats


def build_credits_text(
    spec: dict[str, Any],
    *,
    audio_stats: AudioPipelineStats,
    cast: CastConfig,
    sounds_cfg: dict[str, Any],
    out_dir: str | Path,
    mock_voice: bool = False,
) -> Path:
    """概要欄へそのまま貼り付けられる `credits.txt` を出力する。"""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    credits_file = out_path / "credits.txt"

    lines: list[str] = []
    if audio_stats.used_voicevox_characters:
        lines.append("【音声クレジット】")
        for char_name in audio_stats.used_voicevox_characters:
            lines.append(f"VOICEVOX:{char_name}")
        lines.append("")

    # ユーザー指定音声（役単位・個別指定）
    custom_credits: list[str] = []
    for role_cfg in cast.roles.values():
        if role_cfg.audio_source == "user" and role_cfg.credit:
            custom_credits.append(role_cfg.credit)
    for uf in audio_stats.used_user_audio_files:
        custom_credits.append(f"音声ファイル: {Path(uf).name}")

    # 実際に存在する SFX・BGM
    sfx_cfg = sounds_cfg.get("sfx") or {}
    used_sfx_files: list[str] = []
    for cut in spec.get("cuts", []):
        for sfx in cut.get("sfx", []):
            if sfx.get("exists") and sfx.get("file"):
                entry = sfx_cfg.get(sfx["name"]) or {}
                label = entry.get("credit") or f"効果音: {Path(sfx['file']).name}"
                if label not in used_sfx_files:
                    used_sfx_files.append(label)

    bgm_tracks = spec.get("bgm_tracks") or []
    bgm_cfg_tracks = (sounds_cfg.get("bgm") or {}).get("tracks") or {}
    used_bgm_files: list[str] = []
    for bt in bgm_tracks:
        bfile = bt.get("file")
        if bfile and Path(bfile).exists():
            meta = bgm_cfg_tracks.get(bt["id"]) or {}
            label = meta.get("credit") or f"BGM: {Path(bfile).name}"
            if label not in used_bgm_files:
                used_bgm_files.append(label)

    if custom_credits or used_sfx_files or used_bgm_files:
        lines.append("【使用音源】")
        for item in [*custom_credits, *used_sfx_files, *used_bgm_files]:
            lines.append(item)
        lines.append("")

    if not lines:
        lines.append("（使用されたクレジット対象音声はありません）")
        lines.append("")

    if mock_voice:
        lines.append("※ 注記: このビルドは `--mock-voice`（テスト用モック音声）で生成されました。")
        lines.append("   公開・投稿前に VOICEVOX ENGINE を起動し実音声で再ビルドしてください。")
        lines.append("")

    credits_file.write_text("\n".join(lines), encoding="utf-8")
    return credits_file
