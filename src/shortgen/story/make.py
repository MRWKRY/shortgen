"""ストーリー → カット表 → 演出 → 構図の確認 → 動画 を一気に行う。

途中の結果は出力フォルダに残り、もう一度実行すると、変わった所だけを作り直す。
  cuttable.md     カット表。手で直してよい（直したカットだけ演出を作り直す）
  memo.yaml       AI が書いた演出メモ。手で直してよい
  plan.yaml       座標やカメラの数値。ここを直したカットは、以後 AI も自動修正も書き換えない
  check.png       全カットの始め・中央・終わり
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from shortgen.assets import AssetsConfig
from shortgen.audio.casting import CastConfig
from shortgen.audio.pipeline import process_scene_audio
from shortgen.config import AppConfig, get_project_root, load_config_file
from shortgen.cuttable.parser import parse_cuttable_file
from shortgen.direction.memo import check_memo, compile_cut
from shortgen.direction.places import all_places, custom_stages, load_stages, stage_places
from shortgen.direction.plan import resolve_plan
from shortgen.spec import apply_reading_replacements, build_spec
from shortgen.story.llm import Gemini
from shortgen.story.writer import write_cuttable, write_memos, write_stage
from shortgen.subtitles.generator import add_chunks
from shortgen.timeline.calculator import compute_timeline
from shortgen.utils.logging_jp import setup_logger
from shortgen.utils.yaml_io import dump_yaml, load_yaml

CHECK_AT = [0.02, 0.5, 0.98]
MAX_SAFETY = 3


def _digest(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _cut_digest(cut: dict[str, Any]) -> str:
    """演出に関わる中身。声の長さが少し変わっただけでは作り直さない。"""
    return _digest([cut["location"], cut["camera_text"], cut["action_text"], [(s["text"], s["speaker_name"]) for s in cut["subtitles"]]])


def is_bad(qc: dict[str, Any]) -> bool:
    if qc.get("shrink", 1.0) < 0.42:  # 全員を入れようとして、主役が豆粒になっている
        return True
    return any(not c["fits"] or c["visible"] < 0.6 for c in qc["checks"].values()) or any("構図の条件" in n for n in qc["notes"])


class Maker:
    def __init__(self, args: argparse.Namespace, client: Callable[[AppConfig, bool], Any], llm: Any = None) -> None:
        self.args = args
        self.log = setup_logger()
        self.config = AppConfig.load(args.config)
        self.cast = CastConfig.load(args.cast)
        self.assets = AssetsConfig.load(args.assets)
        self.sounds = load_config_file(None, "sounds.yaml")
        self.user_dict = load_config_file(None, "user_dict.yaml")
        self.places = all_places()
        self.client = client(self.config, args.mock_voice)
        self.llm = llm or Gemini(self.config)
        story = Path(args.story)
        if not story.exists():
            raise FileNotFoundError(f"ストーリーのファイルがありません: {story}")
        self.story = story.read_text(encoding="utf-8")
        if not self.story.strip():
            raise ValueError(f"ストーリーが空です: {story}")
        self.out = Path(args.out or Path("out") / story.stem)
        self.out.mkdir(parents=True, exist_ok=True)
        self.table, self.memo_file, self.plan_file = (self.out / n for n in ("cuttable.md", "memo.yaml", "plan.yaml"))
        self.state_file = self.out / "state.json"
        self.state: dict[str, Any] = json.loads(self.state_file.read_text(encoding="utf-8")) if self.state_file.exists() else {}

    def save_state(self) -> None:
        self.state_file.write_text(json.dumps(self.state, ensure_ascii=False, indent=1), encoding="utf-8")

    # ---- 1. カット表 ----

    def make_table(self) -> None:
        told = self.state.get("story")
        same = told in (None, _digest(self.story))
        if self.table.exists() and same and self.args.redo != "table":
            self.log.info(f"カット表は前回のものを使います: {self.table}")
        else:
            if self.table.exists():  # 手で直した表を失わないように残す
                backup = self.table.with_suffix(".old.md")
                backup.write_text(self.table.read_text(encoding="utf-8"), encoding="utf-8")
                self.log.info(f"前のカット表は {backup.name} に残しました。")
            self.log.info(f"ストーリーからカット表を作ります（{self.config.llm_model}）。")
            text = write_cuttable(
                self.story, llm=self.llm, assets=self.assets, cast=self.cast, sounds=self.sounds, places=self.places,
                max_total_sec=self.config.max_total_sec, log=self.log,
            )
            self.table.write_text(text, encoding="utf-8")
        self.state["story"] = _digest(self.story)
        self.save_state()

    # ---- 2. 声と時間 ----

    def make_spec(self) -> dict[str, Any]:
        """声を作り、字幕の出る時刻まで決める（動画を作る処理と同じ計算）。"""
        parsed = parse_cuttable_file(self.table)
        spec = build_spec(parsed, config=self.config, cast=self.cast, user_dict=self.user_dict)
        process_scene_audio(
            spec, out_dir=self.out, config=self.config, cast=self.cast, client=self.client, user_dict=self.user_dict, logger=self.log,
        )
        compute_timeline(spec, self.config)
        add_chunks(
            spec, out_dir=self.out, sub_cfg=load_config_file(None, "subtitles.yaml"),
            protected=tuple(self.user_dict.get("reading_replacements") or {}),
            count_moras=lambda t: self.client.count_moras_cached(apply_reading_replacements(t, self.user_dict), self.config.cache_path),
        )
        return spec

    # ---- 3. 演出 ----

    def make_plan(self, spec: dict[str, Any]) -> dict[str, Any]:
        fps = spec["project"]["fps"]
        cuts = {c["cut_id"]: c for c in spec["cuts"] if not c["is_blackout"]}
        memos = {int(m["cut"]): m for m in (load_yaml(self.memo_file) or [])} if self.memo_file.exists() else {}
        plan = {int(k): v for k, v in ((load_yaml(self.plan_file) or {}).get("cuts") or {}).items()} if self.plan_file.exists() else {}
        done = self.state.setdefault("cuts", {})
        again = {int(v) for v in (self.args.redo_cuts or "").replace("、", ",").split(",") if v.strip()}
        missing = again - set(cuts)
        if missing:
            raise ValueError(f"--redo-cuts のカットがありません: {sorted(missing)}")
        if self.args.redo in ("memo", "table"):
            again = set(cuts)
        # 手で直されたプランは、直した人のもの。作り直しを頼まれるまで触らない
        own = {i for i in plan if i in cuts and i not in again and _digest(plan[i]) != (done.get(str(i)) or {}).get("plan")}
        todo = [i for i in cuts if i not in own and (i in again or i not in memos or (done.get(str(i)) or {}).get("source") != _cut_digest(cuts[i]))]
        if todo:
            self.log.info(f"演出を考えます: カット {', '.join(map(str, todo))}")
            memos.update(write_memos(
                spec, todo, llm=self.llm, places=self.places, assets=self.assets, sounds=self.sounds, story=self.story, log=self.log,
            ))
        for i, c in cuts.items():
            old = done.get(str(i)) or {}
            if i in own:
                self.log.info(f"カット{i}: 手で直した plan.yaml をそのまま使います。")
                continue
            bad = check_memo(memos[i], c, self.places, self.assets, self.sounds)
            if bad:
                raise ValueError(f"memo.yaml のカット{i} に間違いがあります:\n" + "\n".join(f"- {b}" for b in bad))
            safety = old.get("safety", 0) if old.get("memo") == _digest(memos[i]) else 0
            plan[i] = compile_cut(memos[i], c, self.places[memos[i]["place"]], fps, safety=safety)
            done[str(i)] = {"source": _cut_digest(c), "memo": _digest(memos[i]), "plan": _digest(plan[i]), "safety": safety}
        self.memos = {i: memos[i] for i in cuts if i in memos}
        self.plan = {i: plan[i] for i in cuts}
        self.own = own
        self.save_plan()
        resolve_plan(self._keys(), spec, self.assets)  # 書き間違いがあれば、描く前にここで止まる
        return self.plan

    def _keys(self) -> dict[str, Any]:
        return {str(k): v for k, v in self.plan.items()}

    def save_plan(self) -> None:
        dump_yaml([self.memos[i] for i in sorted(self.memos)], self.memo_file)
        dump_yaml({"cuts": self._keys()}, self.plan_file)
        # 書き出して読み直した形で指紋を取る（次に読んだときと必ず同じになる）
        saved = load_yaml(self.plan_file)["cuts"]
        for i in self.plan:
            if i not in self.own:
                self.state["cuts"][str(i)]["plan"] = _digest(saved[str(i)])
        self.save_state()

    # ---- 4. 構図の確認と自動修正 ----

    def check(self, spec: dict[str, Any]) -> list[int]:
        """全カットを描いてみて、見切れや隠れがあるカットは撮り方を単純にしてやり直す。直らなかったカットを返す。"""
        from shortgen.blender.runner import render_cut_frames
        from shortgen.video.compositor import tile_images

        fps = spec["project"]["fps"]
        cuts = {c["cut_id"]: c for c in spec["cuts"]}
        todo, shots, failed = list(self.plan), {}, []
        while todo:
            resolved = resolve_plan({str(i): self.plan[i] for i in todo}, spec, self.assets)
            self.log.info(f"構図を確かめます: カット {', '.join(map(str, todo))}")
            files, qc = render_cut_frames(
                resolved, self.assets, self.out / "check", at=CHECK_AT, ffmpeg=self.config.require_ffmpeg(), samples=12, fps=fps,
            )
            for f in files:
                shots.setdefault(int(f.parent.name[4:]), []).append(f)
            again = []
            for q in qc:
                i = int(q["cut"])
                if not is_bad(q):
                    continue
                state = self.state["cuts"].get(str(i)) or {}
                if i in self.own or state.get("safety", 0) >= MAX_SAFETY:
                    failed.append(i)
                    continue
                state["safety"] = state.get("safety", 0) + 1
                self.plan[i] = compile_cut(self.memos[i], cuts[i], self.places[self.memos[i]["place"]], fps, safety=state["safety"])
                shots.pop(i, None)
                again.append(i)
            if again:
                self.log.info(f"見切れや隠れがあるので、撮り方を変えます: カット {', '.join(map(str, again))}")
                self.save_plan()
            todo = again
        tile_images([f for i in sorted(shots) for f in shots[i]], self.out / "check.png", columns=6, width=300, config=self.config)
        for i in failed:
            self.log.warning(f"カット{i}: 構図が条件を満たせていません。check.png を見て、memo.yaml か plan.yaml を直してください。")
        return failed


def run_make(args: argparse.Namespace, *, build: Callable[[argparse.Namespace], int], client: Callable[..., Any], llm: Any = None) -> int:
    m = Maker(args, client, llm)
    m.make_table()
    if args.until == "table":
        m.log.info(f"カット表ができました: {m.table}")
        return 0
    spec = m.make_spec()
    m.make_plan(spec)
    m.check(spec)
    if args.until == "check":
        m.log.info(f"構図の一覧ができました: {m.out / 'check.png'}")
        return 0
    preview = args.until == "preview"
    return build(argparse.Namespace(
        cuttable=str(m.table), plan=str(m.plan_file), out=str(m.out / "preview") if preview else str(m.out), preview=preview,
        cuts=None, bgm=args.bgm, no_bgm=args.no_bgm, check=None, samples=None, assets=args.assets, no_video=False, subtitles=None,
        user_dict=None, sounds=None, config=args.config, cast=args.cast, mock_voice=args.mock_voice,
    ))


def run_stage(args: argparse.Namespace, *, llm: Any = None) -> int:
    """新しい舞台を作り、立ち位置ごとの見本画像を描く。"""
    from shortgen.blender.runner import render_cut_frames
    from shortgen.video.compositor import tile_images

    log, config, assets = setup_logger(), AppConfig.load(args.config), AssetsConfig.load(args.assets)
    if not args.name.isascii() or not args.name.replace("_", "").isalnum():
        raise ValueError("舞台の名前は、半角英数字と _ で付けてください。")
    file = get_project_root() / "assets" / "stages" / f"{args.name}.yaml"
    if args.request:
        if file.exists():
            raise ValueError(f"{file} はもうあります。別の名前にするか、ファイルを消してから実行してください。")
        log.info(f"舞台を考えます（{config.llm_model}）。")
        data = write_stage(args.name, args.request, llm=llm or Gemini(config), taken=set(all_places()), log=log)
        dump_yaml(data, file)
        log.info(f"舞台を書き出しました: {file}")
    elif not file.exists():
        raise FileNotFoundError(f"舞台のファイルがありません: {file}")
    custom_stages.__globals__["_custom"].cache_clear()
    data = load_stages()[args.name]
    cut = {"cut_id": 0, "location": None, "start_frame": 0, "frames": 60, "subtitles": [], "camera_text": "", "action_text": ""}
    hero = next(iter(assets.characters))
    resolved = {}
    places = stage_places(args.name, data)
    from shortgen.direction.plan import resolve_cut

    for n, p in enumerate(places):
        for k, (size, side) in enumerate((("wide", "front"), ("full", "front_right"), ("bust", "front_left"))):
            memo = {"place": p.name, "people": [{"id": "hero", "who": hero}], "shots": [{"subject": "hero", "size": size, "side": side}]}
            cid = n * 3 + k
            resolved[str(cid)] = resolve_cut(compile_cut(memo, {**cut, "cut_id": cid}, p), {**cut, "cut_id": cid}, 30, assets)
    out = get_project_root() / "out" / "stages" / args.name
    files, qc = render_cut_frames(resolved, assets, out, at=[0.5], ffmpeg=config.require_ffmpeg(), samples=24)
    tile_images(files, out / "sheet.png", columns=3, width=400, config=config)
    for q in qc:
        if is_bad(q):
            log.warning(f"立ち位置「{places[int(q['cut']) // 3].name}」は、カメラと人の間に物があります。")
    log.info(f"見本画像: {out / 'sheet.png'}")
    return 0
