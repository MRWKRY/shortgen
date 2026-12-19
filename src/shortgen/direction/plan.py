"""演出プラン（YAML）を読み、時刻を声に合わせたコマ番号へ直す。

プランは「誰が・どこで・何をして・カメラがどう動くか」をカットごとに書いたもの。
時刻の書き方（すべてカットの先頭から）:
  1.5          秒
  sub1         2番目の字幕（0 から数える）の声が始まる瞬間
  sub1.2       その字幕の、3番目の塊が出る瞬間
  end          カットの終わり
  sub1.2+0.3   上のどれかに秒を足し引きしたもの
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

from shortgen.assets import MOB, AssetsConfig
from shortgen.direction.groups import expand_cut
from shortgen.direction.places import custom_stages
from shortgen.utils.yaml_io import load_yaml

RANKS = ("F", "E", "D", "C", "B", "A")
TRACKS = {
    "head_yaw", "head_pitch", "arm_r", "arm_l", "leg_r", "leg_l", "z", "turn", "emphasis",
    "move", "side",   # 向いている方向へ進む距離 / 体の左へずれる距離（m）。歩きの足は自動
    "lean", "roll",   # 体ごと前へ / 右へ傾ける角度
}
EFFECTS = {"scan", "sparkle", "sparks", "smoke", "aura", "flash", "eyes"}
SHOTS = {"head", "body", "top"}  # top = 頭と、その上のランク文字
LIMBS = {"arm_r", "arm_l", "leg_r", "leg_l", "head"}
SETS = {"town", "alley", "dome_front", "homes", "stadium", "arena"}
TIMES = {"day", "evening", "night"}
DEFAULT_SET = {"A": "town", "B": "stadium", "C": "arena"}
_TIME_RE = re.compile(r"^(?:(sub(\d+)(?:\.(\d+))?|end|start))?\s*([+-]?\s*\d+(?:\.\d+)?)?$")


class PlanError(ValueError):
    pass


def resolve_time(value: Any, cut: dict[str, Any], fps: float) -> float:
    """時刻をカット先頭からのコマ数（小数あり）にする。"""
    m = _TIME_RE.match(str(value).strip())
    if not m or not (m.group(1) or m.group(4)):
        raise PlanError(f"カット{cut['cut_id']}: 時刻の書き方が分かりません: {value!r}")
    base = 0.0
    word = m.group(1) or "start"
    if word == "end":
        base = cut["frames"] - 1
    elif word.startswith("sub"):
        subs = cut["subtitles"]
        i, j = int(m.group(2)), m.group(3)
        if i >= len(subs) or (j and int(j) >= len(subs[i]["chunks"])):
            raise PlanError(f"カット{cut['cut_id']}: {word} に当たる字幕がありません。")
        src = subs[i]["chunks"][int(j)] if j else subs[i]
        base = src["start_frame"] - cut["start_frame"]
    offset = float((m.group(4) or "0").replace(" ", "")) * fps
    return min(max(0.0, base + offset), cut["frames"] - 1)


def _track(points: list[Any], cut: dict[str, Any], fps: float) -> list[list[Any]]:
    out = [[resolve_time(t, cut, fps), v] for t, v in points]
    if any(a[0] > b[0] for a, b in zip(out, out[1:])):
        raise PlanError(f"カット{cut['cut_id']}: 時刻の順番が前後しています: {points}")
    return out


def resolve_cut(raw: dict[str, Any], cut: dict[str, Any], fps: float, assets: AssetsConfig) -> dict[str, Any]:
    """1カット分のプランを検査し、時刻をコマに直して返す。"""
    cid = cut["cut_id"]
    try:
        d = expand_cut(raw, cut["frames"] / fps)
    except ValueError as exc:
        raise PlanError(f"カット{cid}: {exc}") from exc
    d.setdefault("set", DEFAULT_SET.get(cut["location"]))
    if d["set"] not in SETS and d["set"] not in custom_stages():
        raise PlanError(f"カット{cid}: 舞台が不明です: {d['set']}")
    if d.get("time", "day") not in TIMES:
        raise PlanError(f"カット{cid}: time は day / evening / night です: {d['time']}")
    ids: set[str] = set(d.get("marks") or {})
    for a in d.get("actors") or []:
        if a["id"] in ids:
            raise PlanError(f"カット{cid}: id「{a['id']}」が重複しています。")
        ids.add(a["id"])
        if "robot" in a:
            if a["robot"] not in (*RANKS, "analyzer"):
                raise PlanError(f"カット{cid}: ロボットの種類が不明です: {a['robot']}")
        elif a.get("who") != MOB and a.get("who") not in assets.characters:
            raise PlanError(f"カット{cid}: assets.yaml に無い人物です: {a.get('who')}")
        unknown = set(a.get("keys") or {}) - TRACKS
        if unknown:
            raise PlanError(f"カット{cid}: 使えない動きです: {', '.join(sorted(unknown))}")
        a["keys"] = {k: _track(v, cut, fps) for k, v in (a.get("keys") or {}).items()}
        for k in ("badge", "screen", "mouth"):
            if k in a:
                a[k] = _track(a[k], cut, fps)
        for k in ("strikes", "struck", "breaks"):
            for s in a.get(k) or []:
                if s.get("limb", "head") not in LIMBS:
                    raise PlanError(f"カット{cid}: 部位が不明です: {s['limb']}")
                # done: 前のカットで、もう外れている
                s["at"] = -300 if s.get("done") else resolve_time(s["at"], cut, fps)
        a["hops"] = [resolve_time(t, cut, fps) for t in a.get("hops") or []]
    cams = d.get("camera") or []
    if not cams:
        raise PlanError(f"カット{cid}: camera がありません。")
    for k in cams:
        k["at"] = resolve_time(k["at"], cut, fps)
        if "lock" in k:
            k["lock"] = resolve_time(k["lock"], cut, fps)
        missing = {i.split(":")[0] for i in (k["subject"], *(k.get("also") or []))} - ids
        if missing:
            raise PlanError(f"カット{cid}: カメラの対象が出演者にいません: {', '.join(sorted(missing))}")
        if k.get("part", "body") not in SHOTS:
            raise PlanError(f"カット{cid}: part は head / body / top です。")
    if any(a["at"] >= b["at"] for a, b in zip(cams, cams[1:])):
        raise PlanError(f"カット{cid}: camera の時刻が前後しています。")
    for e in d.get("effects") or []:
        if e.get("type") not in EFFECTS:
            raise PlanError(f"カット{cid}: 使えない効果です: {e.get('type')}")
        missing = {e[k] for k in ("source", "target") if k in e} - ids
        if missing:
            raise PlanError(f"カット{cid}: 効果の対象が出演者にいません: {', '.join(sorted(missing))}")
        for k in ("at", "until"):
            if k in e:
                e[k] = resolve_time(e[k], cut, fps)
    for s in [*(d.get("sfx") or []), *(d.get("shakes") or [])]:
        s["at"] = resolve_time(s["at"], cut, fps)
    if "fade" in d:
        d["fade"] = _track(d["fade"], cut, fps)
    for k, v in (d.get("panels") or {}).items():
        if isinstance(v, list):
            d["panels"][k] = _track(v, cut, fps)
    d.update(cut_id=cid, frames=cut["frames"], location=cut["location"])
    return d


def load_plan(path: str | Path) -> dict[str, dict[str, Any]]:
    data = load_yaml(Path(path)) or {}
    return {str(k): v for k, v in (data.get("cuts") or {}).items()}


def resolve_plan(plan: dict[str, Any], spec: dict[str, Any], assets: AssetsConfig) -> dict[str, dict[str, Any]]:
    fps = spec["project"]["fps"]
    return {
        str(c["cut_id"]): resolve_cut(plan[str(c["cut_id"])], c, fps, assets)
        for c in spec["cuts"] if str(c["cut_id"]) in plan
    }


def attach_sfx(
    spec: dict[str, Any], resolved: dict[str, dict[str, Any]], sounds_cfg: dict[str, Any], root: Path
) -> None:
    """プランの効果音を、絵と同じコマで鳴るように spec へ入れる。"""
    table = sounds_cfg.get("sfx") or {}
    for cut in spec["cuts"]:
        for s in (resolved.get(str(cut["cut_id"])) or {}).get("sfx") or []:
            entry = table.get(s["name"])
            if not entry:
                raise PlanError(f"カット{cut['cut_id']}: sounds.yaml に無い効果音です: {s['name']}")
            file = root / entry["file"]
            if not file.exists():
                cut["warnings"].append(f"効果音のファイルがありません: {entry['file']}")
                continue
            cut["sfx"].append({
                "name": s["name"], "file": str(file), "exists": True,
                "start_frame": cut["start_frame"] + round(s["at"]),
                "volume_db": float(entry.get("volume_db", 0)) + float(s.get("volume_db", 0)),
            })
