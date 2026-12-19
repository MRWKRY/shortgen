"""演出メモ（AI が書く短い指示）を、演出プラン（座標とカメラの数値）へ組み立てる。

AI には「誰が・どこで・何をして・どう撮るか」だけを言葉で選ばせ、位置・間隔・構図・効果の数値はここで決める。
メモの書き方は prompts/cuttable_to_memo.md と同じ。check_memo が間違いを日本語で返す。
"""

from __future__ import annotations

import math
import random
from typing import Any

from shortgen.assets import MOB, AssetsConfig
from shortgen.direction.places import Place
from shortgen.direction.plan import EFFECTS, LIMBS, RANKS, TIMES, PlanError, resolve_time

SPOTS: dict[str, tuple[float, float]] = {  # 名前 -> (画面の右へ, 奥へ)
    "center": (0, 0), "left": (-0.65, 0.1), "right": (0.65, 0.1), "far_left": (-1.7, 0.5), "far_right": (1.7, 0.5),
    "back": (0, 2.2), "back_left": (-1.5, 2.2), "back_right": (1.5, 2.2),
    "front": (0, -1.8), "front_left": (-1.3, -1.6), "front_right": (1.3, -1.6),
}
DIRECTIONS = {
    "front": 0, "away": 180, "right": 90, "left": -90, "front_right": 45, "front_left": -45, "back_right": 135, "back_left": -135,
    "back": 180,
}
# 横に並べるときの、体の半径（m）
RADIUS = {"F": 0.5, "E": 0.6, "D": 0.65, "C": 0.75, "B": 0.95, "A": 1.15, "analyzer": 1.0}
SIZES = {  # 名前 -> (測る部位, 画面の高さに占める割合, 画面の中での高さ)
    "extreme": ("head", 0.44, 0.12), "closeup": ("head", 0.28, 0.36), "bust": ("head", 0.18, 0.34),
    "full": ("body", 0.44, 0.10), "wide": ("body", 0.25, 0.10),
}
SIDES = {
    "front": 6, "front_right": 32, "front_left": -32, "right": 76, "left": -76,
    "back_right": 145, "back_left": -145, "back": 174, "over_shoulder": 21,
}
HEIGHTS = {"low": -6, "eye": 3, "high": 18, "top": 55}
MOVES = ("static", "push_in", "pull_out", "orbit", "rise")
CROWDS = ("none", "passersby", "onlookers", "audience", "far_duel")
ACTS = (
    "walk", "run", "walk_in", "walk_out", "turn", "point", "raise_arms", "raise_hand", "wave", "look_down", "look_up",
    "look_left", "look_right", "look_front", "look_at_hands", "nod", "shake_head", "jump", "hop_back", "step_back", "surprise", "bow",
    "kneel", "fall_down", "float", "tremble", "cheer", "freeze", "punch", "kick", "combo", "break", "scan",
)
FLOAT_HEIGHT = 2.0
NEEDS_TARGET = {"punch", "kick", "combo", "scan"}
MOVING = {"walk", "run", "walk_in", "walk_out"}
BADGES = {*RANKS, "S", "?"}


# ---- 時刻 ----

def _clean_time(value: Any, cut: dict[str, Any], fps: float) -> str | float:
    """読めない時刻や、無い字幕を指す時刻を、いちばん近い正しい時刻へ直す。"""
    try:
        resolve_time(value, cut, fps)
        return value if not isinstance(value, str) else value.strip()
    except PlanError:
        pass
    text = str(value).strip()
    if text.startswith("sub") and cut["subtitles"]:
        head = text[3:].split("+")[0].split("-")[0]
        i, _, j = head.partition(".")
        n = min(int(i) if i.strip().isdigit() else 0, len(cut["subtitles"]) - 1)
        if j.strip().isdigit():
            return f"sub{n}.{min(int(j), len(cut['subtitles'][n]['chunks']) - 1)}"
        return f"sub{n}"
    return 0


def _shift(t: str | float, sec: float) -> str | float:
    """時刻に秒を足す。"""
    if not isinstance(t, str):
        return round(t + sec, 3)
    base, off = t, 0.0
    for i, ch in enumerate(t):
        if ch in "+-" and i:
            base, off = t[:i].strip(), float(t[i:].replace(" ", ""))
            break
    else:
        try:
            return round(float(t) + sec, 3)
        except ValueError:
            pass
    off = round(off + sec, 3)
    return base if not off else f"{base}{off:+g}"


