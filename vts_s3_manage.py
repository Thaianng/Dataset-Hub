#!/usr/bin/env python3
"""
Viettel Cloud S3 — Object Manager
Bucket cố định: vtsai-datalake
"""

import boto3
import os
import sys
import argparse
from botocore.config import Config
from botocore.exceptions import ClientError, NoCredentialsError

# ─────────────────────────────────────────────
#  CẤU HÌNH
# ─────────────────────────────────────────────
ACCESS_KEY     = "<Access_Key>"
SECRET_KEY     = "<Secret_Access_Key>"
ENDPOINT       = "https://os-north-1.viettelcloud.vn"
BUCKET         = "vtsai-datalake"
ENCRYPTION_KEY = None   # Đặt chuỗi 32-byte nếu dùng SSE-C, ví dụ: "my-32-byte-secret-key-12345678"
# ─────────────────────────────────────────────


def _check_config():
    """Báo lỗi sớm nếu credentials chưa được điền."""
    placeholders = {"<Access_Key>", "<Secret_Access_Key>", "", None}
    if ACCESS_KEY in placeholders or SECRET_KEY in placeholders:
        print("❌ Chưa cấu hình credentials.")
        print("   Mở s3_manager.py và điền ACCESS_KEY / SECRET_KEY ở phần CẤU HÌNH.")
        sys.exit(1)


def get_client():
    _check_config()
    return boto3.client(
        "s3",
        aws_access_key_id=ACCESS_KEY,
        aws_secret_access_key=SECRET_KEY,
        endpoint_url=ENDPOINT,
        region_name="us-east-1",
        config=Config(
            signature_version="s3v4",
            s3={
                "payload_signing_enabled": False,
                "addressing_style": "path",
            },
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )


def sse_args():
    if ENCRYPTION_KEY:
        return {"SSECustomerAlgorithm": "AES256", "SSECustomerKey": ENCRYPTION_KEY}
    return {}


def _human_size(size_bytes):
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size_bytes < 1024:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.1f} PB"


def _handle_error(e):
    if isinstance(e, NoCredentialsError):
        print("❌ Sai hoặc thiếu credentials.")
    elif isinstance(e, ClientError):
        code = e.response["Error"]["Code"]
        msg  = e.response["Error"]["Message"]
        print(f"❌ [{code}] {msg}")
    elif isinstance(e, TypeError):
        print(f"❌ Lỗi kiểu dữ liệu: {e}")
        print("   Kiểm tra lại ACCESS_KEY / SECRET_KEY trong phần CẤU HÌNH.")
    else:
        print(f"❌ {type(e).__name__}: {e}")
    sys.exit(1)


# ═══════════════════════════════════════════
#  LỆNH
# ═══════════════════════════════════════════

def cmd_ls(args):
    """Liệt kê object trong bucket."""
    s3 = get_client()
    try:
        paginator = s3.get_paginator("list_objects_v2")
        kwargs = {"Bucket": BUCKET}
        if args.prefix:
            kwargs["Prefix"] = args.prefix
        print(f"\n{'Key':<55} {'Size':>10}  Last Modified")
        print("─" * 85)
        total_objects, total_size = 0, 0
        for page in paginator.paginate(**kwargs):
            for obj in page.get("Contents", []):
                modified = obj["LastModified"].strftime("%Y-%m-%d %H:%M")
                print(f"  {obj['Key']:<53} {_human_size(obj['Size']):>10}  {modified}")
                total_objects += 1
                total_size += obj["Size"]
        if total_objects == 0:
            print("  (Không có object nào)")
        else:
            print(f"\n  Tổng: {total_objects} object(s)  —  {_human_size(total_size)}")
    except Exception as e:
        _handle_error(e)


def cmd_upload(args):
    """Upload file hoặc thư mục."""
    s3 = get_client()
    extra = sse_args()
    src = args.src

    if os.path.isfile(src):
        key = args.dest if args.dest else os.path.basename(src)
        try:
            print(f"  ↑ Uploading '{src}' → {BUCKET}/{key}")
            s3.upload_file(src, BUCKET, key, ExtraArgs=extra or None)
            print(f"✅ Upload thành công: {key}")
        except Exception as e:
            _handle_error(e)

    elif os.path.isdir(src):
        prefix = args.dest.rstrip("/") + "/" if args.dest else ""
        uploaded = 0
        for root, _, files in os.walk(src):
            for filename in files:
                local_path = os.path.join(root, filename)
                relative   = os.path.relpath(local_path, src)
                key        = (prefix + relative).replace("\\", "/")
                try:
                    print(f"  ↑ {relative} → {key}")
                    s3.upload_file(local_path, BUCKET, key, ExtraArgs=extra or None)
                    uploaded += 1
                except Exception as e:
                    print(f"  ⚠ Bỏ qua '{local_path}': {e}")
        print(f"\n✅ Đã upload {uploaded} file(s) từ '{src}'")

    else:
        print(f"❌ Không tìm thấy file/thư mục: {src}")
        sys.exit(1)


