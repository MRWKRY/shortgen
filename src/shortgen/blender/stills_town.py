"""段階2の画風確認: 大通りの静止画（引き・中・アップ・校長）と、登場人物の一覧。

blender -b --python stills_town.py -- <job.json>
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shortgen.blender import poses, studio  # noqa: E402
from shortgen.blender.boxmodel import Puppet  # noqa: E402
from shortgen.blender.robots import add_badge, build_analyzer, build_robot, set_badge  # noqa: E402
from shortgen.blender.skins import build_actor  # noqa: E402
from shortgen.blender.town import build_town  # noqa: E402


def main() -> None:
    job = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
    out = Path(job["out"])
    crowd = job["crowd"]
    t0 = time.time()

    studio.reset_scene()
    studio.setup_look(job["width"], job["height"], job["samples"])
    studio.add_sun()
    build_town().build()

    people = {
        name: build_actor(f"actor{i}", c["skin"], scale=c["scale"])
        for i, (name, c) in enumerate(job["characters"].items())
    }
    hero, mother, child, star, principal = (people[n] for n in ("主人公", "母親", "子", "人気者", "校長"))
    extras = [build_actor(f"extra{i}", crowd[i % len(crowd)]) for i in range(6)]
    a, c, f, d, e = (build_robot(f"robo_{r}", r) for r in "ACFDE")
    b = build_robot("robo_B", "B")
    analyzer = build_analyzer("analyzer", ["RANK C", "REGISTERED"])
    for robot, rank in ((a, "A"), (b, "B"), (c, "C"), (d, "D"), (e, "E"), (f, "F")):
        add_badge(robot, rank)

    def everyone_walk() -> None:
        """大通りを行き交う配置。"""
        for p in people.values():  # 使わない人は画面の外へ
            poses.stand(p.place(0, -60)).express(None)
        for robot in (a, b, c, d, e, f):
            set_badge(robot)
        poses.walk(star.place(-0.7, 1.6, 0, 4), 0.20)
        poses.walk(a.place(-2.3, 3.0, 0, 6), 0.72, 22)
        poses.walk(mother.place(1.75, 3.4, 0, -6), 0.75)
        poses.walk(child.place(0.75, 3.2, 0, -4), 0.22)
        poses.stand(f.place(0.1, 4.0, 1.25, -4))
        poses.walk(extras[0].place(-0.9, 9.0, 0, 0), 0.3)
        poses.walk(c.place(0.6, 9.6, 0, 2), 0.8, 24)
        poses.walk(extras[1].place(3.3, 13, 0, 180), 0.2)
        poses.walk(d.place(1.9, 14.0, 0, 180), 0.7, 26)
        poses.walk(extras[2].place(-3.4, 12.5, 0, 180), 0.8)
        poses.walk(b.place(-1.8, 16, 0, 0), 0.3, 22)
        poses.walk(extras[5].place(1.0, 21, 0, 0), 0.25)
        poses.walk(e.place(2.3, 20, 0, 0), 0.7, 26)
        poses.walk(extras[3].place(-4.0, 24, 0, 0), 0.7)
        poses.walk(extras[4].place(3.9, 28, 0, 180), 0.25)
        poses.stand(analyzer.place(3.5, 8.6, 0, -24))

    def wide() -> None:
        everyone_walk()
        studio.shoot(star, "wide", also=[a, mother, f, analyzer], azimuth=2, elevation=6, anchor=(-0.2, -0.14), fov=50, size=0.30)

    def medium() -> None:
        # 分析ロボが C クラスを登録し、持ち主が見守る
        everyone_walk()
        poses.stand(c.place(0.0, 4.3, 0, 22))
        poses.stand(analyzer.place(1.45, 5.6, 0, -26))
        analyzer.rotate("arm_r", -70, 0, 12)
        set_badge(c, 1.0)  # 鑑定の場面だけ大きく
        owner = extras[2]
        poses.stand(owner.place(-1.15, 3.7, 0, 48))
        poses.look(owner, 12, -8)
        poses.walk(star.place(3.0, 15, 0, 4), 0.2)
        poses.walk(a.place(1.3, 17, 0, 4), 0.7, 22)
        poses.walk(mother.place(-3.9, 13.5, 0, 0), 0.75)
        poses.walk(child.place(-2.9, 13.0, 0, 0), 0.22)
        poses.stand(f.place(-2.2, 13.2, 1.1, 0))
        studio.shoot(c, "full", also=[analyzer, owner], azimuth=-22, elevation=-2, anchor=(-0.1, -0.12), fov=38)

    def closeup() -> None:
        # みんなロボット連れの中、主人公だけ一人
        everyone_walk()
        poses.stand(hero.place(0, 0, 0, 0))
        poses.look(hero, -8, 4)
        poses.walk(star.place(1.0, 4.6, 0, 0), 0.2)
        poses.walk(a.place(2.6, 6.6, 0, 0), 0.7, 22)
        poses.walk(mother.place(-2.2, 5.4, 0, 0), 0.75)
        poses.walk(child.place(-1.5, 4.9, 0, 0), 0.22)
        poses.stand(f.place(-0.95, 5.0, 1.5, 0))
        studio.shoot(hero, "closeup", azimuth=-14, elevation=0, anchor=(0.0, 0.16), fov=40, f_stop=1.1, size=0.27)

    def principal_shot() -> None:
        everyone_walk()
        poses.stand(principal.place(0.2, 0, 0, 0))
        poses.look(principal, -6, 0)
        principal.express("a", 0.9)
        studio.shoot(principal, "closeup", azimuth=-16, elevation=-3, anchor=(0.0, studio.TALK_ANCHOR_Y), fov=40, f_stop=1.1, size=0.27)

    jobs = {"1_wide": wide, "2_medium": medium, "3_closeup": closeup, "4_principal": principal_shot}
    print(f"[build] {time.time() - t0:.1f}s", flush=True)
    for name, setup in jobs.items():
        if job.get("only") and name not in job["only"]:
            continue
        t = time.time()
        setup()
        studio.face_camera([ob for r in (a, b, c, d, e, f) for ob in r.badges.values()])
        studio.render(out / f"{name}.png")
        print(f"[render] {name} {time.time() - t:.1f}s", flush=True)
    if not job.get("only") or "5_cast" in job["only"]:
        everyone_walk()
        # 一覧用の立ち姿を1人ずつ撮る（並べるのは呼び出し側）
        sc = bpy.context.scene
        sc.render.resolution_x, sc.render.resolution_y = 360, 560
        for p in (*people.values(), *extras, a, b, c, d, e, f, analyzer):
            p.place(0, -80)
        for i, p in enumerate([*people.values(), *extras[:len(crowd)]]):
            poses.stand(p.place(0, 0, 0, 0))
            studio.shoot(p, "full", azimuth=-20, elevation=4, fov=36, size=0.80, anchor=(0, 0.06))
            studio.light_face(p)
            studio.render(out / "cast" / f"{i:02d}.png")
            p.place(0, -80)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback

        traceback.print_exc()
        sys.exit(1)
