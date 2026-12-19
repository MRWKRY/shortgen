"""AI にカット表・演出メモ・舞台を書かせ、間違いがあれば理由を添えて書き直させる。"""

from __future__ import annotations

import json
import re
from typing import Any

from shortgen.assets import AssetsConfig
from shortgen.audio.casting import CastConfig
from shortgen.config import get_project_root
from shortgen.cuttable.parser import ParsedCuttable, parse_cuttable_markdown
from shortgen.direction.memo import check_memo, default_memo
from shortgen.direction.places import BLOCKS, Place, StageError, check_stage, places_text, stage_places
from shortgen.story.llm import parse_json
from shortgen.story.prompts import _section, render_story_prompts
from shortgen.utils.text_utils import normalize_for_match

TRIES = 3
_FENCE_RE = re.compile(r"```(?:markdown|md)?\n(.*?)\n```", re.DOTALL)


def _read(name: str) -> str:
    return (get_project_root() / "prompts" / name).read_text(encoding="utf-8")


# ---- カット表 ----

def check_cuttable(parsed: ParsedCuttable, cast: CastConfig, sounds: dict[str, Any], max_total_sec: float) -> list[str]:
    cuts, bad = parsed.cuts, []
    if len(cuts) < 3:
        return ["カットが少なすぎます。"]
    if [c.cut_id for c in cuts] != list(range(cuts[0].cut_id, cuts[0].cut_id + len(cuts))):
        bad.append("カット番号 # は、1 から順番に振ってください。")
    if normalize_for_match(cuts[-1].camera_text) != "暗転":
        bad.append(f"カット{cuts[-1].cut_id}: 最後のカットの「カメラ」は「暗転」にしてください。")
    total = sum(c.duration_hint for c in cuts)
    if total > max_total_sec:
        bad.append(f"合計 {total:.0f} 秒は長すぎます。{max_total_sec:.0f} 秒以内にしてください。")
    voices = {*cast.characters, *cast.roles}
    for c in cuts:
        if normalize_for_match(c.camera_text) == "暗転":
            if c.subtitle_segments:
                bad.append(f"カット{c.cut_id}: 暗転のカットに字幕は入れないでください。")
            continue
        if not c.action_text:
            bad.append(f"カット{c.cut_id}: 「画面で起きること」が空です。")
        for s in c.subtitle_segments:
            if len(s.text) > 45:
                bad.append(f"カット{c.cut_id}: 字幕「{s.text[:15]}…」が長すぎます。「／」で区切るか、カットを分けてください。")
            who = normalize_for_match(s.speaker_col_value or "")
            if s.is_dialogue and who not in voices:
                bad.append(f"カット{c.cut_id}: 話者「{who or '空'}」には声がありません。使えるのは: {'、'.join(k for k in cast.characters if k != 'ナレーション')}")
            if not s.is_dialogue and who and who != "ナレーション":
                bad.append(f"カット{c.cut_id}: セリフは「」で囲んでください（話者「{who}」）。地の文の話者はナレーションです。")
        for x in c.sfx_directives:
            if x.name not in (sounds.get("sfx") or {}):
                bad.append(f"カット{c.cut_id}: 効果音「{x.name}」はありません。使えるのは: {'、'.join(sounds.get('sfx') or {})}")
    return bad


