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
from shortgen.blender.town import build_town  # noqa: E402
from shortgen.direction.speech import speech_frames  # noqa: E402


def main() -> None:
    job = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
    fps = job["fps"]
    studio.reset_scene()
    studio.setup_look(job["width"], job["height"], job["samples"])
    studio.add_sun()
    build_town().build()
    bpy.context.scene.render.image_settings.compression = 10
    pool = Pool(job["characters"], job["crowd"])
    for item in job["cuts"]:
        t0 = time.time()
        talks: dict[str, dict] = {}
        for s in item["speech"]:
            query = json.loads(Path(s["query"]).read_text(encoding="utf-8"))
            frames = speech_frames(query, s["sec"], fps)
            talks.setdefault(s["who"], {}).update({s["start"] + i: f for i, f in enumerate(frames)})
        cut = Cut(item["plan"], pool, fps, talks)
        report = cut.plan_camera(job["width"] / job["height"])
        print("[qc] " + json.dumps(report, ensure_ascii=False), flush=True)
        t1 = time.time()
        for f in range(cut.frames):
            cut.shoot(f)
            studio.render(Path(item["frames_dir"]) / f"{f:05d}.png")
        cut.close()
        pool.release()
        per = (time.time() - t1) / cut.frames
        print(f"[time] cut {report['cut']}: setup {t1 - t0:.1f}s, {per:.2f}s/frame", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback

        traceback.print_exc()
        sys.exit(1)
