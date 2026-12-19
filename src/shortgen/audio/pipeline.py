"""セグメント単位の音声生成・ユーザー音源適用・クレジット収集パイプライン。"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from shortgen.audio.casting import CastConfig
from shortgen.audio.user_audio import (
    convert_to_wav_if_needed,
    get_audio_duration_sec,
    resolve_user_audio_path,
)
from shortgen.audio.voicevox import VoicevoxClient, compute_synthesis_cache_key
from shortgen.config import AppConfig, get_project_root


@dataclass
class AudioPipelineStats:
    synthesized_count: int = 0
    cache_hit_count: int = 0
    user_audio_count: int = 0
    skipped_unassigned_count: int = 0
    effect_applied_count: int = 0
    used_voicevox_characters: list[str] = field(default_factory=list)
    used_user_audio_files: list[str] = field(default_factory=list)


def process_scene_audio(
    spec: dict[str, Any],
    *,
    out_dir: str | Path,
    config: AppConfig,
    cast: CastConfig,
    client: VoicevoxClient,
    user_dict: dict[str, Any] | None = None,
    logger: logging.Logger | None = None,
) -> AudioPipelineStats:
    """`scene_spec` 内の全字幕セグメントについて音声を確定・配置し実長を記録する。"""
    out_path = Path(out_dir)
    audio_dir = out_path / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = config.cache_path

    root = get_project_root()
    search_dirs = [Path.cwd(), out_path, root]
    src_cuttable = spec.get("project", {}).get("source_cuttable")
    if src_cuttable:
        search_dirs.insert(0, Path(src_cuttable).resolve().parent)

    stats = AudioPipelineStats()
    seen_vv_chars: set[str] = set()
    seen_user_files: set[str] = set()

    # VOICEVOX ユーザー辞書は未キャッシュ文の初回合成時のみ遅延同期（全キャッシュ時はオフライン動作可）
    dict_words = (user_dict or {}).get("user_dict_words") or []
    dict_synced = False

    for cut in spec.get("cuts", []):
        cid = int(cut["cut_id"])
        for sub in cut.get("subtitles", []):
            sidx = int(sub["seg_index"])
            out_wav = audio_dir / f"cut_{cid:02d}_seg_{sidx:02d}.wav"
            out_query = audio_dir / f"cut_{cid:02d}_seg_{sidx:02d}.query.json"

            # 1) 明示のユーザー指定音声または役丸ごとユーザー音声
            # （再ビルド時に既存 scene_spec.json の voicevox/mock_tts 生成済み audio_file を誤ってユーザー音声扱いしない）
            role_name = sub.get("speaker_role")
            is_user_pref = sub.get("audio_source") == "user" or (
                role_name in cast.roles and cast.roles[role_name].audio_source == "user"
            )
            explicit_path = sub.get("audio_file") if is_user_pref else None
            if is_user_pref:
                resolved = resolve_user_audio_path(
                    explicit_path=explicit_path,
                    cut_id=cid,
                    seg_index=sidx,
                    speaker_role=role_name,
                    cast=cast,
                    search_dirs=search_dirs,
                )
                if resolved is not None:
                    dur = get_audio_duration_sec(resolved, ffprobe_path=config.ffprobe_path)
                    convert_to_wav_if_needed(
                        resolved,
                        out_wav,
                        ffmpeg_path=config.ffmpeg_path,
                        sample_rate=config.sample_rate,
                    )
                    sub["audio_source"] = "user"
                    sub["audio_file"] = str(out_wav.relative_to(out_path)).replace("\\", "/")
                    sub["audio_duration_sec"] = round(dur, 4)
                    stats.user_audio_count += 1
                    seen_user_files.add(str(resolved))
                    continue

                if explicit_path:
                    raise FileNotFoundError(
                        f"カット {cid} セグメント {sidx + 1} に指定された音声ファイルが見つかりません: {explicit_path}"
                    )

            # 2) 未割り当て話者は音声スキップ（仕様第4.2節: 勝手に別声を当てない）
            if sub.get("speaker_source") == "unassigned" or not sub.get("voicevox_speaker"):
                sub["audio_source"] = "none"
                sub["audio_file"] = None
                sub["mora_file"] = None
                sub["audio_duration_sec"] = 0.0
                stats.skipped_unassigned_count += 1
                if logger:
                    logger.warning(
                        f"カット {cid} セグメント {sidx + 1}: 話者未割り当てのため音声合成をスキップしました。"
                    )
                continue

            # 3) VOICEVOX（またはモック TTS）によるキャッシュ付き合成
            vv_spk = str(sub["voicevox_speaker"])
            vv_style = str(sub.get("voicevox_style") or "ノーマル")
            reading = str(sub.get("reading_text") or sub["text"])
            audio_effect = sub.get("audio_effect")
            if dict_words and not dict_synced:
                cache_key = compute_synthesis_cache_key(
                    reading_text=reading,
                    speaker_name=vv_spk,
                    style_name=vv_style,
                    voice_params=sub.get("voice_params") or {},
                    audio_effect=audio_effect,
                    engine_tag=client.engine_tag,
                )
                if not ((cache_dir / f"{cache_key}.wav").exists() and (cache_dir / f"{cache_key}.query.json").exists()):
                    client.register_user_dict(dict_words)
                    dict_synced = True
            res = client.synthesize_cached(
                reading_text=reading,
                speaker_name=vv_spk,
                style_name=vv_style,
                voice_params=sub.get("voice_params") or {},
                cache_dir=cache_dir,
                out_wav_path=out_wav,
                out_query_path=out_query,
                audio_effect=audio_effect,
            )
            if audio_effect and audio_effect.get("enabled"):
                stats.effect_applied_count += 1
            dur = get_audio_duration_sec(res.wav_path)
            sub["audio_source"] = client.engine_tag
            sub["audio_file"] = str(res.wav_path.relative_to(out_path)).replace("\\", "/")
            sub["mora_file"] = str(res.query_path.relative_to(out_path)).replace("\\", "/")
            sub["audio_duration_sec"] = round(dur, 4)

            if res.cache_hit:
                stats.cache_hit_count += 1
            else:
                stats.synthesized_count += 1
            if vv_spk not in seen_vv_chars:
                seen_vv_chars.add(vv_spk)
                stats.used_voicevox_characters.append(vv_spk)

    stats.used_user_audio_files = sorted(seen_user_files)
    return stats
