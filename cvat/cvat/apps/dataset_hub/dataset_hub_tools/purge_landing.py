"""T4 — dọn landing.

Trên S3 thật đây là một Lifecycle Rule cấu hình sẵn trên bucket, không phải
job — xem `infra/viettel/apply_lifecycle.py`. Script này chỉ tồn tại để kiểm
tra thủ công quy tắc đó có đúng hay không (`--older-than-days` nhỏ hơn để mô
phỏng thời gian trôi qua) và như một đường dự phòng nếu chạy trên một object
store chưa hỗ trợ lifecycle.
"""

import argparse
import json
import os
import time

import boto3
from botocore.config import Config


def positive_integer(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError(f"value must be positive: value={value!r}")
    return parsed


def parse_arguments() -> argparse.Namespace:
    key_prefix = os.environ.get("S3_KEY_PREFIX", "")
    raw_prefix = f"{key_prefix.strip('/') + '/' if key_prefix else ''}raw/landing/"
    parser = argparse.ArgumentParser(description="Delete aged objects from the landing prefix")
    parser.add_argument("--endpoint", default=os.environ.get("S3_PUBLIC_ENDPOINT", ""))
    parser.add_argument("--bucket", default=os.environ.get("S3_BUCKET", "vtsai-datalake"))
    parser.add_argument("--prefix", default=raw_prefix)
    parser.add_argument("--older-than-days", type=positive_integer, default=30)
    parser.add_argument("--access-key", default=os.environ.get("S3_ACCESS_KEY_ID", ""))
    parser.add_argument("--secret-key", default=os.environ.get("S3_SECRET_ACCESS_KEY", ""))
    parser.add_argument("--region", default=os.environ.get("S3_REGION", "us-east-1"))
    parser.add_argument("--addressing-style", default="path", choices=["path", "virtual", "auto"])
    parser.add_argument("--apply", action="store_true", help="delete for real; default is a dry run")
    return parser.parse_args()


def main() -> None:
    arguments = parse_arguments()
    client = boto3.client(
        "s3",
        endpoint_url=arguments.endpoint or None,
        aws_access_key_id=arguments.access_key or None,
        aws_secret_access_key=arguments.secret_key or None,
        region_name=arguments.region,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": arguments.addressing_style, "payload_signing_enabled": False},
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )
    cutoff = time.time() - arguments.older_than_days * 86400
    scanned = 0
    matched: list[str] = []
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=arguments.bucket, Prefix=arguments.prefix):
        for entry in page.get("Contents", []):
            scanned += 1
            if entry["LastModified"].timestamp() < cutoff:
                matched.append(str(entry["Key"]))

    deleted = 0
    if arguments.apply:
        for offset in range(0, len(matched), 1000):
            chunk = matched[offset : offset + 1000]
            client.delete_objects(
                Bucket=arguments.bucket,
                Delete={"Objects": [{"Key": key} for key in chunk], "Quiet": True},
            )
            deleted += len(chunk)

    print(
        json.dumps(
            {
                "bucket": arguments.bucket,
                "prefix": arguments.prefix,
                "older_than_days": arguments.older_than_days,
                "scanned": scanned,
                "matched": len(matched),
                "deleted": deleted,
                "dry_run": not arguments.apply,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
