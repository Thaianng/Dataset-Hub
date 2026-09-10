import argparse
import json
import logging
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

from storage_client.dataset_downloader import download_dataset


def positive_integer(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError(f"value must be positive: value={value!r}")
    return parsed


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Kéo ảnh + nhãn gốc của một dataset về máy local"
    )
    parser.add_argument("--dataset-id", type=UUID, required=True)
    parser.add_argument("--output", type=Path, required=True, help="Thư mục đích")
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--concurrency", type=positive_integer, default=16)
    parser.add_argument("--max-attempts", type=positive_integer, default=5)
    parser.add_argument(
        "--dataset-version",
        default=None,
        help="Tải đúng snapshot đã freeze (vd v3) thay vì dữ liệu sống hiện tại",
    )
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    arguments = parse_arguments()
    result = download_dataset(
        dataset_id=arguments.dataset_id,
        output_dir=arguments.output,
        api_url=arguments.api_url,
        api_key=arguments.api_key,
        concurrency=arguments.concurrency,
        max_attempts=arguments.max_attempts,
        dataset_version=arguments.dataset_version,
    )
    print(json.dumps(asdict(result), indent=2, default=str))


if __name__ == "__main__":
    main()
