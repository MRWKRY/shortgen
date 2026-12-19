"""VOICEVOX ENGINE HTTP API クライアント & SHA-256 音声キャッシュ（第4.1節）。"""

from __future__ import annotations

import json
import shutil
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from shortgen.audio.effects import apply_audio_effect
from shortgen.utils.text_utils import normalize_for_match, sha256_text


class VoicevoxError(RuntimeError):
    """VOICEVOX クライアント基底例外。"""


class VoicevoxConnectionError(VoicevoxError):
    """VOICEVOX ENGINE へ接続できない場合の例外。"""


class VoicevoxSpeakerNotFoundError(VoicevoxError):
    """話者名・スタイル名から ID を解決できない場合の例外。"""


@dataclass
class SynthesisResult:
    wav_path: Path
    query_path: Path
    cache_hit: bool
    style_id: int
    speaker_name: str
    style_name: str


def compute_synthesis_cache_key(
    *,
    reading_text: str,
    speaker_name: str,
    style_name: str,
    voice_params: dict[str, Any],
    audio_effect: dict[str, Any] | None = None,
    engine_tag: str = "voicevox",
) -> str:
    """テキスト＋話者＋スタイル＋各種パラメータ＋エフェクト設定から決定論的キャッシュキーを生成する。"""
    normalized_params = json.dumps(voice_params, sort_keys=True, ensure_ascii=False)
    eff = audio_effect if (audio_effect and audio_effect.get("enabled")) else {"enabled": False}
    normalized_eff = json.dumps(eff, sort_keys=True, ensure_ascii=False)
    return sha256_text(engine_tag, speaker_name, style_name, reading_text, normalized_params, normalized_eff)[:24]


