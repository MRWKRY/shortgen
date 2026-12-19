"""通常の Python 側から Blender をヘッドレスで起動する。"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from shortgen.assets import AssetsConfig
from shortgen.config import find_tool, get_project_root
from shortgen.direction.places import custom_stages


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


def _stages_for(plans: list[dict[str, Any]]) -> dict[str, Any]:
    """使われている自作の舞台だけを取り出す。"""
    return {k: v for k, v in custom_stages().items() if any(p.get("set") == k for p in plans)}


def _code_hash() -> str:
    """映像に関わるコードの指紋。コードが変わったら描き直す。"""
    root = Path(__file__).parents[1]
    skip = {"runner.py", "groups.py", "stills_town.py", "lipsync_check.py", "plan.py", "places.py", "memo.py"}
    files = [*sorted((root / "blender").glob("*.py")), *sorted((root / "direction").glob("*.py"))]
    return hashlib.sha256(b"".join(f.read_bytes() for f in files if f.name not in skip)).hexdigest()


def _ffmpeg(ffmpeg: str, args: list[str]) -> None:
    proc = subprocess.run(
        [ffmpeg, "-v", "error", "-y", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"動画の書き出しに失敗しました: {proc.stderr[-1500:]}")


def _skins_hash(assets: AssetsConfig) -> str:
    """スキンの中身の指紋。同じファイル名のまま差し替えても描き直すため。"""
    names = sorted({c.skin for c in assets.characters.values()} | set(assets.crowd_skins))
    h = hashlib.sha256()
    for n in names:
        for f in (assets.skins_dir / n, (assets.skins_dir / n).with_suffix(".face.json")):
            h.update(f.read_bytes() if f.exists() else b"-")
    return h.hexdigest()


def _glyphs(plans: list[dict[str, Any]], ffmpeg: str) -> dict[str, list[str]]:
    """画面に出す漢字・かなを、OS のフォントから 16x16 のドット絵にする。"""
    texts = []
    for d in plans:
        texts += [v for a in d["actors"] for _, v in a.get("screen") or []]
        for p in (d.get("panels") or {}).values():
            texts += [v for _, v in p] if isinstance(p, list) else []
    chars = sorted({c for t in texts for c in t if ord(c) > 0xFF})
    if not chars:
        return {}
    font = next((f for f in (Path("C:/Windows/Fonts/msgothic.ttc"), Path("C:/Windows/Fonts/YuGothB.ttc")) if f.exists()), None)
    if font is None:
        raise RuntimeError("画面用の日本語フォント（MS ゴシック）が見つかりません。")
    out = {}
    path = str(font).replace("\\", "/").replace(":", "\\:")
    for c in chars:
        # 2倍で描いて縮め、線の濃い所だけを残す
        vf = f"drawtext=fontfile='{path}':text='{c}':fontsize=64:fontcolor=white:x=(w-text_w)/2:y=(h-text_h)/2,scale=16:16:flags=area"
        proc = subprocess.run(
            [ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=black:s=66x66:d=0.04", "-vf", vf, "-frames:v", "1",
             "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=False,
        )
        if proc.returncode != 0 or len(proc.stdout) != 256:
            raise RuntimeError(f"文字のドット絵化に失敗しました: {c} {proc.stderr.decode('utf-8', 'replace')[-400:]}")
        peak = max(proc.stdout) or 1
        out[c] = ["".join("1" if v > peak * 0.36 else "0" for v in proc.stdout[i * 16:i * 16 + 16]) for i in range(16)]
    return out


def render_cut_frames(
    resolved: dict[str, dict[str, Any]], assets: AssetsConfig, out: Path, *, at: list[float], ffmpeg: str, width: int = 540, samples: int = 12,
    fps: int = 30,
) -> tuple[list[Path], list[dict[str, Any]]]:
    """構図の確認用: 各カットの決まった位置（0〜1）のコマだけを描く。"""
    out = out.resolve()
    items, files = [], []
    for cid, plan in resolved.items():
        only = sorted({round((plan["frames"] - 1) * k) for k in at})
        folder = out / f"cut_{cid}"
        shutil.rmtree(folder, ignore_errors=True)
        items.append({"plan": plan, "speech": [], "frames_dir": str(folder), "only": only})
        files += [folder / f"{f:05d}.png" for f in only]
    job = {
        **actor_job(assets), "width": width, "height": width * 16 // 9, "fps": fps, "samples": samples, "cuts": items,
        "glyphs": _glyphs(list(resolved.values()), ffmpeg), "stages": _stages_for(list(resolved.values())),
    }
    text = run_blender("render_cuts.py", job, out / "check_job.json", blender=find_blender(assets.blender))
    return files, [json.loads(ln[5:]) for ln in text.splitlines() if ln.startswith("[qc] ")]


def render_cut_clips(
    spec: dict[str, Any],
    resolved: dict[str, dict[str, Any]],
    assets: AssetsConfig,
    out: Path,
    *,
    samples: int,
    ffmpeg: str,
    log: Any,
) -> tuple[list[Path], list[dict[str, Any]]]:
    """カットごとの無音の動画を作る。内容が変わっていないカットは前回のものを使う。

    (全カットの動画, 構図チェックの結果) を返す。プランの無いカットは黒画面。
    """
    out = out.resolve()
    clips_dir = out / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    w, h, fps = (spec["project"][k] for k in ("width", "height", "fps"))
    code, cast = _code_hash() + _skins_hash(assets), actor_job(assets)
    encode = [
        "-c:v", "libx264", "-preset", "fast", "-crf", "12", "-pix_fmt", "yuv420p", "-video_track_timescale", "15360",
    ]
    clips, todo, reports = [], [], {}
    for cut in spec["cuts"]:
        cid = str(cut["cut_id"])
        clip = clips_dir / f"cut_{cid}.mp4"
        clips.append(clip)
        if cid not in resolved:
            if not cut["is_blackout"]:
                cut["warnings"].append("演出プランが無いため黒画面です。")
            black = ["-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:r={fps}", "-frames:v", str(cut["frames"])]
            _ffmpeg(ffmpeg, [*black, *encode, str(clip)])
            continue
        speech = [
            {
                "who": s["speaker_name"], "start": s["start_frame"] - cut["start_frame"],
                "sec": s["audio_duration_sec"], "query": str(out / s["mora_file"]),
            }
            for s in cut["subtitles"] if s["is_dialogue"] and s.get("mora_file")
        ]
        # 効果音は映像に関係しないので、変えても描き直さない
        plan = {k: v for k, v in resolved[cid].items() if k != "sfx"}
        item = {"plan": plan, "speech": speech, "frames_dir": str(out / "frames" / f"cut_{cid}")}
        parts = [item, cast, w, h, fps, samples, code, *([st] if (st := _stages_for([plan])) else [])]
        content = json.dumps(parts, ensure_ascii=False, sort_keys=True)
        key = hashlib.sha256(content.encode()).hexdigest()
        meta = clip.with_suffix(".json")
        saved = json.loads(meta.read_text(encoding="utf-8")) if meta.exists() and clip.exists() else {}
        if saved.get("key") == key:
            reports[cid] = saved["qc"]
        else:
            todo.append((cid, cut, clip, meta, key, item))
    if todo:
        log.info(f"3D 映像を描画します: カット {', '.join(t[0] for t in todo)}")
        for *_, item in todo:
            shutil.rmtree(item["frames_dir"], ignore_errors=True)
        job = {**cast, "width": w, "height": h, "fps": fps, "samples": samples, "cuts": [t[-1] for t in todo],
               "glyphs": _glyphs([t[-1]["plan"] for t in todo], ffmpeg), "stages": _stages_for([t[-1]["plan"] for t in todo])}
        text = run_blender("render_cuts.py", job, out / "render_job.json", blender=find_blender(assets.blender))
        for line in text.splitlines():
            if line.startswith("[qc] "):
                qc = json.loads(line[5:])
                reports[str(qc["cut"])] = qc
            elif line.startswith("[time]"):
                log.info(line)
        for cid, cut, clip, meta, key, item in todo:
            made = len(list(Path(item["frames_dir"]).glob("*.png")))
            if made != cut["frames"]:
                raise RuntimeError(f"カット{cid}: 画像が {made} 枚しかありません（必要 {cut['frames']} 枚）。")
            _ffmpeg(ffmpeg, ["-framerate", str(fps), "-i", str(Path(item["frames_dir"]) / "%05d.png"), *encode, str(clip)])
            meta.write_text(json.dumps({"key": key, "qc": reports[cid]}, ensure_ascii=False), encoding="utf-8")
            shutil.rmtree(item["frames_dir"])
    for cut in spec["cuts"]:
        cut["warnings"] += (reports.get(str(cut["cut_id"])) or {}).get("notes", [])
    return clips, list(reports.values())