class _Tracks:
    """1人分の動きを、時刻順のつながった値の列にする。"""

    def __init__(self, cut: dict[str, Any], fps: float) -> None:
        self.cut, self.fps = cut, fps
        self.moves: dict[str, list[tuple[float, Any, float, float]]] = {}  # (コマ, 時刻, かける秒, 値)

    def to(self, track: str, at: Any, sec: float, value: float) -> None:
        self.moves.setdefault(track, []).append((resolve_time(at, self.cut, self.fps), at, sec, value))

    def keys(self, start: dict[str, float] | None = None) -> dict[str, list[list[Any]]]:
        out = {}
        for track, moves in self.moves.items():
            now, last, points = (start or {}).get(track, 0.0), -1.0, []
            for frame, at, sec, value in sorted(moves, key=lambda m: m[0]):
                end = _shift(at, sec)
                end_frame = resolve_time(end, self.cut, self.fps)
                if frame >= last:
                    points.append([at, round(now, 3)])
                if end_frame >= last:
                    points.append([end, round(value, 3)])
                    last = end_frame
                now = value
            out[track] = points
        return out


# ---- 検査 ----

def check_memo(
    memo: dict[str, Any], cut: dict[str, Any], places: dict[str, Place], assets: AssetsConfig, sounds: dict[str, Any]
) -> list[str]:
    """メモの間違いを、直し方が分かる文で返す。空なら問題なし。"""
    if not isinstance(memo, dict):
        return ["1カット分のメモは { } で書いてください。"]
    place = places.get(memo.get("place"))
    if place is None:
        return [f"place「{memo.get('place')}」はありません。使えるのは: {'、'.join(places)}"]
    bad: list[str] = []
    if memo.get("time", "day") not in TIMES:
        bad.append(f"time「{memo.get('time')}」は day / evening / night のどれかです。")
    ids: set[str] = set()
    people = memo.get("people") or []
    for p in people:
        pid = p.get("id")
        if not pid or pid in ids:
            bad.append(f"people の id「{pid}」が無いか、重複しています。")
        ids.add(pid)
        if "robot" in p:
            if p["robot"] not in (*RANKS, "analyzer"):
                bad.append(f"{pid}: robot は {'・'.join(RANKS)}・analyzer のどれかです。")
        elif p.get("who") != MOB and p.get("who") not in assets.characters:
            bad.append(f"{pid}: 人物「{p.get('who')}」はいません。使えるのは: {'、'.join(assets.characters)}、{MOB}")
        if p.get("spot", "center") not in SPOTS:
            bad.append(f"{pid}: spot「{p.get('spot')}」はありません。使えるのは: {'、'.join(SPOTS)}")
    known = {*ids, *place.marks}
    for p in people:
        pid = p.get("id")
        if p.get("face", "front") not in (*DIRECTIONS, *ids):
            bad.append(f"{pid}: face「{p.get('face')}」は {'、'.join(DIRECTIONS)} か、people の id です。")
        for d in p.get("do") or []:
            act, to = d.get("act"), d.get("to")
            if act not in ACTS:
                bad.append(f"{pid}: 動き「{act}」はありません。使えるのは: {'、'.join(ACTS)}")
            elif act in NEEDS_TARGET and (to not in ids or to == pid):
                bad.append(f"{pid}: {act} には、相手の id を to に書いてください。")
            elif act == "turn" and to not in (*DIRECTIONS, *ids):
                bad.append(f"{pid}: turn の to「{to}」は {'、'.join(DIRECTIONS)} か、people の id です。")
            elif act == "break" and (p.get("robot") in (None, "F", "analyzer") or d.get("limb") not in LIMBS - {"head"}):
                bad.append(f"{pid}: break は E〜A のロボットだけで、limb は arm_r・arm_l・leg_r・leg_l です。")
            elif act == "scan" and p.get("robot") != "analyzer":
                bad.append(f"{pid}: scan ができるのは analyzer だけです。")
            elif act == "kick" and p.get("robot") in ("F", "analyzer"):
                bad.append(f"{pid}: このロボットには脚が無いので kick はできません。")
    shots = memo.get("shots") or []
    if not shots:
        bad.append("shots（カメラ）が1つもありません。")
    for s in shots:
        if s.get("subject") not in known:
            bad.append(f"shots の subject「{s.get('subject')}」は、people の id か、写せる物（{'、'.join(place.marks) or 'この場所には無し'}）です。")
        for key, table in (("size", SIZES), ("side", SIDES), ("height", HEIGHTS)):
            if s.get(key) is not None and s[key] not in table:
                bad.append(f"shots の {key}「{s[key]}」はありません。使えるのは: {'、'.join(table)}")
        if s.get("move", "static") not in MOVES:
            bad.append(f"shots の move「{s.get('move')}」はありません。使えるのは: {'、'.join(MOVES)}")
        missing = [i for i in s.get("also") or [] if i not in known]
        if missing:
            bad.append(f"shots の also「{'、'.join(map(str, missing))}」が people にいません。")
    for c in _crowds(memo):
        if c not in CROWDS:
            bad.append(f"crowd「{c}」はありません。使えるのは: {'、'.join(CROWDS)}")
    for e in memo.get("effects") or []:
        if e.get("type") not in (EFFECTS - {"scan"}) | {"shake", "fade_out"}:
            bad.append(f"effects の type「{e.get('type')}」はありません。")
        elif e["type"] not in ("flash", "shake", "fade_out") and e.get("on") not in ids:
            bad.append(f"effects の {e['type']} には、people の id を on に書いてください。")
    for s in memo.get("sfx") or []:
        if s.get("name") not in (sounds.get("sfx") or {}):
            bad.append(f"効果音「{s.get('name')}」はありません。使えるのは: {'、'.join(sounds.get('sfx') or {})}")
    speakers = {s["speaker_name"] for s in cut["subtitles"] if s["is_dialogue"] and s["speaker_name"]}
    shown = {p.get("who") for p in people} | ({"分析ロボ", "分析用ロボット"} if any(p.get("robot") == "analyzer" for p in people) else set())
    for name in speakers:
        if name in assets.characters and name not in shown:
            bad.append(f"セリフを話す「{name}」が people にいません。")
    return bad


