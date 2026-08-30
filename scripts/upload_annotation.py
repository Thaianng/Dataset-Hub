import argparse
import json
import logging
from dataclasses import asdict
from pathlib import Path
from uuid import UUID, uuid4

from pydantic import JsonValue, TypeAdapter

from storage_client.annotation_uploader import upload_annotation


def positive_integer(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError(f"value must be positive: value={value!r}")
    return parsed


def parse_metadata(value: str) -> dict[str, JsonValue]:
    try:
        decoded: object = json.loads(value)
    except json.JSONDecodeError as error:
        raise argparse.ArgumentTypeError(
            f"metadata must be valid JSON: reason={error.msg!r}"
        ) from error
    try:
        return TypeAdapter(dict[str, JsonValue]).validate_python(decoded)
    except ValueError as error:
        raise argparse.ArgumentTypeError("metadata must be a JSON object") from error


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Upload an annotation file without converting its contents"
    )
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--annotation-set-id", type=UUID)
    parser.add_argument("--dataset-id", type=UUID, required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--format", required=True)
    parser.add_argument("--media-type", required=True)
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
    parser.add_argument("--asset-sha256", action="append", default=[])
    parser.add_argument("--metadata", type=parse_metadata, default={})
    parser.add_argument("--supersedes", type=UUID)
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--max-attempts", type=positive_integer, required=True)
    parser.add_argument("--chunk-size-mib", type=positive_integer, required=True)
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    arguments = parse_arguments()
    result = upload_annotation(
        source=arguments.file,
        annotation_set_id=arguments.annotation_set_id or uuid4(),
        dataset_id=arguments.dataset_id,
        task=arguments.task,
        annotation_format=arguments.format,
        media_type=arguments.media_type,
        source_system=arguments.source_system,
        created_by=arguments.created_by,
        assets=list(arguments.asset_sha256),
        metadata=arguments.metadata,
        supersedes=arguments.supersedes,
        api_url=arguments.api_url,
        api_key=arguments.api_key,
        max_attempts=arguments.max_attempts,
        chunk_size_bytes=arguments.chunk_size_mib * 1024 * 1024,
    )
    print(json.dumps(asdict(result), indent=2, default=str))


if __name__ == "__main__":
    main()
