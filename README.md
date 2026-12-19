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