def write_cuttable(
    story: str, *, llm: Any, assets: AssetsConfig, cast: CastConfig, sounds: dict[str, Any], places: dict[str, Place],
    max_total_sec: float, log: Any,
) -> str:
    """ストーリーからカット表（Markdown）を作る。"""
    system, messages = render_story_prompts(story, assets=assets, max_total_sec=max_total_sec, extra={
        "places": places_text(places), "sounds": "、".join(sounds.get("sfx") or {}),
        "voices": "、".join(k for k in cast.characters if k != "ナレーション"),
    })
    for n in range(TRIES):
        text = llm.generate(system, messages)
        m = _FENCE_RE.search(text)
        text = (m.group(1) if m else text).strip() + "\n"
        try:
            bad = check_cuttable(parse_cuttable_markdown(text), cast, sounds, max_total_sec)
        except ValueError as exc:
            bad = [str(exc)]
        if not bad:
            return text
        log.info(f"カット表に直す所が {len(bad)} か所あります（{n + 1} 回目）: {bad[0]}")
        messages = [*messages, {"role": "assistant", "content": text}, {
            "role": "user", "content": "次の点を直して、全体をもう一度、省略せずに出力してください。\n" + "\n".join(f"- {b}" for b in bad[:30]),
        }]
    raise ValueError("AI が正しいカット表を作れませんでした。残った問題:\n" + "\n".join(f"- {b}" for b in bad[:10]))


# ---- 演出メモ ----

def _cut_text(c: dict[str, Any], fps: float) -> dict[str, Any]:
    """AI に渡す1カット分の情報。字幕の塊ごとに、声が始まる秒を付ける。"""
    subs = []
    for i, s in enumerate(c["subtitles"]):
        subs.append({
            "time": f"sub{i}", "speaker": s["speaker_name"],
            "chunks": [{"time": f"sub{i}.{j}", "sec": round((ch["start_frame"] - c["start_frame"]) / fps, 2), "text": "".join(ch["lines"]) if "lines" in ch else ""}
                       for j, ch in enumerate(s["chunks"])],
            "text": s["text"],
        })
    return {"cut": c["cut_id"], "sec": round(c["frames"] / fps, 2), "camera": c["camera_text"], "action": c["action_text"], "subtitles": subs}


def write_memos(
    spec: dict[str, Any], cut_ids: list[int], *, llm: Any, places: dict[str, Place], assets: AssetsConfig, sounds: dict[str, Any],
    story: str, log: Any,
) -> dict[int, dict[str, Any]]:
    """指定したカットの演出メモを作る。直しきれないカットは無難なメモで埋める。"""
    cuts = {c["cut_id"]: c for c in spec["cuts"]}
    fps = spec["project"]["fps"]
    system = _section(_read("cuttable_to_memo.md"), "SYSTEM_PROMPT")
    for key, value in {
        "places": places_text(places), "characters": assets.prompt_lines(), "sounds": "、".join(sounds.get("sfx") or {}),
    }.items():
        system = system.replace("{" + key + "}", value)
    locations = "\n".join(f"- {k}: {v}" for k, v in spec["locations"].items())
    overview = "\n".join(f"{c['cut_id']}. [{c['location'] or '―'}] {c['action_text']}" for c in spec["cuts"])
    todo, good, messages = list(cut_ids), {}, []
    ask = (
        f"ストーリー:\n{story.strip()}\n\n場所:\n{locations}\n\n全カットの流れ:\n{overview}\n\n"
        "次のカットの演出メモを、JSON の配列で出力してください。\n"
        + json.dumps([_cut_text(cuts[i], fps) for i in todo], ensure_ascii=False)
    )
    messages.append({"role": "user", "content": ask})
    for n in range(TRIES):
        text = llm.generate(system, messages, as_json=True)
        problems: dict[int, list[str]] = {}
        try:
            data = parse_json(text)
            data = data if isinstance(data, list) else data.get("cuts") or [data]
            got = {int(m["cut"]): m for m in data if isinstance(m, dict) and str(m.get("cut", "")).isdigit()}
        except (ValueError, AttributeError) as exc:
            got, problems = {}, {i: [str(exc)] for i in todo[:1]}
        for i in todo:
            if i not in got:
                problems.setdefault(i, ["このカットのメモがありません。"])
                continue
            try:
                bad = check_memo(got[i], cuts[i], places, assets, sounds)
            except (AttributeError, TypeError, KeyError) as exc:
                bad = [f"形が決まりと違います: {exc}"]
            if bad:
                problems[i] = bad
            else:
                good[i] = got[i]
        todo = [i for i in todo if i not in good]
        if not todo:
            return good
        first = next(iter(problems.items()))
        log.info(f"演出メモに直す所があるカット: {', '.join(map(str, todo))}（{n + 1} 回目。例: カット{first[0]} {first[1][0]}）")
        messages = [*messages[:1], {"role": "assistant", "content": text}, {
            "role": "user",
            "content": f"カット {', '.join(map(str, todo))} だけを直して、JSON の配列で出力してください。\n"
            + "\n".join(f"- カット{i}: {b}" for i, bads in problems.items() for b in bads),
        }]
    before = None
    for c in spec["cuts"]:
        i = c["cut_id"]
        if i in todo:
            log.warning(f"カット{i}: AI の演出メモを直しきれないので、無難な撮り方にします。")
            good[i] = default_memo(c, places, assets, place=before)
        before = good[i]["place"] if i in good else before
    return good