def cmd_download(args):
    """Download object hoặc toàn bộ prefix về máy."""
    s3 = get_client()
    extra = sse_args()
    key  = args.key
    dest = args.dest

    # Nếu key kết thúc bằng / → coi là prefix, download nhiều file
    if key.endswith("/") or args.recursive:
        paginator = s3.get_paginator("list_objects_v2")
        downloaded = 0
        for page in paginator.paginate(Bucket=BUCKET, Prefix=key):
            for obj in page.get("Contents", []):
                obj_key   = obj["Key"]
                relative  = obj_key[len(key):]
                local_path = os.path.join(dest, relative)
                os.makedirs(os.path.dirname(os.path.abspath(local_path)), exist_ok=True)
                try:
                    print(f"  ↓ {obj_key} → {local_path}")
                    s3.download_file(BUCKET, obj_key, local_path, ExtraArgs=extra or None)
                    downloaded += 1
                except Exception as e:
                    print(f"  ⚠ Bỏ qua '{obj_key}': {e}")
        print(f"\n✅ Đã download {downloaded} file(s) vào '{dest}'")
    else:
        local_path = dest if dest else os.path.basename(key)
        os.makedirs(os.path.dirname(os.path.abspath(local_path)), exist_ok=True)
        try:
            print(f"  ↓ {key} → {local_path}")
            s3.download_file(BUCKET, key, local_path, ExtraArgs=extra or None)
            print(f"✅ Download thành công: {local_path}")
        except Exception as e:
            _handle_error(e)


def cmd_delete(args):
    """Xóa object hoặc toàn bộ prefix."""
    s3 = get_client()
    key = args.key

    if args.recursive or key.endswith("/"):
        if not args.yes:
            confirm = input(f"  ⚠ Xóa TẤT CẢ object có prefix '{key}'? [y/N] ")
            if confirm.strip().lower() != "y":
                print("  Đã hủy.")
                return
        paginator = s3.get_paginator("list_objects_v2")
        deleted = 0
        for page in paginator.paginate(Bucket=BUCKET, Prefix=key):
            objects = [{"Key": o["Key"]} for o in page.get("Contents", [])]
            if objects:
                s3.delete_objects(Bucket=BUCKET, Delete={"Objects": objects})
                deleted += len(objects)
        print(f"✅ Đã xóa {deleted} object(s) với prefix '{key}'")
    else:
        if not args.yes:
            confirm = input(f"  ⚠ Xóa '{key}'? [y/N] ")
            if confirm.strip().lower() != "y":
                print("  Đã hủy.")
                return
        try:
            s3.delete_object(Bucket=BUCKET, Key=key)
            print(f"✅ Đã xóa: {key}")
        except Exception as e:
            _handle_error(e)


def cmd_info(args):
    """Xem thông tin chi tiết của object."""
    s3 = get_client()
    extra = sse_args()
    kwargs = {"Bucket": BUCKET, "Key": args.key}
    if extra:
        kwargs["SSECustomerAlgorithm"] = extra["SSECustomerAlgorithm"]
        kwargs["SSECustomerKey"]       = extra["SSECustomerKey"]
    try:
        resp = s3.head_object(**kwargs)
        print(f"\nKey          : {args.key}")
        print(f"Size         : {_human_size(resp['ContentLength'])}")
        print(f"Content-Type : {resp.get('ContentType', 'N/A')}")
        print(f"Last Modified: {resp['LastModified'].strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"ETag         : {resp.get('ETag', 'N/A').strip('\"')}")
        if resp.get("Metadata"):
            for k, v in resp["Metadata"].items():
                print(f"Metadata/{k:<7}: {v}")
    except Exception as e:
        _handle_error(e)


def cmd_copy(args):
    """Copy object sang key khác (trong cùng bucket)."""
    s3 = get_client()
    try:
        s3.copy_object(
            CopySource={"Bucket": BUCKET, "Key": args.src_key},
            Bucket=BUCKET,
            Key=args.dst_key,
        )
        print(f"✅ Copy: {args.src_key} → {args.dst_key}")
    except Exception as e:
        _handle_error(e)


def cmd_move(args):
    """Di chuyển object sang key khác (copy rồi xóa)."""
    s3 = get_client()
    try:
        s3.copy_object(
            CopySource={"Bucket": BUCKET, "Key": args.src_key},
            Bucket=BUCKET,
            Key=args.dst_key,
        )
        s3.delete_object(Bucket=BUCKET, Key=args.src_key)
        print(f"✅ Move: {args.src_key} → {args.dst_key}")
    except Exception as e:
        _handle_error(e)


def cmd_url(args):
    """Tạo presigned URL để chia sẻ object tạm thời."""
    s3 = get_client()
    try:
        url = s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": BUCKET, "Key": args.key},
            ExpiresIn=args.expires,
        )
        print(f"\n✅ Presigned URL (hết hạn sau {args.expires}s):")
        print(f"   {url}\n")
    except Exception as e:
        _handle_error(e)


