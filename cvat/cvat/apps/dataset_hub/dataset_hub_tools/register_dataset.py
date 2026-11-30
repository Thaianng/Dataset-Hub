import argparse
import json
from uuid import UUID

from storage_client.api import StorageApiConnector
from storage_client.dataset_tasks import add_dataset_tasks, validate_task_categories


def positive_integer(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError(f"value must be positive: value={value!r}")
    return parsed


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Register a dataset before ingesting data")
    parser.add_argument("--dataset-id", type=UUID, required=True)
    parser.add_argument("--slug", required=True)
    parser.add_argument("--pretty-name", required=True)
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--max-attempts", type=positive_integer, required=True)
    parser.add_argument("--dataset-task", action="append", help="Add an intended task to dataset metadata; repeat for multiple tasks")
    parser.add_argument("--media-kind", choices=["image", "audio"],
        help="audio for voice recordings; defaults to audio when --dataset-task automatic-speech-recognition is given, else image")
    return parser.parse_args()


def register_dataset(
    dataset_id: UUID,
    slug: str,
    pretty_name: str,
    api_url: str,
    api_key: str,
    max_attempts: int,
    task_categories: list[str],
    media_kind: str = "image",
) -> dict[str, object]:
    api = StorageApiConnector(api_url, max_attempts, api_key)
    selected_tasks = validate_task_categories(api, task_categories)
    existing = api.get_optional(f"/v1/datasets/{str(dataset_id)}")
    # owner không còn trong expected: server tự gán owner_id từ API key đã xác
    # thực (không phải client-supplied nữa), nên CLI không kiểm tra lại giá trị này.
    expected = {
        "dataset_id": str(dataset_id),
        "slug": slug,
        "pretty_name": pretty_name,
    }
    if existing is None:
        body: dict[str, object] = {**expected, "task_categories": selected_tasks}
        if media_kind != "image":
            body["media_kind"] = media_kind  # omitted for images so older servers still accept the request
        return api.post("/v1/datasets", body)
    if existing.get("media_kind", "image") != media_kind:
        raise RuntimeError(
            "dataset is already registered with a different media kind: "
            f"dataset_id={str(dataset_id)!r}, expected={media_kind!r}, actual={existing.get('media_kind', 'image')!r}"
        )

    mismatches = {
        field: {"expected": value, "actual": existing.get(field)}
        for field, value in expected.items()
        if existing.get(field) != value
    }
    if mismatches:
        raise RuntimeError(
            "dataset is already registered with different identity fields: "
            f"dataset_id={str(dataset_id)!r}, mismatches={mismatches!r}"
        )
    add_dataset_tasks(api, dataset_id, selected_tasks)
    return api.get_required(f"/v1/datasets/{dataset_id}")


def main() -> None:
    arguments = parse_arguments()
    dataset = register_dataset(
        dataset_id=arguments.dataset_id,
        slug=arguments.slug,
        pretty_name=arguments.pretty_name,
        api_url=arguments.api_url,
        api_key=arguments.api_key,
        max_attempts=arguments.max_attempts,
        task_categories=arguments.dataset_task or [],
        media_kind=arguments.media_kind or (
            "audio" if "automatic-speech-recognition" in (arguments.dataset_task or []) else "image"),
    )
    print(json.dumps(dataset, indent=2))


if __name__ == "__main__":
    main()
