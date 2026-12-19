"""カット表から、以降の全工程が読み書きする構造化データ（scene_spec）を組み立てる。

音声・字幕・尺に必要な情報だけを持つ。演出とカメラは演出プラン（plan.yaml）に分けてある。
"""

from __future__ import annotations

import re
from typing import Any

from shortgen.audio.casting import CastConfig
from shortgen.config import AppConfig
from shortgen.cuttable.parser import ParsedCut, ParsedCuttable
from shortgen.utils.text_utils import normalize_for_match

VOICE_PARAM_KEYS = (
    "speedScale", "pitchScale", "intonationScale", "volumeScale", "prePhonemeLength", "postPhonemeLength",
)
_TIMED_DIRECTION_RE = re.compile(r"[0-9]+(?:\.[0-9]+)?\s*秒")


def apply_reading_replacements(text: str, user_dict: dict[str, Any]) -> str:
    """字幕の表示は変えず、VOICEVOX に送る読みだけを置き換える。"""
    cleaned = text.strip().replace("「", "").replace("」", "")
    replacements = {str(k): str(v) for k, v in (user_dict.get("reading_replacements") or {}).items()}
    if replacements:
        # 1回の走査で最長一致。「F〜A」と「Aクラス」のような重なりで連鎖置換が起きるのを防ぐ
        pattern = re.compile("|".join(re.escape(k) for k in sorted(replacements, key=len, reverse=True)))
        cleaned = pattern.sub(lambda m: replacements[m.group(0)], cleaned)
    return cleaned.replace("――", "、").replace("……", "、").strip()


def _is_blackout(cut: ParsedCut) -> bool:
    return normalize_for_match(cut.camera_text) == "暗転"


def _has_timed_direction(cut: ParsedCut) -> bool:
    """「0.2秒」「1秒以内に」など、表の秒数を守るべき演出指定があるか。"""
    return bool(_TIMED_DIRECTION_RE.search(normalize_for_match(f"{cut.camera_text} {cut.action_text}")))


def _drop_opening_blackout(cuts: list[ParsedCut]) -> list[ParsedCut]:
    """冒頭の暗転を飛ばし、最初のコマから映像を見せる（字幕の付いた暗転と、途中・末尾の暗転は残す）。"""
    first = next((i for i, c in enumerate(cuts) if c.subtitle_segments or not _is_blackout(c)), 0)
    return cuts[first:]


def build_spec(
    parsed: ParsedCuttable,
    *,
    config: AppConfig,
    cast: CastConfig,
    user_dict: dict[str, Any],
    preview: bool = False,
    source_cuttable: str | None = None,
) -> dict[str, Any]:
    aliases = cast.speaker_aliases()
    prev_speaker: str | None = None
    cuts: list[dict[str, Any]] = []
    for cut in _drop_opening_blackout(parsed.cuts):
        warnings: list[str] = []
        segments: list[dict[str, Any]] = []
        for seg in cut.subtitle_segments:
            spk = cast.resolve_speaker(
                is_dialogue=seg.is_dialogue,
                speaker_col_value=seg.speaker_col_value,
                camera_text=cut.camera_text,
                action_text=cut.action_text,
                subtitle_text=seg.text,
                prev_dialogue_speaker=prev_speaker,
                actor_aliases=aliases,
            )
            if seg.is_dialogue and spk["speaker_name"]:
                prev_speaker = spk["speaker_name"]

            override = cast.line_overrides.get(f"{cut.cut_id}_{seg.seg_index}") or {}
            voice_params = dict(spk["voice_params"])
            voice_params.update({k: float(override[k]) for k in VOICE_PARAM_KEYS if k in override})
            audio_effect = {**spk["audio_effect"], **(override.get("audio_effect") or {})}
            audio_file = seg.voice_override_path or override.get("audio_file")
            if audio_file or spk["audio_source_pref"] == "user":
                source = "user"
            elif spk["speaker_source"] == "unassigned":
                source = "none"
                warnings.append(f"話者未割り当て: {spk['speaker_reason']}")
            else:
                source = "voicevox"

            segments.append({
                "seg_index": seg.seg_index,
                "text": seg.text,
                "reading_text": apply_reading_replacements(seg.text, user_dict),
                "is_dialogue": seg.is_dialogue,
                "speaker_name": spk["speaker_name"],
                "speaker_role": spk["speaker_role"],
                "speaker_source": spk["speaker_source"],
                "speaker_reason": spk["speaker_reason"],
                "voicevox_speaker": spk["voicevox_speaker"],
                "voicevox_style": spk["voicevox_style"],
                "voice_params": voice_params,
                "audio_effect": audio_effect,
                "audio_source": source,
                "audio_file": str(audio_file) if audio_file else None,
                "mora_file": None,
                "audio_duration_sec": 0.0,
                "subtitle_color": spk["subtitle_color"],
            })
        cuts.append({
            "cut_id": cut.cut_id,
            "location": cut.location,
            "duration_hint": cut.duration_hint,
            "keep_hint_duration": _is_blackout(cut) or _has_timed_direction(cut),
            "is_blackout": _is_blackout(cut),
            "camera_text": cut.camera_text,
            "action_text": cut.action_text,
            "subtitles": segments,
            "sfx": [],
            "warnings": warnings,
        })

    return {
        "project": {
            "title": parsed.title,
            "source_cuttable": source_cuttable,
            "width": config.preview_width if preview else config.width,
            "height": config.preview_height if preview else config.height,
            "fps": config.fps,
        },
        "locations": parsed.locations,
        "cuts": cuts,
        "warnings": list(parsed.warnings),
    }
