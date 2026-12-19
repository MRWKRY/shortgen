"""大勢の出演者や殴り合いを、短い書き方から1人ずつ・1発ずつの指示へ展開する。

groups（まとめて並べる）。common の中身は全員にそのまま付く:
  {kind: rows, x: [-8, 8], y: 25.3, z: 5, pitch: 1.1, skip: 0.1, common: {sit: true, face: 0}}
  {kind: ring, center: [0, 14], radius: 4.3, count: 22, gaps: [[70, 110]], common: {...}}   中央を向く
  {kind: list, at: [[x, y, 向き], ...], common: {...}}
duels（ロボット同士の殴り合い）:
  {id: d1, ranks: [D, E], at: [0, 6], z: 0.8, face: 90, gap: 1.5, first: 0.5, every: 0.7, sfx: ゴッ}
hits（1発の命中。火花・揺れ・効果音が同じコマで起きる）:
  {at: 2.0, by: robo_a, limb: arm_r, target: hero, height: 0.68, power: 1, sfx: ゴンッ}
"""

from __future__ import annotations

import copy
import math
import random
from typing import Any

MOB = "モブ"


def _member(g: dict[str, Any], gi: int, n: int, r: random.Random, at: list[float], face: float) -> dict[str, Any]:
    a = {"id": f"{g.get('id', f'g{gi}')}_{n}", "who": MOB, "mob": r.randrange(2), "face": face}
    a.update(copy.deepcopy(g.get("common") or {}))
    a["at"] = [round(v, 3) for v in at]
    if "cheer" in a:
        a["cheer"] = {"arms": a["cheer"], "phase": round(r.random(), 2)}
    return a


def expand_groups(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for gi, g in enumerate(groups):
        r = random.Random(g.get("seed", gi + 1))
        kind, n = g["kind"], 0
        if kind == "rows":
            x = g["x"][0]
            while x <= g["x"][1] + 1e-6:
                free = any(a <= x <= b for a, b in g.get("gaps") or [])
                if not free and r.random() >= g.get("skip", 0):
                    jitter = r.uniform(-1, 1) * g.get("jitter", 0.08)
                    out.append(_member(g, gi, n, r, [x + jitter, g["y"], g.get("z", 0)], g.get("face", 0)))
                    n += 1
                x += g.get("pitch", 1.1)
        elif kind == "ring":
            cx, cy = g["center"]
            for i in range(g["count"]):
                ang = 360 * i / g["count"]
                if any(a <= ang <= b for a, b in g.get("gaps") or []):
                    continue
                rad = g["radius"] + r.uniform(-1, 1) * g.get("jitter", 0.2)
                t = math.radians(ang)
                # 角度 0 は手前(-y)、正で +x 側へ。向きは中央
                at = [cx + math.sin(t) * rad, cy - math.cos(t) * rad, g.get("z", 0)]
                out.append(_member(g, gi, n, r, at, (ang + 180) % 360))
                n += 1
        elif kind == "list":
            for x, y, face in g["at"]:
                out.append(_member(g, gi, n, r, [x, y, g.get("z", 0)], face))
                n += 1
        else:
            raise ValueError(f"groups の kind が不明です: {kind}")
    return out


def expand_duels(duels: list[dict[str, Any]], sec: float) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(出演者, 命中) を返す。2体が交互に殴る。"""
    actors, hits = [], []
    for i, d in enumerate(duels):
        name = d.get("id", f"duel{i}")
        f = math.radians(d.get("face", 90))
        dx, dy = math.sin(f) * d.get("gap", 1.6) / 2, -math.cos(f) * d.get("gap", 1.6) / 2
        x, y = d["at"]
        for k, (rank, s) in enumerate(zip(d["ranks"], (-1, 1))):
            actors.append({
                "id": f"{name}_{'ab'[k]}", "robot": rank, "at": [x + dx * s, y + dy * s, d.get("z", 0)],
                "face": d.get("face", 90) + (0 if s < 0 else 180),
            })
        t, n = d.get("first", 0.5), 0
        while t < sec - 0.1:
            by, to = ("a", "b") if n % 2 == 0 else ("b", "a")
            hits.append({
                "at": round(t, 3), "by": f"{name}_{by}", "target": f"{name}_{to}",
                "limb": ("arm_r", "arm_r", "arm_l", "arm_l")[n % 4], "height": d.get("height", 0.62),
                "power": d.get("power", 0), "sfx": d.get("sfx"), "volume_db": d.get("volume_db", 0),
            })
            t += d.get("every", 0.7)
            n += 1
    return actors, hits


def expand_cut(raw: dict[str, Any], sec: float) -> dict[str, Any]:
    """groups / duels / hits を、actors / effects / shakes / sfx に直す。"""
    d = copy.deepcopy(raw)
    actors = d.setdefault("actors", [])
    actors += expand_groups(d.pop("groups", None) or [])
    more, hits = expand_duels(d.pop("duels", None) or [], sec)
    actors += more
    hits = [*(d.pop("hits", None) or []), *hits]
    by_id = {a["id"]: a for a in actors}
    for h in hits:
        if h["by"] not in by_id or h["target"] not in by_id:
            raise ValueError(f"hits の相手が出演者にいません: {h['by']} → {h['target']}")
        limb, height = h.get("limb", "arm_r"), h.get("height", 0.66)
        by_id[h["by"]].setdefault("strikes", []).append(
            {"at": h["at"], "limb": limb, "target": h["target"], "height": height}
        )
        by_id[h["target"]].setdefault("struck", []).append({"at": h["at"], "by": h["by"], "firm": h.get("firm", False)})
        d.setdefault("effects", []).append({
            "type": "sparks", "at": h["at"], "target": h["target"], "source": h["by"], "height": height,
            "scale": h.get("scale", 1.0),
        })
        if h.get("power"):
            d.setdefault("shakes", []).append({"at": h["at"], "power": h["power"]})
        if h.get("sfx"):
            d.setdefault("sfx", []).append({"at": h["at"], "name": h["sfx"], "volume_db": h.get("volume_db", 0)})
    return d
