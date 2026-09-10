import argparse
import json
import logging
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

from storage_client.dataset_uploader import upload_dataset


def positive_integer(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError(f"value must be positive: value={value!r}")
    return parsed


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Upload images and original-format annotations in two phases"
    )
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--dataset-id", type=UUID, required=True)
    parser.add_argument("--source-system", required=True)
    parser.add_argument(
        "--created-by",
        required=True,
        help=(
            "Bị server ghi đè bằng display_name của API key đang dùng "
            "(storage_api/deps.py::stamp_creator) — giữ lại để không phá script cũ, "
            "không còn quyết định người tạo được ghi vào dữ liệu."
        ),
    )
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--batch-size", type=positive_integer, required=True)
    parser.add_argument("--concurrency", type=positive_integer, required=True)
    parser.add_argument("--max-attempts", type=positive_integer, required=True)
    parser.add_argument("--chunk-size-mib", type=positive_integer, required=True)
    parser.add_argument(
        "--allow-unmatched-labels",
        action="store_true",
        help=(
            "Cảnh báo thay vì chặn khi POST /v1/annotations/validate thấy file nhãn "
            "tham chiếu ảnh không có trong bộ. Mặc định (tắt cờ này) là CHẶN — cùng "
            "hành vi preflight với wizard trên UI."
        ),
    )
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    arguments = parse_arguments()
    result = upload_dataset(
        images_root=arguments.images,
        labels_root=arguments.labels,
        manifest_path=arguments.manifest,
        dataset_id=arguments.dataset_id,
        source_system=arguments.source_system,
        created_by=arguments.created_by,
        checkpoint_path=arguments.checkpoint,
        api_url=arguments.api_url,
        api_key=arguments.api_key,
        batch_size=arguments.batch_size,
        concurrency=arguments.concurrency,
        max_attempts=arguments.max_attempts,
        chunk_size_bytes=arguments.chunk_size_mib * 1024 * 1024,
        strict_match=not arguments.allow_unmatched_labels,
    )
    print(json.dumps(asdict(result), indent=2, default=str))


if __name__ == "__main__":
    main()
