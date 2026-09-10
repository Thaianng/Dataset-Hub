import argparse
import logging

from dataset_hub_tools.nifi_bootstrap.api import NifiApiConnector
from dataset_hub_tools.nifi_bootstrap.flow import bootstrap


def positive_integer(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError(f"value must be positive: value={value!r}")
    return parsed


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create the Dataset Hub NiFi ingestion scaffold")
    parser.add_argument("--url", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--s3-access-key", required=True)
    parser.add_argument("--s3-secret-key", required=True)
    parser.add_argument("--s3-bucket", required=True)
    parser.add_argument("--s3-key-prefix", default="")
    parser.add_argument("--s3-endpoint", required=True)
    parser.add_argument("--internal-service-key", required=True)
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--max-attempts", type=positive_integer, required=True)
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    arguments = parse_arguments()
    api = NifiApiConnector(
        arguments.url,
        arguments.username,
        arguments.password,
        arguments.max_attempts,
    )
    api.authenticate()
    bootstrap(
        api,
        arguments.s3_access_key,
        arguments.s3_secret_key,
        arguments.s3_bucket,
        arguments.s3_key_prefix,
        arguments.s3_endpoint,
        arguments.internal_service_key,
        arguments.api_key,
    )


if __name__ == "__main__":
    main()
