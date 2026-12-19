"""口パクの確認用: セリフごとに話者のアップを撮り、全コマを連番画像で書き出す。

blender -b --python lipsync_check.py -- <job.json>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shortgen.blender import poses, studio  # noqa: E402
from shortgen.blender.skins import build_actor  # noqa: E402
from shortgen.blender.town import build_town  # noqa: E402
from shortgen.direction.speech import SpeechFrame, speech_frames  # noqa: E402


def main() -> None:
    job = json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
    out = Path(job["out"])
    spec = json.loads((out / "scene_spec.json").read_text(encoding="utf-8"))
    fps = spec["project"]["fps"]
    studio.reset_scene()
    studio.setup_look(job["width"], job["height"], job["samples"])
    studio.add_sun()
    build_town().build()
    bpy.context.scene.render.use_persistent_data = True
    actors = {}
    for cut in spec["cuts"]:
        sub = cut["subtitles"][0]
        name = sub["speaker_name"]
        if name not in actors:
            c = job["characters"][name]
            actors[name] = build_actor(f"actor{len(actors)}", c["skin"], scale=c["scale"])
        for a in actors.values():
            a.place(0, -80)
        p = poses.stand(actors[name].place(0, 0, 0, 0))
        studio.shoot(p, "closeup", azimuth=-14, anchor=(0, studio.TALK_ANCHOR_Y), fov=40, f_stop=1.1, size=0.27)
        query = json.loads((out / sub["mora_file"]).read_text(encoding="utf-8"))
        talk = speech_frames(query, sub["audio_duration_sec"], fps)
        print(f"[talk] {name}: mouth={p.has_mouth()} frames={len(talk)}", flush=True)
        for f in range(cut["start_frame"], cut["start_frame"] + cut["frames"]):
            i = f - sub["start_frame"]
            poses.stand(p)
            poses.look(p, -6, 2)
            poses.speak(p, talk[i] if 0 <= i < len(talk) else SpeechFrame())
            p.blink(1.0 if f % 80 in (40, 41, 42, 43) else 0.0)
            studio.render(out / "frames" / f"{f:05d}.png")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback

        traceback.print_exc()
        sys.exit(1)
