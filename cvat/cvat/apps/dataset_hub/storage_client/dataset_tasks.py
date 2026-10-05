"""Validate intended tasks against the Hub catalog and add them to dataset metadata."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict

from storage_client.api import StorageApiConnector, StorageProtocolError


class CatalogTask(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    task: str


class DatasetTaskMetadata(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    dataset_id: UUID
    task_categories: tuple[str, ...]


def validate_task_categories(api: StorageApiConnector, tasks: list[str]) -> list[str]:
    selected = list(dict.fromkeys(tasks))
    if not selected:
        return selected
    available = {CatalogTask.model_validate(row).task for row in api.get_list("/v1/tasks")}
    invalid = sorted(set(selected) - available)
    if invalid:
        raise ValueError(f"Unknown dataset tasks: requested={selected!r}, invalid={invalid!r}, available={sorted(available)!r}")
    return selected


def add_dataset_tasks(api: StorageApiConnector, dataset_id: UUID, tasks: list[str]) -> None:
    """Add validated tasks without removing existing selections; replay needs no PATCH."""
    if not tasks:
        return
    path = f"/v1/datasets/{dataset_id}"
    dataset = DatasetTaskMetadata.model_validate(api.get_required(path))
    if dataset.dataset_id != dataset_id:
        raise StorageProtocolError(f"GET {path} returned a different dataset: dataset_id={dataset.dataset_id}")
    merged = list(dict.fromkeys([*dataset.task_categories, *tasks]))
    if tuple(merged) == dataset.task_categories:
        return
    updated = DatasetTaskMetadata.model_validate(api.patch(path, {"task_categories": merged}))
    if updated.dataset_id != dataset_id or updated.task_categories != tuple(merged):
        raise StorageProtocolError(f"PATCH {path} did not save requested tasks: requested={merged!r}, response={updated.model_dump(mode='json')!r}")
