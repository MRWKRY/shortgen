"""口パクとうなずきを実際の声で確認する動画を作る（VOICEVOX が必要）。

python tools/lipsync_check.py  →  out/lipsync/final.mp4
3番目の人気者だけは、口モーフの無い placeholder_mob_a.png に差し替えて、うなずきを確認する。
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from shortgen.assets import AssetsConfig  # noqa: E402
from shortgen.blender.runner import actor_job, find_blender, run_blender  # noqa: E402
from shortgen.cli import main as cli  # noqa: E402
from shortgen.config import AppConfig, load_config_file  # noqa: E402
from shortgen.subtitles.generator import resolve_font_path  # noqa: E402
from shortgen.video.compositor import _run_ffmpeg, compose_video  # noqa: E402

out = ROOT / "out" / "lipsync"
if cli(["build", str(ROOT / "tools" / "lipsync_cuttable.md"), "--out", str(out), "--no-video", "--preview"]):
    sys.exit(1)
spec = json.loads((out / "scene_spec.json").read_text(encoding="utf-8"))
assets, config = AssetsConfig.load(), AppConfig.load(None)
job = {**actor_job(assets), "out": str(out), "width": 540, "height": 960, "samples": 12}
job["characters"]["人気者"]["skin"] = str(assets.skins_dir / "placeholder_mob_a.png")
shutil.rmtree(out / "frames", ignore_errors=True)
log = run_blender("lipsync_check.py", job, out / "job.json", blender=find_blender(assets.blender))
print("\n".join(ln for ln in log.splitlines() if ln.startswith("[")))
_run_ffmpeg(
    [config.require_ffmpeg(), "-y", "-framerate", str(spec["project"]["fps"]), "-i", "frames/%05d.png",
     "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "talk.mp4"], cwd=out, what="連番画像の動画化",
)
wav = next(p for p in out.rglob("*.wav") if "master" in p.name)
print(compose_video(
    spec, out_dir=out, master_wav=wav, ass_path=out / "subtitles.ass",
    font_path=resolve_font_path(load_config_file(None, "subtitles.yaml")), config=config, cut_video_clips=[out / "talk.mp4"],
))