def cmd_ping(_args):
    """Kiểm tra kết nối và credentials."""
    try:
        get_client().list_buckets()
        print(f"✅ Kết nối thành công  |  bucket: {BUCKET}  |  endpoint: {ENDPOINT}")
    except Exception as e:
        _handle_error(e)


# ═══════════════════════════════════════════
#  CLI
# ═══════════════════════════════════════════

def build_parser():
    parser = argparse.ArgumentParser(
        prog="s3_manager.py",
        description="Viettel Cloud S3 — quản lý object trong bucket vtsai-datalake",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Ví dụ:
  python s3_manager.py ping
  python s3_manager.py ls
  python s3_manager.py ls --prefix data/2024/
  python s3_manager.py upload report.pdf
  python s3_manager.py upload report.pdf --dest reports/2024/report.pdf
  python s3_manager.py upload ./my-folder --dest backup/my-folder
  python s3_manager.py download data/file.csv
  python s3_manager.py download data/file.csv --dest /tmp/file.csv
  python s3_manager.py download logs/ --dest ./local-logs -r
  python s3_manager.py delete old/file.txt
  python s3_manager.py delete old/ -r -y
  python s3_manager.py info data/file.csv
  python s3_manager.py copy data/a.csv archive/a.csv
  python s3_manager.py move temp/draft.txt docs/final.txt
  python s3_manager.py url data/report.pdf --expires 7200
        """,
    )
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.required = True

    # ping
    sub.add_parser("ping", help="Kiểm tra kết nối và credentials")

    # ls
    p_ls = sub.add_parser("ls", help="Liệt kê object trong bucket")
    p_ls.add_argument("--prefix", default="", metavar="PREFIX",
                      help="Lọc theo prefix, vd: data/2024/")

    # upload
    p_up = sub.add_parser("upload", help="Upload file hoặc thư mục")
    p_up.add_argument("src", metavar="SRC",
                      help="Đường dẫn file/thư mục cần upload")
    p_up.add_argument("--dest", default="", metavar="DEST",
                      help="Key đích trên S3 (mặc định: tên file/thư mục)")

    # download
    p_dl = sub.add_parser("download", help="Download object hoặc prefix về máy")
    p_dl.add_argument("key", metavar="KEY",
                      help="Key trên S3. Kết thúc bằng / để download cả prefix")
    p_dl.add_argument("--dest", default=".", metavar="DEST",
                      help="Đường dẫn lưu về máy (mặc định: thư mục hiện tại)")
    p_dl.add_argument("-r", "--recursive", action="store_true",
                      help="Download toàn bộ object theo prefix")

    # delete
    p_del = sub.add_parser("delete", help="Xóa object hoặc toàn bộ prefix")
    p_del.add_argument("key", metavar="KEY",
                       help="Key cần xóa. Kết thúc bằng / để xóa cả prefix")
    p_del.add_argument("-r", "--recursive", action="store_true",
                       help="Xóa toàn bộ object theo prefix")
    p_del.add_argument("-y", "--yes", action="store_true",
                       help="Bỏ qua xác nhận")

    # info
    p_info = sub.add_parser("info", help="Xem thông tin chi tiết của object")
    p_info.add_argument("key", metavar="KEY", help="Key của object")

    # copy
    p_cp = sub.add_parser("copy", help="Copy object sang key khác (cùng bucket)")
    p_cp.add_argument("src_key", metavar="SRC_KEY")
    p_cp.add_argument("dst_key", metavar="DST_KEY")

    # move
    p_mv = sub.add_parser("move", help="Di chuyển object sang key khác")
    p_mv.add_argument("src_key", metavar="SRC_KEY")
    p_mv.add_argument("dst_key", metavar="DST_KEY")

    # url
    p_url = sub.add_parser("url", help="Tạo presigned URL chia sẻ object")
    p_url.add_argument("key", metavar="KEY")
    p_url.add_argument("--expires", type=int, default=3600, metavar="SECONDS",
                       help="Thời gian hiệu lực tính bằng giây (mặc định: 3600)")

    return parser


COMMANDS = {
    "ping":     cmd_ping,
    "ls":       cmd_ls,
    "upload":   cmd_upload,
    "download": cmd_download,
    "delete":   cmd_delete,
    "info":     cmd_info,
    "copy":     cmd_copy,
    "move":     cmd_move,
    "url":      cmd_url,
}

if __name__ == "__main__":
    parser = build_parser()
    args   = parser.parse_args()
    COMMANDS[args.command](args)