"""Durable identities for one workspace upload, bound to its exact local inputs."""
import fcntl
import hashlib
import json
from contextlib import contextmanager
from collections.abc import Iterator
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict
from storage_client.annotation_uploader import file_sha256
from storage_client.uploader import walk_images


class UploadOperation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    update_id: UUID
    generation: int
    phase: Literal["images", "annotations", "applying", "completed"]
    annotation_ids: list[str]
    completed_generation: int | None


def operation_directory(checkpoint: Path, api_url: str, dataset_id: UUID, images: Path | None,
                        annotations: list[Path], task: str, remove: list[str], input_format: str) -> Path:
    digest = hashlib.sha256(json.dumps([api_url.rstrip("/"), str(dataset_id), task,
        sorted(remove), input_format, str(images.resolve()) if images else None]).encode())
    if images is not None:
        for record in sorted(walk_images(images), key=lambda item: item.relative_path):
            digest.update(json.dumps([record.relative_path, record.size_bytes, record.mtime_ns]).encode())
    for index, path in enumerate(annotations):
        digest.update(json.dumps([index, file_sha256(path, 1024 * 1024)]).encode())
    return checkpoint.resolve().with_suffix(".operations") / digest.hexdigest()


@contextmanager
def operation_lock(directory: Path) -> Iterator[None]:
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError(f"This upload is already running: checkpoint={directory}") from error
        yield


def read_operation(directory: Path) -> UploadOperation | None:
    path = directory / "operation.json"
    return UploadOperation.model_validate_json(path.read_bytes()) if path.exists() else None


def save_operation(directory: Path, operation: UploadOperation) -> None:
    path = directory / "operation.tmp"
    path.write_text(operation.model_dump_json(indent=2))
    path.replace(directory / "operation.json")


def new_operation(generation: int) -> UploadOperation:
    return UploadOperation(update_id=uuid4(), generation=generation, phase="images",
                           annotation_ids=[], completed_generation=None)


class CocoReference(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    file_name: str


class CocoReferences(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    images: list[CocoReference]


def annotation_references(paths: list[Path]) -> set[str]:
    return {image.file_name for path in paths
            for image in CocoReferences.model_validate_json(path.read_bytes()).images}
