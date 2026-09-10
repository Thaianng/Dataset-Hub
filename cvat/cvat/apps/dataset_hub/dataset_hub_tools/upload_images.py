import argparse
import json
import logging
from pathlib import Path
from uuid import UUID

from storage_client.uploader import upload_directory


def positive_integer(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError(f"value must be positive: value={value!r}")
    return parsed


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Upload an image directory through the landing bucket"
    )
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--dataset-id", type=UUID, required=True)
    parser.add_argument("--source-system", required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--batch-size", type=positive_integer, required=True)
    parser.add_argument("--concurrency", type=positive_integer, required=True)
    parser.add_argument("--max-attempts", type=positive_integer, required=True)
    parser.add_argument("--chunk-size-mib", type=positive_integer, required=True)
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    arguments = parse_arguments()
    summary = upload_directory(
        custom_sources={},
        source=arguments.source,
        dataset_id=arguments.dataset_id,
        source_system=arguments.source_system,
        checkpoint_path=arguments.checkpoint,
        api_url=arguments.api_url,
        api_key=arguments.api_key,
        batch_size=arguments.batch_size,
        concurrency=arguments.concurrency,
        max_attempts=arguments.max_attempts,
        chunk_size_bytes=arguments.chunk_size_mib * 1024 * 1024,
    )
    print(json.dumps(summary.__dict__, indent=2))


if __name__ == "__main__":
    main()