class VoicevoxClient:
    """標準ライブラリ (`urllib.request`) のみで動作する VOICEVOX HTTP クライアント。"""

    engine_tag = "voicevox"

    def __init__(self, base_url: str = "http://127.0.0.1:50021", timeout_sec: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec
        self._speakers_cache: list[dict[str, Any]] | None = None
        self._mora_counts: dict[str, int] | None = None

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any | None = None,
    ) -> bytes:
        url = f"{self.base_url}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        data: bytes | None = None
        headers: dict[str, str] = {}
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_sec) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise VoicevoxError(
                f"VOICEVOX API エラー ({method} {path}): HTTP {exc.code} — {body}"
            ) from exc
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as exc:
            raise VoicevoxConnectionError(
                f"VOICEVOX ENGINE ({self.base_url}) に接続できません: {exc}\n"
                "対策: 1) VOICEVOX アプリまたは VOICEVOX ENGINE を起動してください。\n"
                "      2) 未起動のまま字幕・尺・構成を確認する場合は `--mock-voice` を付けて実行してください。"
            ) from exc

    def get_speakers(self, *, force_refresh: bool = False) -> list[dict[str, Any]]:
        """`GET /speakers` で話者・スタイル一覧を取得する（ID はハードコードしない）。"""
        if self._speakers_cache is not None and not force_refresh:
            return self._speakers_cache
        raw = self._request("GET", "/speakers")
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, list):
            raise VoicevoxError("VOICEVOX /speakers の応答形式が不正です。")
        self._speakers_cache = parsed
        return parsed

    def list_speaker_styles(self) -> list[tuple[str, str, int]]:
        """`(キャラ名, スタイル名, style_id)` の一覧を返す。"""
        rows: list[tuple[str, str, int]] = []
        for spk in self.get_speakers():
            sp_name = str(spk.get("name", ""))
            for st in spk.get("styles") or []:
                rows.append((sp_name, str(st.get("name", "")), int(st["id"])))
        return rows

    def resolve_style_id(self, speaker_name: str, style_name: str) -> int:
        """キャラ名＋スタイル名から VOICEVOX style ID を動的に解決する。"""
        speakers = self.get_speakers()
        available: list[str] = []
        for spk in speakers:
            sp_name = str(spk.get("name", ""))
            for st in spk.get("styles") or []:
                st_name = str(st.get("name", ""))
                available.append(f"{sp_name} / {st_name} (id={st.get('id')})")
                if sp_name == speaker_name and st_name == style_name:
                    return int(st["id"])

        cand_text = "\n".join(f"  - {item}" for item in available[:40])
        if len(available) > 40:
            cand_text += f"\n  ... 他 {len(available) - 40} 件"
        raise VoicevoxSpeakerNotFoundError(
            f"VOICEVOX 話者 '{speaker_name}'（スタイル '{style_name}'）を /speakers から解決できませんでした。\n"
            f"利用可能な話者・スタイル一覧:\n{cand_text}"
        )

    def register_user_dict(self, words: list[dict[str, Any]]) -> int:
        """`user_dict.yaml` の単語を VOICEVOX ユーザー辞書 API (`POST /user_dict_word`) に登録する。

        同じ単語が登録済みなら飛ばす（実行のたびに重複が増えるのを防ぐ）。
        """
        if not words:
            return 0
        raw = json.loads(self._request("GET", "/user_dict").decode("utf-8"))
        existing = {(normalize_for_match(str(w.get("surface", ""))), w.get("pronunciation")) for w in raw.values()}
        count = 0
        for entry in words:
            surface = str(entry.get("surface", "")).strip()
            pronunciation = str(entry.get("pronunciation", "")).strip()
            if not surface or not pronunciation:
                continue
            if (normalize_for_match(surface), pronunciation) in existing:
                continue
            params = {
                "surface": surface,
                "pronunciation": pronunciation,
                "accent_type": int(entry.get("accent_type", 1)),
                "word_type": str(entry.get("word_type", "PROPER_NOUN")),
                "priority": int(entry.get("priority", 5)),
            }
            self._request("POST", "/user_dict_word", params=params)
            count += 1
        return count

    def audio_query(self, text: str, style_id: int) -> dict[str, Any]:
        raw = self._request("POST", "/audio_query", params={"text": text, "speaker": style_id})
        return json.loads(raw.decode("utf-8"))

    def count_moras(self, text: str) -> int:
        """文の一部を読んだときのモーラ数（字幕の切り替え時刻の計算に使う）。"""
        style_id = int(self.get_speakers()[0]["styles"][0]["id"])
        raw = self._request("POST", "/accent_phrases", params={"text": text, "speaker": style_id})
        return sum(len(p["moras"]) for p in json.loads(raw.decode("utf-8")))

    def count_moras_cached(self, text: str, cache_dir: str | Path) -> int:
        path = Path(cache_dir) / f"mora_counts_{self.engine_tag}.json"
        if self._mora_counts is None:
            self._mora_counts = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if text not in self._mora_counts:
            self._mora_counts[text] = self.count_moras(text)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(self._mora_counts, ensure_ascii=False, indent=1), encoding="utf-8")
        return self._mora_counts[text]

    def synthesis(self, query_data: dict[str, Any], style_id: int) -> bytes:
        return self._request("POST", "/synthesis", params={"speaker": style_id}, json_body=query_data)

    def synthesize_cached(
        self,
        *,
        reading_text: str,
        speaker_name: str,
        style_name: str,
        voice_params: dict[str, Any],
        cache_dir: str | Path,
        out_wav_path: str | Path,
        out_query_path: str | Path | None = None,
        audio_effect: dict[str, Any] | None = None,
    ) -> SynthesisResult:
        """SHA-256 キャッシュを参照し、未合成の場合のみ VOICEVOX で合成する。"""
        cdir = Path(cache_dir)
        cdir.mkdir(parents=True, exist_ok=True)

        key = compute_synthesis_cache_key(
            reading_text=reading_text,
            speaker_name=speaker_name,
            style_name=style_name,
            voice_params=voice_params,
            audio_effect=audio_effect,
            engine_tag=self.engine_tag,
        )
        cached_wav = cdir / f"{key}.wav"
        cached_query = cdir / f"{key}.query.json"
        out_wav = Path(out_wav_path)
        out_query = Path(out_query_path) if out_query_path else out_wav.with_suffix(".query.json")
        out_wav.parent.mkdir(parents=True, exist_ok=True)

        style_id: int | None = None
        if cached_wav.exists() and cached_query.exists():
            shutil.copy2(cached_wav, out_wav)
            shutil.copy2(cached_query, out_query)
            qmeta = json.loads(cached_query.read_text(encoding="utf-8"))
            style_id = int(qmeta.get("_resolved_style_id", -1))
            return SynthesisResult(
                wav_path=out_wav,
                query_path=out_query,
                cache_hit=True,
                style_id=style_id,
                speaker_name=speaker_name,
                style_name=style_name,
            )

        style_id = self.resolve_style_id(speaker_name, style_name)
        query_data = self.audio_query(reading_text, style_id)
        for k in (
            "speedScale",
            "pitchScale",
            "intonationScale",
            "volumeScale",
            "prePhonemeLength",
            "postPhonemeLength",
        ):
            if k in voice_params and voice_params[k] is not None:
                query_data[k] = float(voice_params[k])
        query_data["_resolved_style_id"] = style_id
        query_data["_speaker_name"] = speaker_name
        query_data["_style_name"] = style_name

        wav_bytes = self.synthesis(query_data, style_id)
        wav_bytes = apply_audio_effect(wav_bytes, audio_effect)
        cached_wav.write_bytes(wav_bytes)
        cached_query.write_text(json.dumps(query_data, ensure_ascii=False, indent=2), encoding="utf-8")

        shutil.copy2(cached_wav, out_wav)
        shutil.copy2(cached_query, out_query)
        return SynthesisResult(
            wav_path=out_wav,
            query_path=out_query,
            cache_hit=False,
            style_id=style_id,
            speaker_name=speaker_name,
            style_name=style_name,
        )
