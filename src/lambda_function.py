"""
lambda_function.py - the AWS Lambda entry point for UploadGuard.

How it runs:
  1. Someone uploads a file to the INCOMING bucket.
  2. S3 sends an "ObjectCreated" event to this Lambda function.
  3. For each file in the event we:
       a. download it (unless it is too big)
       b. run validator.validate_file()
       c. if it passed, check DynamoDB to see if we've seen the same SHA-256 before
       d. copy it to the PROCESSED bucket under clean/, quarantine/ or duplicates/
       e. write a JSON report to reports/ and delete the original from INCOMING
  4. Every decision is logged as one JSON line, which shows up in CloudWatch Logs.

Settings come from environment variables that Terraform sets on the function,
so nothing environment-specific (bucket names, table names) is hard-coded here.
"""

import json
import logging
import os
import urllib.parse
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError

import validator

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Where each status gets filed in the PROCESSED bucket.
FOLDERS = {
    validator.CLEAN: "clean",
    validator.QUARANTINE: "quarantine",
    validator.DUPLICATE: "duplicates",
}


def get_settings() -> dict:
    """Read configuration from environment variables (set by Terraform)."""
    return {
        "processed_bucket": os.environ["PROCESSED_BUCKET"],
        "hash_table": os.environ["HASH_TABLE"],
        "max_size_bytes": int(os.environ.get("MAX_FILE_SIZE_BYTES", str(10 * 1024 * 1024))),
    }


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def check_duplicate(table, result: dict, key: str) -> dict:
    """
    Record a clean file's hash in DynamoDB, or mark it as a duplicate.

    We use a *conditional write*: "only save this hash if it isn't there yet".
    DynamoDB does that check and the write in one step, so two uploads at the
    same moment can't both win.
    """
    try:
        table.put_item(
            Item={
                "sha256": result["sha256"],
                "original_key": key,
                "first_seen": now_utc(),
                "size_bytes": result["size_bytes"],
            },
            ConditionExpression="attribute_not_exists(sha256)",
        )
        return result  # first time we've seen this content -> stays clean
    except ClientError as err:
        if err.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise  # a real error (permissions, throttling...) - let Lambda retry

    # The hash already exists. Find out which file had it first.
    existing = table.get_item(Key={"sha256": result["sha256"]}).get("Item", {})
    original = existing.get("original_key", "unknown")

    if original == key:
        # Same file name AND same content: this is Lambda retrying our own
        # earlier attempt, not a real duplicate. Treat it as clean.
        return result

    result["status"] = validator.DUPLICATE
    result["reasons"] = [f"Same content as '{original}' (first seen {existing.get('first_seen', '?')})"]
    return result


def process_object(s3, table, settings: dict, bucket: str, key: str, size: int) -> dict:
    """Validate one uploaded object and file it in the processed bucket."""
    max_size = settings["max_size_bytes"]

    # Step a + b: validate (skip the download if the file is too big)
    if size > max_size:
        result = validator.oversize_result(key, size, max_size)
    else:
        body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
        result = validator.validate_file(key, body, max_size)

    # Step c: duplicate check, only for files that passed everything else
    if result["status"] == validator.CLEAN:
        result = check_duplicate(table, result, key)

    # Step d: copy to the right folder. Copy happens inside S3, so the file
    # doesn't travel through the function a second time.
    destination = f"{FOLDERS[result['status']]}/{key}"
    s3.copy_object(
        CopySource={"Bucket": bucket, "Key": key},
        Bucket=settings["processed_bucket"],
        Key=destination,
    )

    # Step e: write the report, then remove the original.
    # (Delete happens LAST so a failure earlier never loses the file.)
    result.update({"source_bucket": bucket, "destination": destination, "processed_at": now_utc()})
    s3.put_object(
        Bucket=settings["processed_bucket"],
        Key=f"reports/{key}.json",
        Body=json.dumps(result, indent=2).encode("utf-8"),
        ContentType="application/json",
    )
    s3.delete_object(Bucket=bucket, Key=key)

    # One JSON line per file = easy to search in CloudWatch Logs.
    logger.info(json.dumps({"event": "file_processed", **result}))
    return result


def lambda_handler(event, context):
    """Entry point. AWS calls this with an S3 event."""
    settings = get_settings()
    s3 = boto3.client("s3")
    table = boto3.resource("dynamodb").Table(settings["hash_table"])

    results = []
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        # S3 URL-encodes keys in events ("my file.txt" arrives as "my+file.txt")
        key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])
        size = int(record["s3"]["object"].get("size", 0))

        try:
            results.append(process_object(s3, table, settings, bucket, key, size))
        except ClientError as err:
            # Log clearly, then re-raise so Lambda's built-in retry kicks in.
            logger.error(json.dumps({
                "event": "processing_failed",
                "bucket": bucket,
                "key": key,
                "error_code": err.response["Error"]["Code"],
                "error": str(err),
            }))
            raise

    summary = {s: sum(1 for r in results if r["status"] == s) for s in FOLDERS}
    return {"processed": len(results), "summary": summary}
