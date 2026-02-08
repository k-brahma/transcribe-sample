# transcribe-sample

AWS Transcribe を使って MP3 ファイルを文字起こしし、SRT (字幕) と CSV を生成するサンプルスクリプト。

## 処理フロー

```
data/mysample.mp3
    │
    ▼  S3 アップロード
s3://bucket/transcribe-input/YYYYMMDD_HHMMSS_mysample.mp3
    │
    ▼  AWS Transcribe (自動文字起こし + SRT 生成)
s3://bucket/transcripts/sample_mysample_YYYYMMDD_HHMMSS.srt
    │
    ▼  ダウンロード & パース & CSV 変換
results/mysample.srt   ← 字幕ファイル
results/mysample.csv   ← ID, 開始時刻, 終了時刻, テキスト
    │
    ▼  S3 一時ファイル & ジョブ クリーンアップ
```

## ディレクトリ構成

```
transcribe-sample/
├── README.md
├── .env.example        # 環境変数テンプレート
├── .env                # 実際の認証情報 (git管理外)
├── .gitignore
├── requirements.txt
├── transcribe.py       # メインスクリプト
├── data/
│   └── mysample.mp3    # 入力 MP3 ファイル (自分で配置)
└── results/            # 生成物の出力先 (git管理外)
    ├── mysample.srt
    └── mysample.csv
```

## セットアップ

### 1. Python 依存パッケージのインストール

```bash
pip install -r requirements.txt
```

### 2. AWS 設定

`.env.example` を参考に `.env` を編集する。

| 変数名 | 説明 | 例 |
|--------|------|-----|
| `AWS_ACCESS_KEY_ID` | IAM アクセスキー | `AKIA...` |
| `AWS_SECRET_ACCESS_KEY` | IAM シークレットキー | `wJal...` |
| `AWS_REGION_NAME` | AWS リージョン | `ap-northeast-1` |
| `AWS_TRANSCRIBE_OUTPUT_BUCKET` | Transcribe 出力用 S3 バケット名 | `my-transcribe-bucket` |
| `TRANSCRIBE_LANGUAGE_CODE` | 言語コード | `ja-JP` (デフォルト) |
| `TRANSCRIBE_MAX_WAIT_TIME` | ジョブ最大待機時間 (秒) | `3600` (デフォルト) |

> S3 バケットは事前に作成しておくこと。Transcribe が結果を書き込むため、バケットポリシーで `transcribe.amazonaws.com` の PutObject を許可する必要がある。

### 3. MP3 ファイルの配置

```bash
cp /path/to/your/audio.mp3 data/mysample.mp3
```

## 実行

```bash
python transcribe.py
```

実行すると以下が `results/` に生成される。

- **`mysample.srt`** - SRT 形式の字幕ファイル
- **`mysample.csv`** - CSV (ID, 開始時刻, 終了時刻, テキスト)

### CSV 出力例

```csv
ID,開始時刻,終了時刻,テキスト
1,00:00:00,00:00:03,それでは始めましょう
2,00:00:03,00:00:07,今日のテーマは AWS Transcribe です
3,00:00:07,00:00:12,音声からテキストを自動生成する機能を紹介します
```

## 対応言語

`TRANSCRIBE_LANGUAGE_CODE` を変更することで日本語以外にも対応可能。

| コード | 言語 |
|--------|------|
| `ja-JP` | 日本語 |
| `en-US` | 英語 (US) |
| `zh-CN` | 中国語 (簡体字) |
| `ko-KR` | 韓国語 |

全対応言語: https://docs.aws.amazon.com/transcribe/latest/dg/supported-languages.html
