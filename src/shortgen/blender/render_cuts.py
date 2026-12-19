"""演出プランに沿って、カットごとの連番画像を書き出す。

blender -b --python render_cuts.py -- <job.json>
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shortgen.blender import studio  # noqa: E402
from shortgen.blender.performance import Cut, Pool  # noqa: E402
from shortgen.blender.pixelfont import load_wide  # noqa: E402
from shortgen.blender.sets import BUILDERS, build_custom  # noqa: E402
from shortgen.direction.speech import speech_frames  # noqa: E402


def _stage(stages: dict, name: str, custom: dict):
    """舞台を（初めてなら）作り、その舞台だけを表示する。"""
    if name not in stages:
        before = set(bpy.data.objects)
        stage = BUILDERS[name]() if name in BUILDERS else build_custom(name, custom[name])
        stage.build()
        stage.objects = [ob for ob in bpy.data.objects if ob not in before]
        stages[name] = stage
    for k, s in stages.items():
        s.show(k == name)
    return stages[name]


def main() -> None:
    job = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
    fps = job["fps"]
    studio.reset_scene()
    studio.setup_look(job["width"], job["height"], job["samples"])
    sun = studio.add_sun()
    load_wide(job.get("glyphs") or {})
    stages: dict = {}
    spots: list = []
    bpy.context.scene.render.image_settings.compression = 10
    pool = Pool(job["characters"], job["crowd"])
    for item in job["cuts"]:
        t0 = time.time()
        talks: dict[str, dict] = {}
        for s in item["speech"]:
            query = json.loads(Path(s["query"]).read_text(encoding="utf-8"))
            frames = speech_frames(query, s["sec"], fps)
            talks.setdefault(s["who"], {}).update({s["start"] + i: f for i, f in enumerate(frames)})
        plan = item["plan"]
        stage = _stage(stages, plan["set"], job.get("stages") or {})
        studio.turn_sun(sun, **(plan.get("sun") or ({"strength": 0.0} if stage.indoor else {})))
        studio.set_ambient(stage.indoor)
        studio.set_time(sun, "day" if stage.indoor else plan.get("time", "day"))
        if stage.indoor and not spots:
            spots = studio.add_spots()
        for ob in spots:
            ob.hide_render = not stage.indoor
        cut = Cut(plan, pool, fps, talks, stage)
        report = cut.plan_camera(job["width"] / job["height"])
        print("[qc] " + json.dumps(report, ensure_ascii=False), flush=True)
        t1 = time.time()
        for f in item.get("only") or range(cut.frames):
            cut.shoot(f)
            studio.render(Path(item["frames_dir"]) / f"{f:05d}.png")
        cut.close()
        pool.release()
        per = (time.time() - t1) / len(item.get("only") or range(cut.frames))
        print(f"[time] cut {report['cut']}: setup {t1 - t0:.1f}s, {per:.2f}s/frame", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback

        traceback.print_exc()
        sys.exit(1)
