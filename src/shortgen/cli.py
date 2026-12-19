"""コマンドライン: `python -m shortgen build <カット表.md>` / `voices`。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from shortgen.assets import AssetsConfig
from shortgen.audio.casting import CastConfig
from shortgen.audio.mixer import attach_bgm, mix_master_audio
from shortgen.audio.mock_tts import MockVoicevoxClient
from shortgen.audio.pipeline import process_scene_audio
from shortgen.audio.voicevox import VoicevoxClient, VoicevoxError
from shortgen.config import AppConfig, get_project_root, load_config_file
from shortgen.cuttable.parser import parse_cuttable_file
from shortgen.direction.plan import attach_sfx, load_plan, resolve_plan
from shortgen.report.builder import write_report
from shortgen.report.credits import build_credits_text
from shortgen.spec import apply_reading_replacements, build_spec
from shortgen.subtitles.generator import add_chunks, resolve_font_path, write_ass, write_srt
from shortgen.timeline.calculator import compute_timeline
from shortgen.utils.logging_jp import setup_logger
from shortgen.video.compositor import compose_video, make_sheet


def _client(config: AppConfig, mock: bool) -> VoicevoxClient:
    if mock:
        return MockVoicevoxClient()
    return VoicevoxClient(config.voicevox_url, config.voicevox_timeout_sec)


def _check_frames(args, config, spec, resolved, assets, out: Path, log) -> int:
    """各カットの数コマだけを描き、1枚に並べる（構図を素早く確かめる）。"""
    from shortgen.blender.runner import render_cut_frames
    from shortgen.video.compositor import tile_images

    at = [float(v) for v in args.check.split(",")]
    files, qc = render_cut_frames(
        resolved, assets, out / "check", at=at, ffmpeg=config.require_ffmpeg(), samples=args.samples or 12, fps=spec["project"]["fps"],
    )
    tile_images(files, out / "check.png", columns=max(len(at), 6 // len(at) * len(at)), width=300, config=config)
    for q in qc:
        bad = {f: c for f, c in q["checks"].items() if not c["fits"] or c["visible"] < 0.6}
        log.info(f"カット{q['cut']}: 向き補正 {q['turned']}° / 揺れ {q['jolt']} / {'OK' if not bad else bad} {' '.join(q['notes'])}")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    log = setup_logger()
    config = AppConfig.load(args.config)
    cast = CastConfig.load(args.cast)
    sub_cfg = load_config_file(args.subtitles, "subtitles.yaml")
    user_dict = load_config_file(args.user_dict, "user_dict.yaml")
    sounds_cfg = load_config_file(args.sounds, "sounds.yaml")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    log.info(f"カット表を読み込みます: {args.cuttable}")
    parsed = parse_cuttable_file(args.cuttable)
    if args.cuts:
        ranges = [part.partition("-") for part in args.cuts.split(",")]
        parsed.cuts = [c for c in parsed.cuts if any(int(lo) <= int(c.cut_id) <= int(hi or lo) for lo, _, hi in ranges)]
        if not parsed.cuts:
            raise ValueError(f"--cuts {args.cuts} に当たるカットがありません。")
    spec = build_spec(
        parsed, config=config, cast=cast, user_dict=user_dict, preview=args.preview,
        source_cuttable=str(Path(args.cuttable).resolve()),
    )
    if args.mock_voice:
        log.warning("--mock-voice: 仮音声で生成します。")
    client = _client(config, args.mock_voice)

    stats = process_scene_audio(spec, out_dir=out, config=config, cast=cast, client=client, user_dict=user_dict, logger=log)
    log.info(f"音声: 新規 {stats.synthesized_count} / 使い回し {stats.cache_hit_count}")
    compute_timeline(spec, config)
    add_chunks(
        spec, out_dir=out, sub_cfg=sub_cfg,
        protected=tuple(user_dict.get("reading_replacements") or {}),
        count_moras=lambda t: client.count_moras_cached(apply_reading_replacements(t, user_dict), config.cache_path),
    )
    resolved: dict = {}
    if args.plan:
        assets = AssetsConfig.load(args.assets)
        resolved = resolve_plan(load_plan(args.plan), spec, assets)
        attach_sfx(spec, resolved, sounds_cfg, get_project_root())
    if args.check:
        return _check_frames(args, config, spec, resolved, assets, out, log)
    if not args.no_bgm:
        attach_bgm(spec, sounds_cfg, get_project_root(), args.bgm)
    ass_path = write_ass(spec, out / "subtitles.ass", sub_cfg)
    write_srt(spec, out / "final.srt")
    (out / "scene_spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    build_credits_text(
        spec, audio_stats=stats, cast=cast, sounds_cfg=sounds_cfg, out_dir=out, mock_voice=args.mock_voice
    )
    write_report(spec, out / "report.md", audio_stats=stats, mock_voice=args.mock_voice)
    master = mix_master_audio(spec, out_dir=out, config=config)

    if not args.no_video:
        clips = None
        if resolved:
            from shortgen.blender.runner import render_cut_clips

            clips, qc = render_cut_clips(
                spec, resolved, assets, out, samples=args.samples or (16 if args.preview else 64),
                ffmpeg=config.require_ffmpeg(), log=log,
            )
            (out / "camera_check.json").write_text(json.dumps(qc, ensure_ascii=False, indent=1), encoding="utf-8")
            write_report(spec, out / "report.md", audio_stats=stats, mock_voice=args.mock_voice)
        log.info("動画を合成します。")
        final = compose_video(
            spec, out_dir=out, master_wav=master, ass_path=ass_path,
            font_path=resolve_font_path(sub_cfg), config=config, cut_video_clips=clips,
        )
        if resolved:
            marks = [c["start_frame"] + round((c["frames"] - 1) * k) for c in spec["cuts"] for k in (0.02, 0.5, 0.98)]
            make_sheet(final, marks, out / "contact_sheet.png", config=config, columns=6, thumb_width=270)
        chunks = [ch for c in spec["cuts"] for s in c["subtitles"] for ch in s["chunks"]]
        if chunks:
            # ポップの動きが終わった、次に切り替わる直前のコマで確認する
            make_sheet(final, [ch["end_frame"] - 1 for ch in chunks], out / "subtitle_sheet.png", config=config)
    for w in [*spec["warnings"], *(f"カット {c['cut_id']}: {w}" for c in spec["cuts"] for w in c["warnings"])]:
        log.warning(w)
    log.info(f"完了: {out} / {spec['total_sec']:.2f} 秒")
    return 0


def cmd_make(args: argparse.Namespace) -> int:
    from shortgen.story.make import run_make

    return run_make(args, build=cmd_build, client=_client)


def cmd_stage(args: argparse.Namespace) -> int:
    from shortgen.story.make import run_stage

    return run_stage(args)


def cmd_voices(args: argparse.Namespace) -> int:
    """cast.yaml の配役が VOICEVOX で使えるか確認する。"""
    client = _client(AppConfig.load(args.config), args.mock_voice)
    ok = True
    for role, rc in CastConfig.load(args.cast).roles.items():
        if rc.audio_source == "user":
            print(f"[OK] {role}: ユーザー音声")
            continue
        try:
            style_id = client.resolve_style_id(rc.voicevox_speaker or "", rc.voicevox_style or "")
            print(f"[OK] {role}: {rc.voicevox_speaker}（{rc.voicevox_style}） ID={style_id}")
        except VoicevoxError as exc:
            print(f"[NG] {role}: {exc}")
            ok = False
    return 0 if ok else 1


def cmd_stills(args: argparse.Namespace) -> int:
    """大通りの静止画（画風と登場人物の確認用）。"""
    from shortgen.blender.runner import render_town_stills

    log = render_town_stills(
        AssetsConfig.load(args.assets), Path(args.out), preview=args.preview, only=args.only
    )
    print("\n".join(ln for ln in log.splitlines() if ln.startswith(("[camera]", "[build]", "[render]"))))
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="shortgen", description="カット表から縦型ショート動画を作る")
    sub = parser.add_subparsers(required=True)

    b = sub.add_parser("build", help="カット表から MP4 を作る")
    b.add_argument("cuttable", help="カット表（Markdown）")
    b.add_argument("--out", default="out/build", help="出力フォルダ")
    b.add_argument("--preview", action="store_true", help="540x960 で素早く作る")
    b.add_argument("--plan", help="演出プラン（YAML）。指定すると 3D 映像を付ける")
    b.add_argument("--cuts", help="作るカット（例 1-4 や 1-4,8）")
    b.add_argument("--bgm", help="BGM を変える（sounds.yaml の曲名か、音声ファイル）")
    b.add_argument("--no-bgm", action="store_true", help="BGM を付けない")
    b.add_argument("--check", metavar="0,0.5,1", help="動画にせず、各カットの指定位置のコマだけ描いて並べる")
    b.add_argument("--samples", type=int, help="描画の細かさ（既定 64、プレビューは 16）")
    b.add_argument("--assets", help="見た目の割り当て（既定 configs/assets.yaml）")
    b.add_argument("--no-video", action="store_true", help="MP4 を作らず音声と字幕だけ出す")
    b.add_argument("--subtitles", help="字幕設定（既定 configs/subtitles.yaml）")
    b.add_argument("--user-dict", help="読み方辞書（既定 configs/user_dict.yaml）")
    b.add_argument("--sounds", help="効果音・BGM 設定（既定 configs/sounds.yaml）")
    b.set_defaults(func=cmd_build)

    m = sub.add_parser("make", help="ストーリーから動画まで一気に作る")
    m.add_argument("story", help="ストーリーの文章（.txt / .md）")
    m.add_argument("--out", help="出力フォルダ（既定 out/<ストーリーのファイル名>）")
    m.add_argument("--until", choices=["table", "check", "preview", "final"], default="final",
                   help="ここまでで止める: table=カット表 / check=構図の確認画像 / preview=低画質の動画 / final=本番")
    m.add_argument("--redo", choices=["table", "memo"], help="作り直す: table=カット表から全部 / memo=演出だけ")
    m.add_argument("--redo-cuts", metavar="3,5", help="このカットの演出だけ作り直す")
    m.add_argument("--bgm", help="BGM を変える（sounds.yaml の曲名か、音声ファイル）")
    m.add_argument("--no-bgm", action="store_true", help="BGM を付けない")
    m.add_argument("--assets", help="見た目の割り当て（既定 configs/assets.yaml）")
    m.set_defaults(func=cmd_make)

    g = sub.add_parser("stage", help="AI に新しい舞台を作らせる / 舞台の見本画像を描く")
    g.add_argument("name", help="舞台の名前（半角英数字。assets/stages/<名前>.yaml になる）")
    g.add_argument("request", nargs="?", help="どんな場所か。省略すると、今あるファイルの見本画像だけを描く")
    g.add_argument("--assets", help="見た目の割り当て（既定 configs/assets.yaml）")
    g.set_defaults(func=cmd_stage)

    v = sub.add_parser("voices", help="配役の確認")
    v.set_defaults(func=cmd_voices)

    s = sub.add_parser("stills", help="大通りの静止画を作る（画風の確認）")
    s.add_argument("--out", default="out/stage2", help="出力フォルダ")
    s.add_argument("--preview", action="store_true", help="低解像度で素早く作る")
    s.add_argument("--only", nargs="*", help="作るものだけ指定: 1_wide 2_medium 3_closeup 4_principal 5_cast")
    s.add_argument("--assets", help="見た目の割り当て（既定 configs/assets.yaml）")
    s.set_defaults(func=cmd_stills)

    for p in (b, v, m, g):
        p.add_argument("--config", help="全体設定（既定 configs/config.yaml）")
        p.add_argument("--cast", help="配役（既定 configs/cast.yaml）")
        p.add_argument("--mock-voice", action="store_true", help="VOICEVOX を使わず仮音声にする")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_arg_parser().parse_args(argv)
    try:
        return args.func(args)
    except (VoicevoxError, FileNotFoundError, ValueError, RuntimeError) as exc:
        setup_logger().error(str(exc))
        return 1
