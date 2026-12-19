"""キャスト設定の読み込みと話者割り当て・文脈推定（第4.1節・第4.2節）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from shortgen.config import get_project_root
from shortgen.utils.text_utils import normalize_for_match
from shortgen.utils.yaml_io import load_yaml


@dataclass
class RoleVoiceConfig:
    role: str
    voicevox_speaker: str | None
    voicevox_style: str | None
    audio_source: str  # "voicevox" | "user"
    user_audio_pattern: str | None = None
    voice_params: dict[str, float] = field(default_factory=dict)
    audio_effect: dict[str, Any] = field(default_factory=lambda: {"enabled": False})
    subtitle_color: str = "#FFFFFF"
    credit: str | None = None


@dataclass
class CastConfig:
    roles: dict[str, RoleVoiceConfig]
    characters: dict[str, str | None]  # character_name -> role_name or None(明示未割り当て)
    line_overrides: dict[str, dict[str, Any]]

    @classmethod
    def load(cls, path: str | Path | None = None) -> "CastConfig":
        root = get_project_root()
        target = Path(path) if path else (root / "configs" / "cast.yaml")
        raw = load_yaml(target) if target.exists() else {}
        if not isinstance(raw, dict):
            raw = {}

        default_vp = {
            str(k): float(v)
            for k, v in ((raw.get("defaults") or {}).get("voice_params") or {}).items()
        }
        roles: dict[str, RoleVoiceConfig] = {}
        for role_name, rdata in (raw.get("roles") or {}).items():
            if not isinstance(rdata, dict):
                continue
            role_vp = {
                str(k): float(v)
                for k, v in (rdata.get("voice_params") or {}).items()
            }
            roles[str(role_name)] = RoleVoiceConfig(
                role=str(role_name),
                voicevox_speaker=rdata.get("voicevox_speaker"),
                voicevox_style=rdata.get("voicevox_style"),
                audio_source=str(rdata.get("audio_source", "voicevox")),
                user_audio_pattern=rdata.get("user_audio_pattern"),
                voice_params={**default_vp, **role_vp},
                audio_effect=(
                    dict(rdata.get("audio_effect"))
                    if isinstance(rdata.get("audio_effect"), dict)
                    else {"enabled": False}
                ),
                subtitle_color=str(rdata.get("subtitle_color", "#FFFFFF")),
                credit=rdata.get("credit"),
            )

        characters: dict[str, str | None] = {}
        for ch_name, role_val in (raw.get("characters") or {}).items():
            characters[str(ch_name)] = str(role_val) if role_val is not None else None

        line_overrides = dict(raw.get("line_overrides") or {})
        return cls(roles=roles, characters=characters, line_overrides=line_overrides)

    def speaker_aliases(self) -> list[tuple[str, list[str]]]:
        """話者推定で探す人物名。cast.yaml の characters に書いた名前がそのまま使われる。"""
        return [(name, [name]) for name in self.characters if name != "ナレーション"]

    def resolve_speaker(
        self,
        *,
        is_dialogue: bool,
        speaker_col_value: str | None,
        camera_text: str,
        action_text: str,
        subtitle_text: str,
        prev_dialogue_speaker: str | None,
        actor_aliases: list[tuple[str, list[str]]],
    ) -> dict[str, Any]:
        """字幕 1 セグメントの話者・役・VOICEVOX ターゲット・推定理由を解決する。

        仕様第4.2節に基づき:
        - 「」外（地の文・モノローグ）は必ずナレーション。
        - キャラクターが特定できたが cast.yaml 上で役名が未割り当て（None または未登録）の場合、
          勝手に別キャラを割り当てず `speaker_source="unassigned"` を返す。
        """
        if not is_dialogue:
            return self._build_role_result(
                character_name="ナレーション",
                role_name=self.characters.get("ナレーション", "ナレーション"),
                source="narration_default",
                reason="「」外の地の文・モノローグのためナレーションを割り当てました。",
            )

        # 1) 話者列による明示指定
        if speaker_col_value:
            cand = normalize_for_match(speaker_col_value)
            # 話者列に直接 roles キー（例: 少女）が書かれている場合にも対応
            if cand in self.roles and cand not in self.characters:
                return self._build_role_result(
                    character_name=cand,
                    role_name=cand,
                    source="column",
                    reason=f"話者列の明示指定 '{cand}' を使用しました。",
                )
            role_name = self.characters.get(cand)
            return self._build_role_result(
                character_name=cand,
                role_name=role_name,
                source="column",
                reason=f"話者列の指定 '{cand}' からキャスト設定を参照しました。",
                explicitly_missing=cand not in self.characters or role_name is None,
            )

        # 2) 文脈推定（カメラ主役 -> アクション内のキャラ -> 直前カットのセリフ話者）
        inferred_char, reason = self._infer_character(
            camera_text=camera_text,
            action_text=action_text,
            subtitle_text=subtitle_text,
            prev_dialogue_speaker=prev_dialogue_speaker,
            actor_aliases=actor_aliases,
        )
        if inferred_char is None:
            return {
                "speaker_name": None,
                "speaker_role": None,
                "speaker_source": "unassigned",
                "speaker_reason": "話者列が無く、カメラ・演出文脈からも発話キャラクターを特定できませんでした。",
                "voicevox_speaker": None,
                "voicevox_style": None,
                "voice_params": {},
                "audio_effect": {"enabled": False},
                "audio_source_pref": "none",
                "user_audio_pattern": None,
                "subtitle_color": "#FFF176",
            }

        role_name = self.characters.get(inferred_char)
        if inferred_char not in self.characters or role_name is None:
            return {
                "speaker_name": inferred_char,
                "speaker_role": None,
                "speaker_source": "unassigned",
                "speaker_reason": (
                    f"{reason} ただし cast.yaml で '{inferred_char}' の役が未指定のため、"
                    "誤割り当て防止として自動音声を割り当てませんでした。"
                ),
                "voicevox_speaker": None,
                "voicevox_style": None,
                "voice_params": {},
                "audio_effect": {"enabled": False},
                "audio_source_pref": "none",
                "user_audio_pattern": None,
                "subtitle_color": "#FFF176",
            }

        return self._build_role_result(
            character_name=inferred_char,
            role_name=role_name,
            source="inferred",
            reason=reason,
        )

    def _build_role_result(
        self,
        *,
        character_name: str,
        role_name: str | None,
        source: str,
        reason: str,
        explicitly_missing: bool = False,
    ) -> dict[str, Any]:
        if role_name is None or role_name not in self.roles or explicitly_missing:
            return {
                "speaker_name": character_name,
                "speaker_role": None,
                "speaker_source": "unassigned",
                "speaker_reason": (
                    f"{reason}（cast.yaml に '{character_name}' の有効な役割り当てがありません）"
                ),
                "voicevox_speaker": None,
                "voicevox_style": None,
                "voice_params": {},
                "audio_effect": {"enabled": False},
                "audio_source_pref": "none",
                "user_audio_pattern": None,
                "subtitle_color": "#FFF176",
            }

        rc = self.roles[role_name]
        return {
            "speaker_name": character_name,
            "speaker_role": rc.role,
            "speaker_source": source,
            "speaker_reason": reason,
            "voicevox_speaker": rc.voicevox_speaker,
            "voicevox_style": rc.voicevox_style,
            "voice_params": dict(rc.voice_params),
            "audio_effect": dict(rc.audio_effect),
            "audio_source_pref": rc.audio_source,
            "user_audio_pattern": rc.user_audio_pattern,
            "subtitle_color": rc.subtitle_color,
        }

    def _infer_character(
        self,
        *,
        camera_text: str,
        action_text: str,
        subtitle_text: str,
        prev_dialogue_speaker: str | None,
        actor_aliases: list[tuple[str, list[str]]],
    ) -> tuple[str | None, str]:
        cam_norm = normalize_for_match(camera_text)
        act_norm = normalize_for_match(action_text)
        sub_norm = normalize_for_match(subtitle_text)

        # 画面カメラに最初に映る（かつ「主人公の肩越し」などの視点側でない）人物を優先探索
        # まず、主人公以外の発話候補キャラがカメラの主対象になっていないかを確認する
        def find_mentions(txt: str) -> list[str]:
            hits: list[tuple[int, str]] = []
            for canonical_name, aliases in actor_aliases:
                for alias in aliases:
                    idx = txt.find(normalize_for_match(alias))
                    if idx >= 0:
                        hits.append((idx, canonical_name))
                        break
            hits.sort(key=lambda pair: pair[0])
            return [name for _, name in hits]

        # 分析ロボによる機械音声判定の強い手がかり
        if "判定完了" in sub_norm and ("ロボットです" in sub_norm or "クラス" in sub_norm):
            return "分析ロボ", "セリフ内容「判定完了」およびカメラ対象の分析ロボから推定しました。"

        cam_hits = find_mentions(cam_norm)
        # 肩越し／目線の場合は手前側（肩越しの対象）ではなく相手側を優先
        if cam_hits:
            for cand in cam_hits:
                if f"{cand}の肩越し" in cam_norm or f"{cand}の目線" in cam_norm:
                    continue
                return cand, f"カメラ指示 '{camera_text}' の被写体から '{cand}' と推定しました。"
            return cam_hits[0], f"カメラ指示 '{camera_text}' の言及から '{cam_hits[0]}' と推定しました。"

        act_hits = find_mentions(act_norm)
        if act_hits:
            # 「近づいてくる」「止まる」等の主語を優先
            return act_hits[0], f"演出欄 '{action_text}' の登場人物から '{act_hits[0]}' と推定しました。"

        if prev_dialogue_speaker:
            return prev_dialogue_speaker, f"直前カットのセリフ話者 '{prev_dialogue_speaker}' から継続と推定しました。"

        return None, ""