def _crowds(memo: dict[str, Any]) -> list[str]:
    c = memo.get("crowd") or []
    return [c] if isinstance(c, str) else list(c)


# ---- 組み立て ----

def _radius(p: dict[str, Any]) -> float:
    return RADIUS.get(p.get("robot", ""), 0.45)


def _spread(people: list[dict[str, Any]], place: Place) -> dict[str, list[float]]:
    """立ち位置の名前から座標を決め、体が重ならないように左右へ広げる。"""
    pos = {p["id"]: list(SPOTS[p.get("spot", "center")]) for p in people}
    if place.seat:  # 席は1人1つ。前後には並べない
        step = 1.0
        for n, pid in enumerate(sorted(pos, key=lambda i: pos[i][0])):
            pos[pid] = [(n - len(pos) // 2) * step, 0.0]
        return pos
    items = [(p["id"], _radius(p)) for p in people]
    looks = {p["id"]: p.get("face") for p in people}
    for _ in range(60):
        moved = False
        for i, (a, ra) in enumerate(items):
            for b, rb in items[i + 1:]:
                (ax, ay), (bx, by) = pos[a], pos[b]
                need = ra + rb + (0.6 if looks[a] == b or looks[b] == a else 0.1)  # 向かい合う2人は間を空ける
                gap = math.hypot(bx - ax, by - ay)
                if gap >= need - 1e-3:
                    continue
                push = (math.sqrt(max(0.0, need**2 - (by - ay) ** 2)) - abs(bx - ax)) / 2 + 0.01
                side = 1 if bx >= ax else -1
                pos[a][0] -= push * side
                pos[b][0] += push * side
                moved = True
        if not moved:
            break
    for pid, (x, y) in pos.items():
        pos[pid] = [max(-place.width, min(place.width, x)), max(place.depth[0], min(place.depth[1], y))]
    return pos


def _norm(deg: float) -> float:
    return (deg + 180) % 360 - 180


def _room(place: Place, x: float, y: float, heading: float, want: float) -> float:
    """その向きに、立ち位置の範囲からはみ出さずに進める距離。"""
    h, d = math.radians(heading), 0.0
    while d < want:
        lx, ly = place.local(x + math.sin(h) * (d + 0.25), y - math.cos(h) * (d + 0.25))
        if abs(lx) > place.width + 0.1 or not place.depth[0] - 0.1 <= ly <= place.depth[1] + 0.1:
            break
        d += 0.25
    return min(d, want)


def _clip_text(text: Any, dots: int, rows: int) -> str:
    """画面に入りきる分だけを残す（英数字は5ドット、漢字・かなは16ドット）。"""
    lines, used = [], 0
    for line in str(text).upper().split("|"):
        wide = any(ord(c) > 0xFF for c in line)
        line = "".join(c for c in line if ord(c) > 0xFF or c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789?!-.,:+¥ ")
        while line and sum((16 if ord(c) > 0xFF else 10 if wide else 5) + 1 for c in line) + 4 > dots:
            line = line[:-1]
        used += (16 if wide else 7) + 3
        if used > rows:
            break
        lines.append(line or " ")
    return "|".join(lines)


def _clean_people(memo: dict[str, Any], cut: dict[str, Any], fps: float) -> list[dict[str, Any]]:
    out = []
    for p in memo.get("people") or []:
        q = dict(p)
        q["do"] = [{**d, "at": _clean_time(d.get("at", 0), cut, fps)} for d in p.get("do") or []]
        out.append(q)
    return out


def compile_cut(memo: dict[str, Any], cut: dict[str, Any], place: Place, fps: float = 30, *, safety: int = 0) -> dict[str, Any]:
    """メモを演出プラン1カット分にする。safety を上げるほど、確実に写る単純な構図にする。"""
    sec = cut["frames"] / fps
    rnd = random.Random(int(cut["cut_id"]))
    people = _clean_people(memo, cut, fps)
    spots = _spread(people, place)
    world = {i: place.world(*v) for i, v in spots.items()}

    def heading(name: str, me: str) -> float:
        if name in DIRECTIONS:
            return place.front + DIRECTIONS[name]
        (x, y), (tx, ty) = world[me], world[name]
        return math.degrees(math.atan2(tx - x, -(ty - y)))

    actors, hits, effects, shakes, sfx, faces = [], [], [], [], [], {}
    for p in people:
        pid, robot = p["id"], p.get("robot")
        x, y = world[pid]
        face = heading("front" if place.seat else p.get("face", "front"), pid)
        faces[pid] = [(0.0, face)]
        a: dict[str, Any] = {"id": pid, **({"robot": robot} if robot else {"who": p["who"]}), "at": [x, y, place.at[2]], "face": round(_norm(face), 1)}
        if p.get("who") == MOB:
            a["mob"] = int(p.get("mob", len(actors))) % 2
        if place.seat and not robot:
            a["sit"] = True
        tracks, hops = _Tracks(cut, fps), []
        start = {"z": 0.95} if robot == "F" else {}
        high = max(0.0, min(5.0, float(p.get("height") or 0)))
        if high:  # 始めから浮いている人
            start["z"] = start.get("z", 0.0) + high
        if high or any(d["act"] == "float" for d in p["do"]):
            begin = 0 if high else next(d["at"] for d in p["do"] if d["act"] == "float")
            for i in range(int(sec / 0.9) + 1):  # 宙で足をゆっくり揺らす
                for leg, sign in (("leg_r", 1), ("leg_l", -1)):
                    if robot not in ("F", "analyzer"):
                        tracks.to(leg, _shift(begin, 0.3 + i * 0.9), 0.85, 9 * sign * (1 if i % 2 else -1))
        lost = [limb for limb in p.get("lost") or [] if limb in LIMBS - {"head"}] if robot not in (None, "F", "analyzer") else []
        breaks = [{"limb": limb, "done": True} for limb in lost]
        if any(limb.startswith("leg") for limb in lost):
            _kneel(tracks, 0, 0, "leg_r" if "leg_r" not in lost else "leg_l")
        for limb in lost[:1]:
            effects.append({"type": "smoke", "at": 0, "target": pid, "limb": limb})
        for d in p["do"]:
            act, t = d["act"], d["at"]
            if place.seat and act in (MOVING | {"hop_back", "step_back", "kneel", "fall_down", "turn", "float"}):
                continue
            legs = robot not in ("F", "analyzer")
            if act in ("walk", "run"):
                speed = 1.2 if act == "walk" else 2.8
                ahead = _room(place, x, y, face, speed * sec)
                back = _room(place, x, y, face + 180, speed * sec - ahead)
                h = math.radians(face)
                a["at"] = [round(x - math.sin(h) * back, 3), round(y + math.cos(h) * back, 3), place.at[2]]
                if ahead + back > 0.5:
                    a["walk"] = round((ahead + back) / sec, 3)
            elif act == "walk_in":
                dist = _room(place, x, y, face + 180, 5.0)
                if dist > 0.5:
                    tracks.to("move", t, 0.0, -dist)
                    start["move"] = -dist
                    tracks.to("move", _shift(t, 0.01), min(sec * 0.8, dist / 1.5), 0.0)
            elif act == "walk_out":
                dist = _room(place, x, y, face, 5.0)
                if dist > 0.5:
                    tracks.to("move", t, dist / 1.5, dist)
            elif act == "turn":
                now = faces[pid][-1][1]
                new = now + _norm(heading(d["to"], pid) - now)
                tracks.to("turn", t, 0.45, new - face)
                faces[pid].append((resolve_time(t, cut, fps), new))
            elif act == "point":
                tracks.to("arm_r", t, 0.28, -84)
            elif act == "raise_hand":
                tracks.to("arm_r", t, 0.28, -165)
            elif act == "raise_arms":
                tracks.to("arm_r", t, 0.28, -160)
                tracks.to("arm_l", t, 0.28, -160)
            elif act == "wave":
                for i in range(7):
                    tracks.to("arm_r", _shift(t, i * 0.24), 0.24, (-168, -138)[i % 2] if i < 6 else 0)
            elif act in ("look_down", "look_up", "look_left", "look_right", "look_front"):
                yaw, pitch = {"look_down": (0, 26), "look_up": (0, -28), "look_left": (-36, 0), "look_right": (36, 0)}.get(act, (0, 0))
                # 左右は画面で見た向き。奥を向いている人は首を回す向きが逆になる
                sign = 1 if math.cos(math.radians(faces[pid][-1][1] - place.front)) >= 0 else -1
                tracks.to("head_yaw", t, 0.35, yaw * sign)
                tracks.to("head_pitch", t, 0.35, pitch)
            elif act == "look_at_hands":
                tracks.to("arm_r", t, 0.6, -62)
                tracks.to("head_yaw", t, 0.6, -14)
                tracks.to("head_pitch", t, 0.6, 26)
            elif act == "nod":
                for i, v in enumerate((16, 0, 16, 0)):
                    tracks.to("head_pitch", _shift(t, i * 0.22), 0.22, v)
            elif act == "shake_head":
                for i, v in enumerate((22, -22, 22, 0)):
                    tracks.to("head_yaw", _shift(t, i * 0.2), 0.2, v)
            elif act == "jump":
                hops.append(t)
            elif act in ("hop_back", "step_back"):
                if act == "hop_back":
                    hops.append(t)
                tracks.to("move", t, 0.36 if act == "hop_back" else 0.6, -_room(place, x, y, face + 180, 0.9))
            elif act == "surprise":
                hops.append(t)
                tracks.to("lean", t, 0.2, -5)
                tracks.to("arm_r", t, 0.2, -38)
                tracks.to("arm_l", t, 0.2, -38)
            elif act == "bow":
                for track, v in (("lean", 24), ("head_pitch", 18)):
                    tracks.to(track, t, 0.45, v)
                    tracks.to(track, _shift(t, 1.1), 0.45, 0)
            elif act == "kneel" and legs:
                _kneel(tracks, t, 0.45, "leg_r")
            elif act == "fall_down" and legs:
                tracks.to("lean", t, 0.5, -84)
                tracks.to("z", t, 0.5, 0.16)
            elif act == "float":
                tracks.to("z", t, 1.6, start.get("z", 0.0) + max(0.5, min(5.0, float(d.get("height") or FLOAT_HEIGHT))))
            elif act == "tremble":
                for i in range(12):
                    tracks.to("roll", _shift(t, i * 0.08), 0.08, (1.6, -1.6)[i % 2] if i < 11 else 0)
            elif act == "cheer":
                a["cheer"] = {"arms": "both", "phase": round(rnd.random(), 2)}
            elif act == "freeze":
                a["stare"] = True
            elif act in ("punch", "kick"):
                hits.append(_hit(pid, d["to"], "leg_r" if act == "kick" else "arm_r", t, d.get("firm", False)))
            elif act == "combo":
                frame, i = resolve_time(t, cut, fps), 0
                limbs = ("arm_r", "leg_r", "arm_l", "arm_r", "leg_l") if legs else ("arm_r", "arm_l")
                while frame + i * 0.6 * fps < cut["frames"] - 0.25 * fps:
                    hits.append(_hit(pid, d["to"], limbs[i % len(limbs)], _shift(t, i * 0.6), d.get("firm", False)))
                    i += 1
            elif act == "break":
                limb = d["limb"]
                breaks.append({"at": t, "limb": limb})
                effects += [
                    {"type": "sparks", "at": t, "target": pid, "limb": limb, "every": 0.6, "scale": 1.4},
                    {"type": "smoke", "at": t, "target": pid, "limb": limb},
                ]
                shakes.append({"at": t, "power": 0.8})
                sfx.append({"at": t, "name": "破損"})
                if limb.startswith("leg"):
                    _kneel(tracks, _shift(t, 0.1), 0.4, "leg_l" if limb == "leg_r" else "leg_r")
            elif act == "scan":
                until = _shift(t, float(d.get("sec") or 1.6))
                tracks.to("arm_r", t, 0.3, -70)
                effects.append({"type": "scan", "at": t, "until": until, "source": pid, "target": d["to"]})
                sfx.append({"at": t, "name": "スキャン音"})
        if high and "z" not in tracks.moves:
            tracks.to("z", 0, 0.0, start["z"])
        a["keys"] = tracks.keys(start)
        if "move" in a["keys"] and "move" in start:  # 歩き出すまでは、離れた所で待つ
            a["keys"]["move"] = [[0, start["move"]], *(k for k in a["keys"]["move"] if resolve_time(k[0], cut, fps) > 0)]
        if hops:
            a["hops"] = sorted(hops, key=lambda t: resolve_time(t, cut, fps))
        if breaks:
            a["breaks"] = breaks
        if p.get("badge"):
            marks = [[_clean_time(t, cut, fps), v if v in BADGES else ""] for t, v in _steps(p["badge"])]
            a["badge"] = sorted([[0, ""], *marks] if resolve_time(marks[0][0], cut, fps) > 0 else marks, key=lambda k: resolve_time(k[0], cut, fps))
            if p.get("badge_big"):
                a["keys"]["emphasis"] = [[0, 1]]
        if robot == "analyzer":
            shown = [[_clean_time(t, cut, fps), _clip_text(v, 76, 48) or " "] for t, v in _steps(p.get("screen") or "READY")]
            shown.sort(key=lambda k: resolve_time(k[0], cut, fps))
            a["screen"] = shown if resolve_time(shown[0][0], cut, fps) == 0 else [[0, "READY"], *shown]
        if not a["keys"]:
            del a["keys"]
        actors.append(a)

    d: dict[str, Any] = {"set": place.set, "floor": place.low, "actors": actors}
    if not place.low:
        del d["floor"]
    if memo.get("time", "day") != "day":
        d["time"] = memo["time"]
    if place.sun:
        d["sun"] = {"azimuth": place.sun[0], "elevation": place.sun[1]}
    used = {s["subject"] for s in memo["shots"]} | {i for s in memo["shots"] for i in s.get("also") or []}
    marks = {k: {n: v for n, v in m.items() if n != "about"} for k, m in place.marks.items() if k in used}
    if marks:
        d["marks"] = marks
    camera = _camera(memo["shots"], cut, place, faces, marks, {p["id"]: p for p in people}, world, hits, fps, safety)
    d["camera"] = camera
    _crowd(d, memo, place, camera, faces, marks, rnd, safety)
    _effects(d, memo, cut, fps, {p["id"]: p for p in people}, effects, shakes)
    for s in memo.get("sfx") or []:
        sfx.append({"at": _clean_time(s.get("at", 0), cut, fps), "name": s["name"]})
    quiet = []
    for s in sfx:  # 同じ音が、ほぼ同時に2つ鳴らないようにする
        f = resolve_time(s["at"], cut, fps)
        near = [h for h in hits if abs(resolve_time(h["at"], cut, fps) - f) < 0.25 * fps and s["name"] in ("ゴンッ", "ガンッ", "ゴッ")]
        if not near and not any(q["name"] == s["name"] and abs(resolve_time(q["at"], cut, fps) - f) < 0.2 * fps for q in quiet):
            quiet.append(s)
    for key, value in (("hits", hits), ("effects", effects), ("shakes", shakes), ("sfx", quiet)):
        if value:
            d[key] = value
    panels = {
        k: [[_clean_time(t, cut, fps), _clip_text(v, *place.panels[k][:2]) or " "] for t, v in _steps(text)]
        for k, text in (memo.get("panels") or {}).items() if k in place.panels
    }
    if panels:
        d["panels"] = {k: sorted(v, key=lambda p: resolve_time(p[0], cut, fps)) for k, v in panels.items()}
    people_lit = [i for i in dict.fromkeys(s["subject"] for s in memo["shots"]) if i in faces]
    if people_lit:
        d["light"] = people_lit
    return d


def _steps(value: Any) -> list[list[Any]]:
    """文字だけ、または [[時刻, 文字], ...]。"""
    if isinstance(value, list) and value and all(isinstance(v, list) and len(v) == 2 for v in value):
        return value
    return [[0, value if isinstance(value, str) else str(value)]]


def _kneel(tracks: _Tracks, at: Any, sec: float, leg: str) -> None:
    for track, value in ((leg, 74), ("lean", 8), ("head_pitch", 20)):
        tracks.to(track, at, sec, value)


def _hit(by: str, target: str, limb: str, at: Any, firm: bool) -> dict[str, Any]:
    leg = limb.startswith("leg")
    return {
        "at": at, "by": by, "limb": limb, "target": target, "height": 0.26 if leg else 0.68, "power": 1.0, "firm": bool(firm),
        "sfx": "ガンッ" if leg else "ゴンッ", "scale": 1.2,
    }


def _effects(d, memo, cut, fps, people, effects, shakes) -> None:
    for e in memo.get("effects") or []:
        at, kind, on = _clean_time(e.get("at", 0), cut, fps), e["type"], e.get("on")
        if kind == "shake":
            shakes.append({"at": at, "power": 0.6})
        elif kind == "fade_out":
            d["fade"] = [["end-0.5", 0], ["end", 1]]
        elif kind == "flash":
            effects.append({"type": "flash", "at": at, "sec": 0.3})
        elif kind == "eyes":
            effects.append({"type": "eyes", "at": at, "sec": float(e.get("sec") or 0.2), "target": on, "z": 0.25})
        elif kind in ("sparks", "smoke"):  # 出どころは、ロボットなら右肩
            limb = next(iter(people[on].get("lost") or []), "arm_r")
            extra = {"every": 0.6, "scale": 1.2} if kind == "sparks" else {}
            if not any(x["type"] == kind and x.get("target") == on for x in effects):
                effects.append({"type": kind, "at": at, "target": on, "limb": limb, **extra})
        else:
            effects.append({"type": kind, "at": at, "target": on, **({"color": "#9ff3ff"} if kind == "sparkle" else {})})


def _facing(faces: dict[str, list[tuple[float, float]]], name: str, frame: float, marks: dict[str, Any]) -> float:
    if name not in faces:
        return marks.get(name, {}).get("face", 0.0)
    return [f for t, f in faces[name] if t <= frame + 1][-1]


_ANGLES = (("full", "eye", 72), ("bust", "low", 98), ("full", "high", 60), ("bust", "eye", 84))  # 連打を撮る順番


def _camera(shots, cut, place, faces, marks, people, world, hits, fps, safety) -> list[dict[str, Any]]:
    """撮り方の言葉を、構図ソルバーに渡す数値にする。"""
    rivals = {a: b for h in hits for a, b in ((h["by"], h["target"]), (h["target"], h["by"]))}
    combo = any(d["act"] == "combo" for p in people.values() for d in p.get("do") or [])
    if combo and len(shots) == 1 and shots[0]["subject"] in rivals and cut["frames"] > 2.4 * fps:
        n = int(cut["frames"] / fps / 1.2)  # 連打は、1.2 秒ごとにアングルを変える
        shots = [{**shots[0], "at": round(i * 1.2, 2), "size": _ANGLES[i % 4][0], "height": _ANGLES[i % 4][1], "swing": _ANGLES[i % 4][2], "move": "static"} for i in range(n)]
    timed = []
    for n, s in enumerate(shots):
        at = _clean_time(s.get("at", 0), cut, fps) if n else 0
        timed.append((resolve_time(at, cut, fps), at, s))
    timed.sort(key=lambda t: t[0])
    kept = [timed[0]]
    for t in timed[1:]:  # 短すぎる切り替えは、目が追いつかないので省く
        if t[0] - kept[-1][0] >= 0.5 * fps and cut["frames"] - t[0] >= 0.5 * fps:
            kept.append(t)
    out: list[dict[str, Any]] = []
    for n, (_frame, at, s) in enumerate(kept):
        subject, mark = s["subject"], s["subject"] in marks
        size, side, height = s.get("size", "full"), s.get("side", "front"), s.get("height", "eye")
        also = [i for i in s.get("also") or [] if i != subject]
        move = s.get("move", "static")
        if safety >= 1:
            move, also = "static" if safety >= 2 else move, [] if safety >= 2 else also[:1]
        if safety == 2:
            side, height = "front_right" if side.endswith("right") else "front_left", "eye"
            size = "bust" if size in ("extreme", "closeup") else size
        if safety >= 3:
            side, height, size = "front", "high", "full"
        rival = rivals.get(subject)
        if rival and size in ("extreme", "closeup") and safety < 2:
            size = "bust"
        part, ratio, up = SIZES[size]
        azimuth, elevation = SIDES[side], HEIGHTS[height]
        if place.name == "路地のリング":
            elevation = max(12, elevation)  # ロープと観客の頭越しに見下ろす
        if mark:
            part, ratio, up = "body", {"extreme": 0.5, "closeup": 0.4, "bust": 0.34, "full": 0.28, "wide": 0.2}[size], 0.22
            azimuth = max(-30, min(30, azimuth))
        robot = people.get(subject, {}).get("robot")
        if robot and part == "head" and robot not in ("F", "analyzer"):
            ratio *= 0.8  # 肩幅が広いので、少し引く
        if robot == "F" and part == "head":
            ratio, up = ratio * 1.15, 0.24  # 頭だけの体なので、全身で測る
        if place.seat and part == "body":
            up = -0.1 if side.startswith("back") else 0.12
        x = 0.0
        if rival:
            # 殴り合いは、2人を結ぶ線の真横から撮る（どちらの体にも隠れない）。舞台の手前側を優先する
            (x0, y0), (x1, y1) = world[subject], world[rival]
            axis, mine = math.degrees(math.atan2(x1 - x0, -(y1 - y0))), _facing(faces, subject, 10**9, marks)
            swing = s.get("swing", 76)
            signs = sorted((1, -1), key=lambda k: abs(_norm(axis + k * swing - place.front)))
            azimuth = round(_norm(axis + signs[safety % 2] * swing - mine), 1)
            if safety < 2:
                part, ratio, up, also = "body", 0.58 if size == "bust" else min(ratio, 0.42), 0.08, [rival if size != "bust" else f"{rival}:head"]
        elif side == "over_shoulder" and not mark:
            part, ratio, x, up = "head", 0.18, 0.30, 0.34
            near = [math.dist(world[subject], world[i]) for i in world if i != subject]
            azimuth = round(max(21.0, min(38.0, 46.0 / min(near, default=2.2))), 1)  # 近いほど横へ回り、手前の人に隠れないように
            also = []
        elif part == "head":
            also = [i if i in marks else f"{i}:head" for i in also]  # 顔の大きさで撮るときは、相手も顔が入ればよい
        others = [world[i.split(":")[0]] for i in also if i.split(":")[0] in world]
        if others and not mark:  # 相手と反対側へ主役を寄せて、2人を大きく入れる
            look = math.radians(_facing(faces, subject, 10**9, marks) + azimuth)
            sx, sy = world[subject]
            right = sum((ox - sx) * math.cos(look) + (oy - sy) * math.sin(look) for ox, oy in others) / len(others)
            x = round(-max(-0.45, min(0.45, right * 0.35)), 3)
        base = {"subject": subject, **({"part": part} if part != "body" else {}), **({"also": also} if also else {})}
        if part == "head" and people.get(subject, {}).get("badge"):  # 頭の上の文字まで入れて測る
            base["part"], ratio, up = "top", {"extreme": 0.44, "closeup": 0.38}.get(size, 0.28), 0.34
        fov = 38 if part == "head" else 44
        common = {"fov": fov}
        if part == "head" and not also and size in ("extreme", "closeup"):
            common["f_stop"] = 2.0
        end = _shift(kept[n + 1][1], -0.04) if n + 1 < len(kept) else "end"
        acts = {d["act"] for d in people.get(subject, {}).get("do") or []}
        arriving = any(d["act"] == "walk_in" for i in (subject, *(v.split(":")[0] for v in also)) for d in people.get(i, {}).get("do") or [])
        if arriving:
            base["lock"] = end  # 歩いて入ってくる人は、着いた姿に合わせて待ち構える
        elif subject in faces and len(faces[subject]) > 1 and not acts & MOVING:
            base["lock"] = end  # 振り向く人は、振り向き終えた姿に合わせてカメラを据える（一緒に回らない）
        a = {"size": ratio, "elevation": elevation, "azimuth": azimuth}
        b = dict(a)
        if move == "push_in":
            a["size"], b["size"] = ratio * 0.8, ratio * 1.08
        elif move == "pull_out":
            a["size"], b["size"] = ratio * 1.15, ratio * 0.72
        elif move == "orbit":
            a["azimuth"], b["azimuth"] = azimuth - 22, azimuth + 14
        elif move == "rise":
            a["elevation"], b["elevation"], b["size"] = elevation, max(40, elevation + 26), ratio * 0.75
        else:  # 止め絵でも、ごくゆっくり寄って生きた画にする
            b["size"] = ratio * 1.05
        for k in (a, b):
            k.update({name: round(v, 4) for name, v in k.items()})
        out.append({"at": at, **({"cut": True} if n else {}), **base, **a, "anchor": [x, up], **common})
        out.append({"at": end, **base, **b, "anchor": [x, up], **common})
    return out


def _crowd(d, memo, place, camera, faces, marks, rnd, safety) -> None:
    """背景の人々。カメラと主役の間には立たせない。"""
    crowds = _crowds(memo)
    seed = rnd.randrange(1000)
    if "passersby" in crowds and place.lanes:
        lanes, (x0, y0, _z) = [], place.at
        for sx, face in place.lanes:
            lanes.append([round(x0 + sx, 2), face, 1.3 if sx < 0 else -1.3])
        d["crowd"] = {"lanes": lanes, "y": [y0 + 5, y0 + 46 if place.set == "town" else y0 + 22], "gap": 5.2, "speed": 1.1, "seed": seed}
    groups = []
    if "onlookers" in crowds and place.ring and safety < 3:
        gaps = []
        for k in camera:
            mid = _facing(faces, k["subject"], 10**9, marks) + k["azimuth"]
            lo, hi = (mid - 42) % 360, (mid + 42) % 360
            gaps += [[lo, hi]] if lo < hi else [[lo, 360], [0, hi]]
        gaps = [list(g) for g in {tuple(round(v, 1) for v in g) for g in gaps}]
        groups.append({
            "kind": "ring", "id": "ring", "center": [place.at[0], place.at[1]], "z": 0 if place.name == "路地のリング" else place.at[2],
            "radius": place.ring, "count": 22, "jitter": 0.2, "seed": seed, "gaps": gaps,
            **({"common": {"cheer": "r"}} if memo.get("crowd_mood") == "excited" else {}),
        })
    if "audience" in crowds or (place.seat and place.audience):
        for i, (x0, x1, y, z) in enumerate(place.audience):
            groups.append({"kind": "rows", "id": f"row{i}", "x": [x0, x1], "y": y, "z": z, "pitch": 1.0, "skip": 0.25, "seed": seed + i, "common": {"sit": True}})
    if groups:
        d["groups"] = groups
    if "far_duel" in crowds and place.duel:
        x, y, z = place.duel
        d["duels"] = [{"id": "far", "ranks": ["B", "C"], "at": [x, y], "z": z, "face": 90, "gap": 2.4, "first": 0.5, "every": 0.8, "sfx": "ゴッ", "volume_db": -13}]


# ---- AI が使えない・直せないときの、無難なメモ ----

def default_memo(cut: dict[str, Any], places: dict[str, Place], assets: AssetsConfig, *, place: str | None = None) -> dict[str, Any]:
    """カット表の文章に出てくる人を並べて、ふつうに撮る。"""
    text = f"{cut['action_text']} {cut['camera_text']}"
    names = assets.people_in(text)
    speakers = [s["speaker_name"] for s in cut["subtitles"] if s["is_dialogue"] and s["speaker_name"] in assets.characters]
    names = list(dict.fromkeys([*speakers, *names]))[:3] or [next(iter(assets.characters))]
    spots = ("center", "right", "left")
    where = place if place in places else next(iter(places))
    return {
        "cut": cut["cut_id"], "place": where,
        "people": [{"id": f"p{i}", "who": n, "spot": spots[i], "face": "front"} for i, n in enumerate(names)],
        "shots": [{"subject": "p0", "size": "bust" if speakers else "full", "side": "front", "height": "eye", "move": "push_in"}],
    }
