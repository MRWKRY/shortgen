# shortgen

カット表（Markdown）から縦型ショート動画を作るツール。現在は段階1（黒画面＋大テロップ＋実音声）。

## 準備
- Python 3.12、ffmpeg、VOICEVOX（アプリを起動しておく）
- `pip install -r requirements.txt`

## 使い方（PowerShell、このフォルダで）
```powershell
$env:PYTHONPATH = "src"
python -m shortgen voices                                                  # 配役の確認
python -m shortgen build samples/appendix_a_cuttable.md --out out/stage1   # 動画を作る
python -m unittest discover -s tests -t .                                  # テスト
```
`--preview` で低解像度、`--mock-voice` で VOICEVOX なしの仮音声になる。

## 出力
`final.mp4`（動画）、`final.srt`（投稿用字幕）、`credits.txt`（概要欄用）、`report.md`（長さ・話者・字幕の一覧）、
`subtitle_sheet.png`（全テロップの一覧画像）、`scene_spec.json`（工程間で受け渡すデータ）

## 調整する場所
| 変えたいもの | ファイル |
|---|---|
| 字幕の大きさ・位置・動き・色 | `configs/subtitles.yaml` |
| 声の配役・話速 | `configs/cast.yaml` |
| 読み間違い | `configs/user_dict.yaml` |
| 余白・全体の長さの決め方 | `configs/config.yaml` |

## 大通りの静止画（段階2: 画風の確認）

```
python -m shortgen stills --preview   # 540x960 で素早く
python -m shortgen stills             # 1080x1920 の本番品質（out/stage2/）
```

- 役とスキンの対応は `configs/assets.yaml`。`assets/skins/` に `.vrm` か 64x64 の `.png` を置いてファイル名を書く
- Blender は自動検出。見つからないときは `assets.yaml` の `blender.executable` に場所を書く
- 口パク: VRM の口モーフ（`Fcl_MTH_A` など）を VOICEVOX のモーラに合わせて動かす。口の無いスキンは、話す間うなずく。確認は `python tools/lipsync_check.py`（`out/lipsync/final.mp4`）
- 校長のスキンは `tools/draw_principal.py` で描いている（色や模様を直して実行し直せる）
- `configs/assets.yaml` に書いた登場人物は、カット表を作る AI へのプロンプト（`prompts/story_to_cuttable.md`）にも自動で入る
