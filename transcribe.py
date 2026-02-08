"""
AWS Transcribe サンプル

MP3ファイルを読み込み、AWS Transcribeで文字起こしを行い、
SRTファイルとCSVファイルを生成する。
"""

import os
import sys
import csv
import json
import time
import logging
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Tuple

import boto3
from botocore.exceptions import ClientError
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# AWS クライアント初期化
# ---------------------------------------------------------------------------

def create_clients() -> Tuple[boto3.client, boto3.client, str]:
    """S3 / Transcribe クライアントとバケット名を返す。"""
    region = os.getenv("AWS_REGION_NAME", "ap-northeast-1")
    bucket = os.getenv("AWS_TRANSCRIBE_OUTPUT_BUCKET")
    if not bucket:
        sys.exit("ERROR: AWS_TRANSCRIBE_OUTPUT_BUCKET が .env に設定されていません")

    kwargs = dict(
        region_name=region,
        aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY"),
    )
    s3 = boto3.client("s3", **kwargs)
    transcribe = boto3.client("transcribe", **kwargs)
    return s3, transcribe, bucket


# ---------------------------------------------------------------------------
# S3 アップロード
# ---------------------------------------------------------------------------

def upload_to_s3(s3, bucket: str, local_path: str) -> str:
    """MP3 を S3 にアップロードし、S3 URI を返す。"""
    filename = Path(local_path).name
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    key = f"transcribe-input/{ts}_{filename}"

    logger.info("S3 アップロード中: %s -> s3://%s/%s", local_path, bucket, key)
    s3.upload_file(local_path, bucket, key)
    uri = f"s3://{bucket}/{key}"
    logger.info("アップロード完了: %s", uri)
    return uri


# ---------------------------------------------------------------------------
# Transcribe ジョブ
# ---------------------------------------------------------------------------

def run_transcribe(transcribe, bucket: str, s3_uri: str, job_name: str) -> None:
    """Transcribe ジョブを開始し完了まで待機する。"""
    lang = os.getenv("TRANSCRIBE_LANGUAGE_CODE", "ja-JP")
    max_wait = int(os.getenv("TRANSCRIBE_MAX_WAIT_TIME", "3600"))

    logger.info("Transcribe ジョブ開始: %s (lang=%s)", job_name, lang)

    try:
        transcribe.start_transcription_job(
            TranscriptionJobName=job_name,
            Media={"MediaFileUri": s3_uri},
            MediaFormat="mp3",
            LanguageCode=lang,
            OutputBucketName=bucket,
            OutputKey=f"transcripts/{job_name}.json",
            Settings={"ShowSpeakerLabels": True, "MaxSpeakerLabels": 10},
            Subtitles={"Formats": ["srt"]},
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConflictException":
            transcribe.delete_transcription_job(TranscriptionJobName=job_name)
            time.sleep(2)
            return run_transcribe(transcribe, bucket, s3_uri, job_name)
        raise

    # ポーリング
    start = time.time()
    while time.time() - start < max_wait:
        resp = transcribe.get_transcription_job(TranscriptionJobName=job_name)
        status = resp["TranscriptionJob"]["TranscriptionJobStatus"]
        if status == "COMPLETED":
            logger.info("Transcribe 完了")
            return
        if status == "FAILED":
            reason = resp["TranscriptionJob"].get("FailureReason", "不明")
            raise RuntimeError(f"Transcribe 失敗: {reason}")
        logger.info("  status=%s  (%.0f秒経過)", status, time.time() - start)
        time.sleep(10)

    raise TimeoutError(f"Transcribe タイムアウト ({max_wait}秒)")


# ---------------------------------------------------------------------------
# SRT 取得・保存
# ---------------------------------------------------------------------------

def fetch_srt(s3, bucket: str, job_name: str) -> str:
    """S3 から SRT テキストを取得する。"""
    key = f"transcripts/{job_name}.srt"
    resp = s3.get_object(Bucket=bucket, Key=key)
    return resp["Body"].read().decode("utf-8")


def save_srt(srt_text: str, output_path: str) -> None:
    """SRT テキストをファイルに保存。"""
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(srt_text)
    logger.info("SRT 保存: %s", output_path)


# ---------------------------------------------------------------------------
# SRT パース → CSV 変換
# ---------------------------------------------------------------------------

def parse_srt(srt_text: str) -> List[Dict]:
    """
    SRT テキストをパースし、セグメントのリストを返す。

    Returns:
        [{"id": "1", "start": "00:00:00,000", "end": "00:00:03,500", "text": "..."}]
    """
    segments = []
    blocks = srt_text.strip().split("\n\n")
    for block in blocks:
        lines = block.strip().splitlines()
        if len(lines) < 3:
            continue
        seg_id = lines[0].strip()
        time_line = lines[1].strip()
        text = " ".join(line.strip() for line in lines[2:])

        parts = time_line.split(" --> ")
        if len(parts) != 2:
            continue

        segments.append({
            "id": seg_id,
            "start": parts[0].strip(),
            "end": parts[1].strip(),
            "text": text,
        })
    return segments


def srt_time_to_hhmmss(srt_time: str) -> str:
    """'00:01:23,456' -> '00:01:23'"""
    return srt_time.split(",")[0]


def save_csv(segments: List[Dict], output_path: str) -> None:
    """セグメントを CSV に保存する。"""
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["ID", "開始時刻", "終了時刻", "テキスト"])
        for seg in segments:
            writer.writerow([
                seg["id"],
                srt_time_to_hhmmss(seg["start"]),
                srt_time_to_hhmmss(seg["end"]),
                seg["text"],
            ])
    logger.info("CSV 保存: %s (%d 行)", output_path, len(segments))


