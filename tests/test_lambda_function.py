"""
Integration-style tests for lambda_function.py.

moto creates FAKE S3 buckets and a FAKE DynamoDB table in memory, so we can
run the real handler code end to end (upload -> validate -> move -> report)
without an AWS account or any cost.
"""

import json

import boto3
import pytest
from moto import mock_aws

import lambda_function

INCOMING = "test-incoming"
PROCESSED = "test-processed"
TABLE = "test-file-hashes"


@pytest.fixture
def aws(monkeypatch):
    """Create fake buckets + table, and point the function at them."""
    monkeypatch.setenv("PROCESSED_BUCKET", PROCESSED)
    monkeypatch.setenv("HASH_TABLE", TABLE)
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "1024")

    with mock_aws():
        s3 = boto3.client("s3")
        for name in (INCOMING, PROCESSED):
            s3.create_bucket(
                Bucket=name,
                CreateBucketConfiguration={"LocationConstraint": "us-west-2"},
            )
        boto3.client("dynamodb").create_table(
            TableName=TABLE,
            KeySchema=[{"AttributeName": "sha256", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "sha256", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        yield s3


def upload_and_trigger(s3, key: str, data: bytes) -> dict:
    """Put a file in the incoming bucket and call the handler like S3 would."""
    s3.put_object(Bucket=INCOMING, Key=key, Body=data)
    event = {
        "Records": [
            {"s3": {"bucket": {"name": INCOMING}, "object": {"key": key, "size": len(data)}}}
        ]
    }
    return lambda_function.lambda_handler(event, context=None)


def keys_in(s3, bucket: str) -> set[str]:
    resp = s3.list_objects_v2(Bucket=bucket)
    return {obj["Key"] for obj in resp.get("Contents", [])}


def read_report(s3, key: str) -> dict:
    body = s3.get_object(Bucket=PROCESSED, Key=f"reports/{key}.json")["Body"].read()
    return json.loads(body)


def test_clean_file_is_moved_and_reported(aws):
    out = upload_and_trigger(aws, "hello.txt", b"hello cloud\n")

    assert out["summary"]["clean"] == 1
    assert "clean/hello.txt" in keys_in(aws, PROCESSED)
    assert keys_in(aws, INCOMING) == set()  # original removed
    report = read_report(aws, "hello.txt")
    assert report["status"] == "clean"
    assert report["destination"] == "clean/hello.txt"


def test_clean_file_hash_is_saved_in_dynamodb(aws):
    upload_and_trigger(aws, "hello.txt", b"hello cloud\n")
    report = read_report(aws, "hello.txt")

    item = boto3.resource("dynamodb").Table(TABLE).get_item(Key={"sha256": report["sha256"]})["Item"]
    assert item["original_key"] == "hello.txt"


def test_spoofed_pdf_goes_to_quarantine(aws):
    upload_and_trigger(aws, "invoice.pdf", b"MZ\x90\x00 not a pdf")

    assert "quarantine/invoice.pdf" in keys_in(aws, PROCESSED)
    report = read_report(aws, "invoice.pdf")
    assert report["status"] == "quarantine"
    assert any("Windows executable" in r for r in report["reasons"])


def test_same_content_twice_is_a_duplicate(aws):
    upload_and_trigger(aws, "first.txt", b"same bytes")
    out = upload_and_trigger(aws, "second.txt", b"same bytes")

    assert out["summary"]["duplicate"] == 1
    assert "duplicates/second.txt" in keys_in(aws, PROCESSED)
    assert "first.txt" in read_report(aws, "second.txt")["reasons"][0]


def test_retry_of_same_file_is_not_a_duplicate(aws):
    """If Lambda retries, the same key + same content must not flag itself."""
    upload_and_trigger(aws, "retry.txt", b"retry me")
    out = upload_and_trigger(aws, "retry.txt", b"retry me")
    assert out["summary"]["clean"] == 1


def test_oversize_file_quarantined_without_download(aws):
    big = b"a" * 2048  # over the 1024-byte test limit
    upload_and_trigger(aws, "big.txt", big)
    report = read_report(aws, "big.txt")
    assert report["status"] == "quarantine"
    assert report["sha256"] is None


def test_folder_and_spaces_in_key(aws):
    """S3 sends 'my report.txt' as 'my+report.txt' in events - we must decode it."""
    aws.put_object(Bucket=INCOMING, Key="team a/my report.txt", Body=b"hi")
    event = {"Records": [{"s3": {"bucket": {"name": INCOMING},
                                 "object": {"key": "team+a/my+report.txt", "size": 2}}}]}
    lambda_function.lambda_handler(event, context=None)
    assert "clean/team a/my report.txt" in keys_in(aws, PROCESSED)
