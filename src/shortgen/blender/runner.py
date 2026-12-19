"""通常の Python 側から Blender をヘッドレスで起動する。"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from shortgen.assets import AssetsConfig
from shortgen.config import find_tool, get_project_root


def find_blender(configured: str | None = None) -> str:
    found = find_tool("blender", configured)
    if found:
        return found
    root = Path("C:/Program Files/Blender Foundation")
    candidates = sorted(root.glob("*/blender.exe"), reverse=True) if root.exists() else []
    if not candidates:
        raise RuntimeError("Blender が見つかりません。assets.yaml の blender.executable を設定してください。")
    return str(candidates[0])


def run_blender(script: str, job: dict[str, Any], job_path: Path, *, blender: str) -> str:
    """blender/ 内のスクリプトを実行し、標準出力を返す。失敗したら例外。"""
    job_path.parent.mkdir(parents=True, exist_ok=True)
    job_path.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    proc = subprocess.run(
        [blender, "-b", "--factory-startup", "--python-exit-code", "1",
         "--python", str(Path(__file__).with_name(script)), "--", str(job_path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Blender の処理に失敗しました:\n{proc.stdout[-3500:]}\n{proc.stderr[-1500:]}")
    return proc.stdout


def actor_job(assets: AssetsConfig) -> dict[str, Any]:
    """Blender 側へ渡す、役とスキンの一覧。"""
    missing = assets.missing_skins()
    if missing:
        raise FileNotFoundError(f"スキンが見つかりません（assets/skins/）: {', '.join(missing)}")
    return {
        "characters": {c.name: {"skin": str(assets.skins_dir / c.skin), "scale": c.scale} for c in assets.characters.values()},
        "crowd": [str(assets.skins_dir / s) for s in assets.crowd_skins],
    }


def render_town_stills(assets: AssetsConfig, out: Path, *, preview: bool, only: list[str] | None = None) -> str:
    out = out.resolve()
    job = {
        **actor_job(assets), "out": str(out),
        "width": 540 if preview else 1080, "height": 960 if preview else 1920,
        "samples": 16 if preview else 96, "only": only,
    }
    log = run_blender("stills_town.py", job, out / "job.json", blender=find_blender(assets.blender))
    if not only or "5_cast" in only:
        labels = [(c.name, c.skin) for c in assets.characters.values()]
        labels += [("モブ", skin) for skin in assets.crowd_skins]
        _label_cast(out, labels)
    return log


def _label_cast(out: Path, labels: list[tuple[str, str]], columns: int = 4) -> None:
    """1人ずつの立ち姿に役名とファイル名を入れ、1枚の一覧 5_cast.png にする。"""
    ffmpeg = find_tool("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg が見つかりません。")
    work = out / "cast"
    font = next((get_project_root() / "assets" / "fonts").rglob("*.ttf")).as_posix().replace(":", r"\:")
    inputs, chains = [], []
    for i, (name, skin) in enumerate(labels):
        (work / f"{i:02d}.txt").write_text(name, encoding="utf-8")
        inputs += ["-i", f"{i:02d}.png"]
        style = f"fontfile='{font}':fontcolor=white:borderw=4:bordercolor=black:x=(w-tw)/2"
        chains.append(
            f"[{i}]drawtext=textfile={i:02d}.txt:{style}:fontsize=34:y=h-76,"
            f"drawtext=text='{skin}':{style}:fontsize=18:y=h-32[v{i}]"
        )
    layout = "|".join(f"{i % columns * 360}_{i // columns * 560}" for i in range(len(labels)))
    chains.append("".join(f"[v{i}]" for i in range(len(labels))) + f"xstack=inputs={len(labels)}:layout={layout}:fill=0x202428")
    proc = subprocess.run(
        [ffmpeg, "-v", "error", "-y", *inputs, "-filter_complex", ";".join(chains), "-frames:v", "1", "../5_cast.png"],
        cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"登場人物一覧の作成に失敗しました: {proc.stderr[-800:]}")