# ---------------------------------------------------------------------------
# クリーンアップ
# ---------------------------------------------------------------------------

def cleanup(s3, transcribe, bucket: str, job_name: str, s3_uri: str) -> None:
    """S3 一時ファイルと Transcribe ジョブを削除。"""
    for action, fn in [
        ("Transcribe ジョブ削除", lambda: transcribe.delete_transcription_job(TranscriptionJobName=job_name)),
        ("S3 入力削除", lambda: s3.delete_object(Bucket=bucket, Key=s3_uri.split("/", 3)[-1]) if s3_uri else None),
        ("S3 JSON 削除", lambda: s3.delete_object(Bucket=bucket, Key=f"transcripts/{job_name}.json")),
        ("S3 SRT 削除", lambda: s3.delete_object(Bucket=bucket, Key=f"transcripts/{job_name}.srt")),
    ]:
        try:
            fn()
        except Exception:
            pass
    logger.info("クリーンアップ完了")


# ---------------------------------------------------------------------------
# メイン
# ---------------------------------------------------------------------------

def main():
    mp3_path = Path(__file__).parent / "data" / "mysample.mp3"
    if not mp3_path.exists():
        sys.exit(f"ERROR: MP3 ファイルが見つかりません: {mp3_path}")

    stem = mp3_path.stem
    results_dir = Path(__file__).parent / "results"
    srt_path = results_dir / f"{stem}.srt"
    csv_path = results_dir / f"{stem}.csv"

    # AWS クライアント初期化
    s3, transcribe, bucket = create_clients()

    # ジョブ名生成
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    job_name = f"sample_{stem}_{ts}"

    s3_uri = None
    try:
        # 1. S3 アップロード
        s3_uri = upload_to_s3(s3, bucket, str(mp3_path))

        # 2. Transcribe 実行
        run_transcribe(transcribe, bucket, s3_uri, job_name)

        # 3. SRT 取得・保存
        srt_text = fetch_srt(s3, bucket, job_name)
        save_srt(srt_text, str(srt_path))

        # 4. SRT → CSV 変換
        segments = parse_srt(srt_text)
        save_csv(segments, str(csv_path))

        logger.info("=== 完了 ===")
        logger.info("  SRT: %s", srt_path)
        logger.info("  CSV: %s", csv_path)

    except Exception as e:
        logger.error("エラー: %s", e)
        raise
    finally:
        cleanup(s3, transcribe, bucket, job_name, s3_uri)


if __name__ == "__main__":
    main()
