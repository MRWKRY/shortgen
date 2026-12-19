# shortgen

ストーリーから、マイクラ風の縦型ショート動画を自動生成するツール。

文章を1つ渡すと、カット割り・声・大きな字幕・3D 映像・カメラワーク・効果音までそろった縦型動画（1080×1920、30fps の MP4）を作ります。

![デモ](docs/images/demo.gif)

![場面の例](docs/images/scenes.png)

<sub>映っている人物は、同梱の仮スキンです。デモは絵コンテ（カット表）と演出を人が調整したもので、音声は入っていません。</sub>

## できること
- **ストーリー → 動画**を1コマンドで。AI（Gemini）がカット表と演出を考え、位置とカメラの計算はプログラムがします
- **声**：VOICEVOX で役ごとに違う声。セリフに合わせて口が動きます
- **字幕**：声に合わせて短い言葉が次々に切り替わる大テロップ
- **映像**：64×64 のスキン画像から人形を作り、ブロックの町・学校・闘技場・ロボットの中で演技させます
- **カメラ**：見切れや隠れを自動で検査し、悪いカットは撮り方を変えてやり直します
- 途中の結果（カット表・演出）は文章のファイルなので、手で直して、直した所だけ作り直せます

## 必要なもの

| | 用途 |
|---|---|
| Python 3.12 以上 | 本体 |
| [Blender](https://www.blender.org/) 5.1 | 3D 映像（アドオンは不要） |
| [ffmpeg](https://ffmpeg.org/) | 動画と音の合成 |
| [VOICEVOX](https://voicevox.hiroshiba.jp/) | 声。使うときはアプリを起動しておく |
| [Gemini API キー](https://aistudio.google.com/) | ストーリーからカット表と演出を作るとき、AI に舞台を作らせるとき（カット表から作るだけなら不要） |

Windows 11（GPU あり）で作って確かめています。ほかの OS では試していません。

## インストール（PowerShell）

```powershell
git clone https://github.com/MRWKRY/shortgen.git
cd shortgen
pip install -e .
$env:GEMINI_API_KEY = "自分のキー"
python -m shortgen voices        # VOICEVOX につながり、配役が出れば準備完了
```

- Blender と ffmpeg は自動で探します。見つからないときは、Blender は `configs/assets.yaml` の `blender.executable`、ffmpeg は環境変数 `FFMPEG_PATH` に場所を書いてください
- API キーはファイルに書かず、環境変数で渡してください。ストーリーの文章は Gemini API に送られます

## 使い方

```powershell
python -m shortgen make samples/story_umbrella.md --until check    # 全カットの静止画一覧まで
python -m shortgen make samples/story_umbrella.md --until preview  # 低画質の動画
python -m shortgen make samples/story_umbrella.md                  # 本番（out/story_umbrella/final.mp4）
```

1. AI がカット表を書く（`cuttable.md`）
2. 声を作り、時間を決める
3. AI が演出メモを書き（`memo.yaml`）、プログラムが位置とカメラを計算する（`plan.yaml`）
4. 見切れと隠れを検査し、悪いカットを直す（`check.png`）
5. 動画にする

3つのファイルは手で直せます。同じコマンドをもう一度実行すると、変えた所だけ作り直します。1分の動画で、本番の描画に約26分かかりました（作者の PC の場合）。

### カット表から作る（AI は使いません）

```powershell
python -m shortgen build samples/appendix_a_cuttable.md --plan samples/appendix_a_plan.yaml --preview --out out/robot
```

カット表の書き方は `samples/appendix_a_cuttable.md`、演出の書き方は `samples/appendix_a_plan.yaml` が見本です。

### 出力
`final.mp4`（動画）、`final.srt`（投稿用の字幕）、`credits.txt`（概要欄に書くクレジット）、`contact_sheet.png`（全カットの一覧）、`report.md`

## スキンは自分で用意してください
同梱しているのは、このプロジェクトで描いた仮スキンだけです。64×64 の `.png`（または `.vrm`）を `assets/skins/` に入れ、`configs/assets.yaml` にファイル名を書くと差し替わります。**他の人が作ったスキンを使うときは、作者の利用条件を確かめてください。**

スキン・声・舞台・字幕・曲の替え方：**[docs/差し替え手順書.md](docs/差し替え手順書.md)**

BGM も同梱していません。`--bgm 曲のファイル` で付けられます。

## 動画を公開するときの注意：VOICEVOX のクレジット
VOICEVOX の声を使った動画には、`VOICEVOX:青山龍星` のような**クレジット表記が必要**です。使った話者の分は `credits.txt` に書き出されるので、概要欄などに載せてください。利用条件は話者ごとに違います。公開前に [VOICEVOX の利用規約](https://voicevox.hiroshiba.jp/term/)と、使った話者の規約を確かめてください。

## テスト

```powershell
python -m unittest discover -s tests -t .
```

## ライセンス
- プログラムと、同梱の仮スキン・効果音・舞台：[MIT](LICENSE)
- フォント M PLUS 1p：SIL Open Font License 1.1（[全文](assets/fonts/licenses/MPLUS1p-OFL.txt)）

## このプロジェクトについて
開発には AI（[Claude Code](https://claude.com/claude-code)）を使いました。

Minecraft の公式製品ではなく、Mojang および Microsoft とは関係ありません。
