import argparse
import json
from uuid import UUID

from storage_client.api import StorageApiConnector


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
    return parser.parse_args()


def register_dataset(
    dataset_id: UUID,
    slug: str,
    pretty_name: str,
    api_url: str,
    api_key: str,
    max_attempts: int,
) -> dict[str, object]:
    api = StorageApiConnector(api_url, max_attempts, api_key)
    existing = api.get_optional(f"/v1/datasets/{str(dataset_id)}")
    # owner không còn trong expected: server tự gán owner_id từ API key đã xác
    # thực (không phải client-supplied nữa), nên CLI không kiểm tra lại giá trị này.
    expected = {
        "dataset_id": str(dataset_id),
        "slug": slug,
        "pretty_name": pretty_name,
    }
    if existing is None:
        return api.post("/v1/datasets", expected)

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
    return existing


def main() -> None:
    arguments = parse_arguments()
    dataset = register_dataset(
        dataset_id=arguments.dataset_id,
        slug=arguments.slug,
        pretty_name=arguments.pretty_name,
        api_url=arguments.api_url,
        api_key=arguments.api_key,
        max_attempts=arguments.max_attempts,
    )
    print(json.dumps(dataset, indent=2))


if __name__ == "__main__":
    main()
