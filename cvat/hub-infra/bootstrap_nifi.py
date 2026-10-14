"""Initialize ingestion on a new NiFi volume without changing an existing flow."""

import os

from dataset_hub_tools.nifi_bootstrap.api import NifiApiConnector, require_object
from dataset_hub_tools.nifi_bootstrap.flow import bootstrap


def group_name(entity: object) -> str:
    group = require_object(entity, "NiFi process group entity")
    component = require_object(group.get("component"), "NiFi process group component")
    name = component.get("name")
    if not isinstance(name, str):
        raise TypeError("NiFi process group component must contain a string name")
    return name


def initialize_ingestion() -> None:
    api = NifiApiConnector(
        "https://nifi:8443/nifi-api",
        os.environ["NIFI_USERNAME"],
        os.environ["NIFI_PASSWORD"],
        5,
    )
    api.authenticate()
    root = require_object(
        api.request("GET", "/flow/process-groups/root", None).get("processGroupFlow"),
        "NiFi root processGroupFlow",
    )
    flow = require_object(root.get("flow"), "NiFi root flow")
    groups = flow.get("processGroups")
    if not isinstance(groups, list):
        raise TypeError("NiFi root flow must contain a processGroups list")
    existing = [
        group for group in groups if group_name(group) == "Dataset Hub Ingestion"
    ]
    if len(existing) > 1:
        raise ValueError(
            "Multiple Dataset Hub Ingestion groups exist; reconcile them before deployment"
        )
    if existing:
        print("NiFi ingestion already initialized; existing flow preserved")
        return
    bootstrap(
        api,
        os.environ["S3_ACCESS_KEY_ID"],
        os.environ["S3_SECRET_ACCESS_KEY"],
        os.environ["S3_BUCKET"],
        os.environ["S3_KEY_PREFIX"],
        os.environ["S3_INTERNAL_ENDPOINT"],
        os.environ["INTERNAL_SERVICE_KEY"],
        os.environ["ADMIN_API_KEY"],
    )
    print("NiFi ingestion initialized")


if __name__ == "__main__":
    initialize_ingestion()
