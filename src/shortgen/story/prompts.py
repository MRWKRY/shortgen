"""カット表生成用のプロンプトを組み立てる。登場人物は assets.yaml から読む。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from shortgen.assets import AssetsConfig
from shortgen.config import get_project_root


def estimate_target_duration(story_text: str, *, min_sec: float = 30.0, max_sec: float = 180.0) -> dict[str, Any]:
    """ストーリーの文字数・文数から、自然な合計尺を推定する。"""
    chars = len(re.sub(r"\s+", "", story_text))
    sentences = max(1, sum(1 for s in re.split(r"[。！？!?]+|\n+", story_text) if s.strip()))
    # 約5.5文字/秒 + 文ごとの余白 + 冒頭と末尾の暗転
    raw = chars / 5.5 + sentences * 1.15 + 4.5
    rec = max(min_sec, min(max_sec, 5.0 * round(max(min_sec, min(max_sec, raw)) / 5.0)))
    return {
        "char_count": chars,
        "sentence_count": sentences,
        "recommended_sec": rec,
        "min_suggested_sec": max(min_sec, rec - 15.0),
        "max_suggested_sec": min(max_sec, rec + 15.0),
    }


def _section(md: str, title: str) -> str:
    m = re.search(rf"##\s*{re.escape(title)}\s*\n+```(?:text|markdown)?\n(.*?)\n```", md, re.DOTALL)
    if not m:
        raise ValueError(f"プロンプトファイルに「{title}」がありません。")
    return m.group(1)


def render_story_prompts(
    story_text: str,
    *,
    assets: AssetsConfig,
    max_total_sec: float = 180.0,
    prompt_path: str | Path | None = None,
    extra: dict[str, str] | None = None,
) -> tuple[str, list[dict[str, str]]]:
    """(システムプロンプト, メッセージ列) を返す。"""
    path = Path(prompt_path) if prompt_path else get_project_root() / "prompts" / "story_to_cuttable.md"
    md = path.read_text(encoding="utf-8")
    est = estimate_target_duration(story_text, max_sec=max_total_sec)
    lo, hi, rec = (round(est[k]) for k in ("min_suggested_sec", "max_suggested_sec", "recommended_sec"))
    system = _section(md, "SYSTEM_PROMPT")
    for key, value in {
        "duration_guidance": f"ストーリーの分量に応じた自然なテンポ（目安 **{lo}〜{hi} 秒**・推奨 **{rec} 秒前後**）で構成する。",
        "max_total_sec": str(round(max_total_sec)),
        "characters": assets.prompt_lines(),
        **(extra or {}),
    }.items():
        system = system.replace("{" + key + "}", value)
    return system, [
        {"role": "user", "content": _section(md, "FEWSHOT_USER_EXAMPLE")},
        {"role": "assistant", "content": _section(md, "FEWSHOT_ASSISTANT_EXAMPLE")},
        {"role": "user", "content": f"尺の目安: {lo}〜{hi}秒（上限 {round(max_total_sec)}秒）\nストーリー:\n{story_text.strip()}"},
    ]
