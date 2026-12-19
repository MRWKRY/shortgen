"""通常の Python 側から Blender をヘッドレスで起動する。"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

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


def render_town_stills(assets: dict[str, Any], out: Path, *, preview: bool, only: list[str] | None = None) -> str:
    skins_dir = get_project_root() / "assets" / "skins"
    wanted = [*assets["characters"].values(), *assets["crowd"]]
    missing = sorted({s for s in wanted if not (skins_dir / s).exists()})
    if missing:
        raise FileNotFoundError(f"スキンが見つかりません（assets/skins/）: {', '.join(missing)}")
    out = out.resolve()
    job = {
        "out": str(out), "skins_dir": str(skins_dir), "characters": assets["characters"], "crowd": assets["crowd"],
        "width": 540 if preview else 1080, "height": 960 if preview else 1920,
        "samples": 16 if preview else 96, "only": only,
    }
    blender = find_blender((assets.get("blender") or {}).get("executable"))
    return run_blender("stills_town.py", job, out / "job.json", blender=blender)
