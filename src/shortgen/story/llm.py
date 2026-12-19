"""Gemini API の呼び出し（標準ライブラリだけで動く）。"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from shortgen.config import AppConfig

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_RETRY = {429, 500, 502, 503, 504}


class LLMError(RuntimeError):
    """AI の呼び出しに失敗した。"""


class Gemini:
    def __init__(self, config: AppConfig, *, sleep: Callable[[float], None] = time.sleep) -> None:
        self.model, self.env, self.timeout = config.llm_model, config.llm_api_key_env, config.llm_timeout_sec
        self.sleep = sleep

    def generate(self, system: str, messages: list[dict[str, str]], *, temperature: float = 0.5, as_json: bool = False) -> str:
        key = os.environ.get(self.env, "").strip()
        if not key:
            raise LLMError(f"Gemini の API キーがありません。環境変数 {self.env} に設定してください。")
        payload: dict[str, Any] = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [
                {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]} for m in messages
            ],
            "generationConfig": {"temperature": temperature, **({"responseMimeType": "application/json"} if as_json else {})},
        }
        req = urllib.request.Request(
            f"{BASE_URL}/models/{self.model}:generateContent", data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": key}, method="POST",
        )
        resp = self._send(req)
        cand = (resp.get("candidates") or [{}])[0]
        text = "".join(p["text"] for p in (cand.get("content") or {}).get("parts") or [] if "text" in p and not p.get("thought")).strip()
        if not text:
            raise LLMError(f"Gemini の応答が空でした（理由: {cand.get('finishReason') or resp.get('promptFeedback')}）。")
        if cand.get("finishReason") == "MAX_TOKENS":
            raise LLMError("Gemini の応答が長すぎて途中で切れました。ストーリーを短くするか、分けてください。")
        return text

    def _send(self, req: urllib.request.Request) -> dict[str, Any]:
        waits = [3, 10, 25]
        while True:
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "replace")
                if exc.code == 429 and "PerDay" in body.replace(" ", "").replace("perday", "PerDay"):
                    raise LLMError(
                        f"Gemini（{self.model}）の1日の使用回数の上限に達しました。日付が変わってから（米国太平洋時間の0時）もう一度実行してください。"
                        "できている所までは残っていて、続きから再開します。"
                    ) from exc
                body = body[:500]
                if exc.code not in _RETRY or not waits:
                    hint = "API キーを確かめてください。" if exc.code in (401, 403) else ""
                    raise LLMError(f"Gemini のエラー（HTTP {exc.code}）。{hint}\n{body}") from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if not waits:
                    raise LLMError(f"Gemini につながりません: {exc}") from exc
            self.sleep(waits.pop(0))


def parse_json(text: str) -> Any:
    """``` で囲まれていても読む。"""
    s = text.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[-1].rsplit("```", 1)[0]
    try:
        return json.loads(s)
    except json.JSONDecodeError as exc:
        raise ValueError(f"AI の応答が JSON として読めません: {exc}") from exc