# ---- 舞台 ----

def write_stage(key: str, request: str, *, llm: Any, taken: set[str], log: Any) -> dict[str, Any]:
    """「どのブロックをどこに置くか」のデータとして、新しい舞台を作る。"""
    system = _section(_read("stage.md"), "SYSTEM_PROMPT").replace("{blocks}", "、".join(f"{k}（{v}）" for k, v in BLOCKS.items()))
    messages = [{"role": "user", "content": f"作ってほしい舞台: {request.strip()}"}]
    for n in range(TRIES):
        text = llm.generate(system, messages, as_json=True)
        try:
            data = check_stage(parse_json(text), key)
            clash = [p.name for p in stage_places(key, data) if p.name in taken]
            if clash:
                raise StageError(f"places の名前「{'、'.join(clash)}」は、もう使われています。別の名前にしてください。")
            _tidy_stage(data)
            _check_space(data)
            return data
        except (ValueError, TypeError, AttributeError, KeyError) as exc:
            log.info(f"舞台に直す所があります（{n + 1} 回目）: {exc}")
            error = exc
        messages = [*messages, {"role": "assistant", "content": text}, {"role": "user", "content": f"次の点を直して、全体をもう一度出力してください: {error}"}]
    raise ValueError(f"AI が正しい舞台を作れませんでした: {error}")


def _tidy_stage(data: dict[str, Any]) -> None:
    """AI がよく間違える「板の前後」と「床の高さ」を、書き直させずに直す。"""
    blocks = data.get("blocks") or []
    for _ in range(3):  # 額縁・黒板・文字のように重なっていても、順に前へ出る
        for i, b in enumerate(blocks):
            for a in blocks[:i]:
                thin = a[4] - a[1] <= 0.3 and b[4] - b[1] <= 0.3
                if thin and a[0] <= b[0] and a[2] <= b[2] and a[3] >= b[3] and a[5] >= b[5] and a[1] <= b[1] <= a[4] + 0.1:
                    depth = b[4] - b[1]
                    b[4] = round(a[1] - 0.01, 3)
                    b[1] = round(b[4] - depth, 3)
    for p in data["places"].values():
        x, y = p["at"][:2]
        tops = [b[5] for b in blocks if b[0] <= x <= b[3] and b[1] <= y <= b[4] and b[2] <= 0.05 and b[5] <= 1.0]
        p["at"][2] = max(tops, default=0)


def _check_space(data: dict[str, Any]) -> None:
    """立ち位置と、その手前のカメラの通り道が、ブロックで埋まっていないか。"""
    blocks, bad = data.get("blocks") or [], []
    for p in stage_places("_", data):
        for depth in (0, -2, -4, -6):
            x, y = p.world(0, depth)
            for b in blocks:
                if b[0] - 0.4 < x < b[3] + 0.4 and b[1] - 0.4 < y < b[4] + 0.4 and b[5] > p.at[2] + 0.3 and b[2] < p.at[2] + 1.8:
                    bad.append(f"立ち位置「{p.name}」か、その手前 {-depth}m（カメラの場所）に、ブロック {b} が重なっています。")
    if bad:
        raise StageError("\n".join(bad[:12]))
