"""Bật Lifecycle Rule cho landing/ và quarantine/ trên bucket Viettel Cloud dùng chung.

`vtsai-datalake` không phải bucket riêng của Dataset Hub — nó có prefix của hệ
khác (`backups/`, `coder-backup/`, `loki/`). PutBucketLifecycleConfiguration
GHI ĐÈ TOÀN BỘ danh sách rule của bucket, không phải thêm-vào — chạy thẳng với
chỉ rule của mình sẽ XOÁ MẤT rule của hệ khác nếu họ đã có. Script này luôn
GET trước, chỉ thay/thêm đúng các rule của Dataset Hub (nhận diện bằng `ID`
theo prefix `dataset-hub-`), giữ nguyên mọi rule khác.

Rule thứ ba dọn MULTIPART DỞ DANG. Loại rác này không hiện trong ListObjects
nên không ai thấy để dọn tay, mà vẫn tính tiền — xem chú thích tại chỗ khai
báo rule.

quarantine/ giữ ngắn hơn landing/ có chủ đích: nó là byte đã XÁC NHẬN không
dùng được (không phải ảnh hợp lệ, link chết...) — không phải dữ liệu có thể
còn cần, chỉ giữ đủ lâu để điều tra khi cần rồi dọn, tránh phình theo mỗi lần
người dùng thử một link sai (xem storage_api/ingest.py::report_source_outcomes
và NiFi "Write quarantined items to raw bucket").

Không chạy tự động trong `make up` — đây là thao tác trên hạ tầng dùng chung,
chạy tay một lần và xem lại output trước khi `--apply`.
"""

import argparse
import json
import os
from dataclasses import dataclass

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError


@dataclass(frozen=True)
class LifecycleRuleSpec:
    rule_id: str
    prefix: str
    # None = rule này KHÔNG xoá object, chỉ dọn multipart dở dang.
    expire_days: int | None
    abort_multipart_days: int | None = None


def parse_arguments() -> argparse.Namespace:
    key_prefix = os.environ.get("S3_KEY_PREFIX", "")
    raw_root = f"{key_prefix.strip('/') + '/' if key_prefix else ''}raw/"
    parser = argparse.ArgumentParser(
        description="Apply (GET-merge-PUT) the Dataset Hub landing + quarantine lifecycle rules"
    )
    parser.add_argument("--endpoint", default=os.environ.get("S3_PUBLIC_ENDPOINT", ""))
    parser.add_argument("--bucket", default=os.environ.get("S3_BUCKET", "vtsai-datalake"))
    parser.add_argument("--landing-prefix", default=f"{raw_root}landing/")
    parser.add_argument("--landing-expire-days", type=int, default=30)
    parser.add_argument("--quarantine-prefix", default=f"{raw_root}quarantine/")
    parser.add_argument("--quarantine-expire-days", type=int, default=7)
    parser.add_argument("--raw-prefix", default=raw_root)
    parser.add_argument("--abort-multipart-days", type=int, default=7)
    parser.add_argument("--access-key", default=os.environ.get("S3_ACCESS_KEY_ID", ""))
    parser.add_argument("--secret-key", default=os.environ.get("S3_SECRET_ACCESS_KEY", ""))
    parser.add_argument("--region", default=os.environ.get("S3_REGION", "us-east-1"))
    parser.add_argument("--addressing-style", default="path", choices=["path", "virtual", "auto"])
    parser.add_argument("--apply", action="store_true", help="write for real; default is a dry run")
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
        ),
    )

    specs = [
        LifecycleRuleSpec(
            "dataset-hub-landing-expiry", arguments.landing_prefix, arguments.landing_expire_days
        ),
        LifecycleRuleSpec(
            "dataset-hub-quarantine-expiry",
            arguments.quarantine_prefix,
            arguments.quarantine_expire_days,
        ),
        # Multipart dở dang KHÔNG hiện trong ListObjects — không ai nhìn thấy
        # để dọn tay, nhưng vẫn tính tiền lưu trữ đầy đủ. Với đường ingest file
        # lớn (storage_api/large_file.py) mỗi lượt tải là một multipart hàng
        # chục GB, nên một process bị giết giữa chừng là để lại rác vô hình.
        #
        # Đã xảy ra thật: lượt kéo 68 GB bị treo rồi phải restart container để
        # nạp bản vá, để lại 94 phần (~5,9 GB) phải tìm bằng
        # list_multipart_uploads() rồi huỷ tay. abort_multipart trong
        # `except BaseException` không cứu được vì process không chạy nữa.
        #
        # 7 ngày: dài hơn mọi lượt tải hợp lệ (lượt chậm nhất đo được ~8 giờ)
        # nên không bao giờ cắt ngang việc đang chạy, đủ ngắn để rác không nằm
        # lâu. Áp cho cả raw_root chứ không riêng landing/ — mọi multipart của
        # Dataset Hub đều nằm dưới đó.
        LifecycleRuleSpec(
            "dataset-hub-abort-incomplete-multipart",
            arguments.raw_prefix,
            None,
            abort_multipart_days=arguments.abort_multipart_days,
        ),
    ]
    our_ids = {spec.rule_id for spec in specs}

    try:
        existing = client.get_bucket_lifecycle_configuration(Bucket=arguments.bucket)
        other_rules = [rule for rule in existing.get("Rules", []) if rule.get("ID") not in our_ids]
    except ClientError as error:
        if error.response["Error"]["Code"] != "NoSuchLifecycleConfiguration":
            raise
        other_rules = []

    our_rules = []
    for spec in specs:
        rule: dict = {
            "ID": spec.rule_id,
            "Filter": {"Prefix": spec.prefix},
            "Status": "Enabled",
        }
        if spec.expire_days is not None:
            rule["Expiration"] = {"Days": spec.expire_days}
        if spec.abort_multipart_days is not None:
            rule["AbortIncompleteMultipartUpload"] = {
                "DaysAfterInitiation": spec.abort_multipart_days
            }
        our_rules.append(rule)
    merged = [*other_rules, *our_rules]

    print(json.dumps({
        "bucket": arguments.bucket,
        "other_rules_preserved": [rule.get("ID") for rule in other_rules],
        "our_rules": our_rules,
        "dry_run": not arguments.apply,
    }, indent=2))

    if not arguments.apply:
        print("\nDry run — không ghi gì. Thêm --apply để áp dụng thật.")
        return

    client.put_bucket_lifecycle_configuration(
        Bucket=arguments.bucket, LifecycleConfiguration={"Rules": merged}
    )
    print("\nĐã áp dụng.")


if __name__ == "__main__":
    main()
