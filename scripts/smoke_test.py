#!/usr/bin/env python3
"""
smoke_test.py - end-to-end test against the REAL deployed system.

Unit tests prove the code works; this proves the *cloud wiring* works:
bucket -> event -> Lambda -> DynamoDB -> processed bucket.

It uploads three files and waits for each to land in the right folder:
  1. a normal text file             -> expected in clean/
  2. a program pretending to be PDF -> expected in quarantine/
  3. a copy of file 1 (new name)    -> expected in duplicates/

Usage:
  python scripts/smoke_test.py --incoming <incoming bucket> --processed <processed bucket>
(The pipeline gets the bucket names from `terraform output`.)
"""

import argparse
import json
import sys
import uuid

import boto3
from botocore.exceptions import WaiterError


def wait_for(s3, bucket: str, key: str, timeout_s: int) -> bool:
    """Poll until the object exists (or give up after timeout_s seconds)."""
    waiter = s3.get_waiter("object_exists")
    try:
        waiter.wait(Bucket=bucket, Key=key, WaiterConfig={"Delay": 3, "MaxAttempts": timeout_s // 3})
        return True
    except WaiterError:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="UploadGuard end-to-end smoke test")
    parser.add_argument("--incoming", required=True, help="incoming bucket name")
    parser.add_argument("--processed", required=True, help="processed bucket name")
    parser.add_argument("--timeout", type=int, default=90, help="seconds to wait per file")
    args = parser.parse_args()

    s3 = boto3.client("s3")
    run_id = uuid.uuid4().hex[:8]  # unique per run, so old runs never count as duplicates
    clean_text = f"UploadGuard smoke test {run_id}\n".encode()

    cases = [
        (f"smoke-{run_id}/hello.txt", clean_text, "clean"),
        (f"smoke-{run_id}/invoice.pdf", b"MZ\x90\x00 smoke test " + run_id.encode(), "quarantine"),
        (f"smoke-{run_id}/hello-copy.txt", clean_text, "duplicates"),
    ]

    print(f"Smoke test run {run_id}")
    print(f"{'FILE':<34} {'EXPECTED':<12} {'RESULT'}")
    failures = 0

    # Upload one at a time: the duplicate must arrive AFTER the original.
    for key, body, expected_folder in cases:
        s3.put_object(Bucket=args.incoming, Key=key, Body=body)
        landed = wait_for(s3, args.processed, f"{expected_folder}/{key}", args.timeout)

        if landed:
            report = json.loads(
                s3.get_object(Bucket=args.processed, Key=f"reports/{key}.json")["Body"].read()
            )
            reasons = "; ".join(report["reasons"]) or "passed all checks"
            print(f"{key:<34} {expected_folder:<12} PASS  ({reasons})")
        else:
            failures += 1
            print(f"{key:<34} {expected_folder:<12} FAIL  (not found after {args.timeout}s)")

    print("-" * 70)
    if failures:
        print(f"{failures} check(s) failed. Look at the Lambda logs in CloudWatch.")
        return 1
    print("All end-to-end checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
