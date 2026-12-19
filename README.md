# shortgen

カット表（Markdown）から縦型ショート動画を作るツール。3D 映像・VOICEVOX の声・大テロップ・BGM・効果音が入った MP4 を出す。

## 準備
- Python 3.12、ffmpeg、VOICEVOX（アプリを起動しておく）
- `pip install -r requirements.txt`

- ストーリーから作るときは、Gemini の API キーを環境変数 `GEMINI_API_KEY` に入れる

## ストーリーから動画まで一気に作る
```powershell
$env:PYTHONPATH = "src"
python -m shortgen make samples/story_umbrella.md                  # 完成まで（out/story_umbrella/final.mp4）
python -m shortgen make samples/story_umbrella.md --until preview  # 低解像度で先に見る
python -m shortgen make samples/story_umbrella.md --until check    # 全カットの静止画一覧 check.png まで
python -m shortgen make samples/story_umbrella.md --until table    # カット表だけ
```
1. AI がカット表（`cuttable.md`）を書く → 2. 声を作って時間を決める → 3. AI が演出メモ（`memo.yaml`）を書き、プログラムが位置とカメラを計算（`plan.yaml`）→ 4. 見切れ・隠れを検査し、悪いカットは撮り方を変えて自動でやり直す → 5. 動画

- 時間の目安（この PC）: 1分の動画で、構図の確認まで約3〜5分、低画質の描画が約7分、本番の描画が約26分
- 途中の3つのファイルは手で直せる。同じコマンドをもう一度実行すると、直した所だけ作り直す
- AI にやり直させる: `--redo table`（カット表から）、`--redo memo`（全カットの演出）、`--redo-cuts 3,7`（そのカットの演出だけ）
- 新しい舞台を作る: `python -m shortgen stage classroom "放課後の教室"`
- **スキン・声・舞台などの替え方は [docs/差し替え手順書.md](docs/差し替え手順書.md)**

## カット表から作る（PowerShell、このフォルダで）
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

## 3D 映像つきで作る（段階3〜）

```
python -m shortgen build samples/appendix_a_cuttable.md --plan samples/appendix_a_plan.yaml --cuts 1-4 --preview --out out/stage3/preview
python -m shortgen build samples/appendix_a_cuttable.md --plan samples/appendix_a_plan.yaml --cuts 1-4 --out out/stage3
```

- **演出プラン**（`samples/appendix_a_plan.yaml`）: カットごとに、出演者・動き・カメラ・効果・効果音を書く。時刻は `sub1.2`（2番目の字幕の3番目の塊が出る瞬間）のように声を基準に書けるので、声を変えてもずれない
- 変更していないカットは描き直さない（`out/…/clips/` に保存）
- `contact_sheet.png` に各カットの始め・中央・終わり、`camera_check.json` に見切れ・遮りの検査結果が出る
- 効果音は `tools/make_sfx.py` で合成している。差し替えるときは `assets/sfx/` の同名ファイルを置き換える

## 全編を作る（段階4）

```
python -m shortgen build samples/appendix_a_cuttable.md --plan samples/appendix_a_plan.yaml --out out/stage4/final
python -m shortgen build samples/appendix_a_cuttable.md --plan samples/appendix_a_plan.yaml --cuts 13-15 --check 0,0.5,1 --out out/check
```

- 2行目は、動画にせず指定した位置のコマだけを描いて `check.png` に並べる（構図を直すときの確認用。すぐ終わる）
- 舞台は `town`（大通り）、`alley`（路地のリング）、`dome_front`（ドーム前）、`homes`（豪邸とボロ家）、`stadium`、`arena`（闘技場）。プランの `set:` で選ぶ。省略時は場所 A→town、B→stadium、C→arena
- 人垣は `groups`、ロボ同士の試合は `duels`、命中は `hits`、破損は `breaks` に書く。`hits` に1行書くと、殴る動き・火花・揺れ・効果音が同じコマにそろう

## BGM

- 既定の曲は `configs/sounds.yaml` の `bgm`（`assets/In this town (261218.1649).wav`）。声が出ている間は自動で音量が下がる
- 別の曲は `--bgm ファイル名`、付けないときは `--no-bgm`
- 曲のファイルは大きいので git に入れていない。別の PC で使うときは `assets/` に手でコピーする
