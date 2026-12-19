"""ビルド結果のまとめ report.md。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from shortgen.audio.pipeline import AudioPipelineStats


def write_report(
    spec: dict[str, Any], path: Path, *, audio_stats: AudioPipelineStats, mock_voice: bool
) -> Path:
    fps = spec["project"]["fps"]
    cuts = spec["cuts"]
    subs = [(c, s) for c in cuts for s in c["subtitles"]]
    n_chunks = sum(len(s["chunks"]) for _, s in subs)
    lines = [
        f"# ビルドレポート: {spec['project']['title']}",
        "",
        "## まとめ",
        f"- 解像度: {spec['project']['width']}×{spec['project']['height']} / {fps}fps",
        f"- カット数: {len(cuts)}",
        f"- 長さ: **{spec['total_sec']:.2f} 秒**（表の合計 {sum(c['duration_hint'] for c in cuts):.1f} 秒）",
        f"- 音声: {'**仮音声で生成**' if mock_voice else 'VOICEVOX（実音声）'}"
        f"（新規 {audio_stats.synthesized_count}・使い回し {audio_stats.cache_hit_count}"
        f"・ユーザー音声 {audio_stats.user_audio_count}・未割り当て {audio_stats.skipped_unassigned_count}）",
        f"- 大テロップ: {n_chunks} 枚",
        "",
        "## 注意",
    ]
    warnings = [*spec["warnings"], *(f"カット {c['cut_id']}: {w}" for c in cuts for w in c["warnings"])]
    lines += [f"- {w}" for w in warnings] or ["- なし"]

    lines += ["", "## カット別の長さ", "", "| # | 場所 | 開始(秒) | 表の秒 | 実際の秒 | 声の合計(秒) |", "|---|---|---:|---:|---:|---:|"]
    for c in cuts:
        voice = sum(s["audio_duration_sec"] for s in c["subtitles"])
        lines.append(
            f"| {c['cut_id']} | {c['location'] or '―'} | {c['start_frame'] / fps:.2f} | {c['duration_hint']:.1f} "
            f"| {c['frames'] / fps:.2f} | {voice:.2f} |"
        )

    lines += ["", "## セリフの話者（自動推定の確認用）", "", "| # | 話者 | 声 | セリフ | 根拠 |", "|---|---|---|---|---|"]
    for c, s in subs:
        if s["is_dialogue"]:
            lines.append(
                f"| {c['cut_id']} | {s['speaker_name'] or '不明'} | {s['voicevox_speaker'] or s['audio_source']} "
                f"| {s['text']} | {s['speaker_reason']} |"
            )

    lines += ["", "## 大テロップの区切り", "", "| # | 開始(秒) | 表示(秒) | 横幅(%) | 文字 |", "|---|---:|---:|---:|---|"]
    for c, s in subs:
        for ch in s["chunks"]:
            lines.append(
                f"| {c['cut_id']} | {ch['start_frame'] / fps:.2f} | {(ch['end_frame'] - ch['start_frame']) / fps:.2f} "
                f"| {min(ch['scales']) * 100:.0f} | {' ／ '.join(ch['lines'])} |"
            )
    path.write_text("\n".join([*lines, ""]), encoding="utf-8")
    return path
