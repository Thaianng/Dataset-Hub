"""What the CLI needs to download a sample, or images that match their labels, without preparing the whole dataset."""

import hashlib
import heapq
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from storage_api.db.asset_workspace import random_assets, turned_images
from storage_api.deps import StorageContext, context, current_user, require_owner
from storage_api.models import Sha256Hex
from storage_api.native_database import NativeDatabaseRoute
from storage_api.routers.asset_workspace import frozen_reference_rows, read_labels, selected_assets
from storage_api.routers.versions import _require_version_by_dataset
from storage_api.version_content import read_manifest
from storage_api.workspace_models import ImageLabels, WorkspaceSelection
from storage_client.image_rotation import matching_orientation

router = APIRouter(route_class=NativeDatabaseRoute)


class SampleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    count: Annotated[int, Field(ge=1, le=1000)]
    # The same seed picks the same images as long as the dataset does not change.
    seed: Annotated[int, Field(ge=0)]
    version: str | None = None
    labeled_only: bool = True


class SampleImage(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    content_sha256: Sha256Hex
    original_name: str
    original_path: str | None
    mime: str
    size_bytes: int
    s3_bucket: str = Field(exclude=True)
    s3_key: str = Field(exclude=True)
    annotation_set_ids: list[UUID]
    # The stored file must be turned this way (EXIF orientation code) to match its labels.
    orientation: int = 1
    url: str = ""


class SampleImages(BaseModel):
    items: list[SampleImage]


class SampleLabels(BaseModel):
    content_sha256: Sha256Hex
    labels: list[ImageLabels]


class SampleLabelsPage(BaseModel):
    items: list[SampleLabels]


class ImageOrientations(BaseModel):
    # Stored images that must be turned (EXIF orientation code) to match their labels; others need nothing.
    orientations: dict[Sha256Hex, int]
    # Images whose label sets were drawn at different orientations.
    conflicts: list[Sha256Hex]


@router.get("/v1/datasets/{dataset_id}/image-orientations", response_model=ImageOrientations)
def working_image_orientations(dataset_id: UUID, request: Request) -> ImageOrientations:
    """For a client that downloads the working data; a frozen version pins the same facts in its manifest."""
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    with storage.database.comparison_connection() as connection:
        turned = turned_images(connection, dataset_id)
    chosen = {digest: matching_orientation(current, labels) for digest, (current, labels) in turned.items()}
    return ImageOrientations(orientations={digest: value for digest, (value, _) in chosen.items() if value != 1},
        conflicts=[digest for digest, (_, agree) in chosen.items() if not agree])


def frozen_assets(storage: StorageContext, dataset_id: UUID, body: SampleRequest, version: str) -> tuple[list[dict], dict[str, int]]:
    row = _require_version_by_dataset(storage, dataset_id, version)
    snapshot = int(row["members_snapshot_id"])
    members = storage.iceberg.read_dataset_state_labels(str(dataset_id), snapshot)
    picked = heapq.nsmallest(body.count, (digest for digest, sets in members if sets or not body.labeled_only),
        key=lambda digest: hashlib.md5(f"{digest}{body.seed}".encode(), usedforsecurity=False).hexdigest())
    if not picked:
        return [], {}
    rows = {bytes(item["content_sha256"]).hex(): item
            for item in storage.iceberg.read_dataset_state_assets(str(dataset_id), snapshot, picked).to_pylist()}
    orientations = read_manifest(storage.s3, str(row["manifest_uri"])).get("image_orientations") or {}
    return [{**rows[digest], "content_sha256": digest} for digest in picked], orientations


@router.post("/v1/datasets/{dataset_id}/samples", response_model=SampleImages)
def sample_images(dataset_id: UUID, body: SampleRequest, request: Request) -> SampleImages:
    storage = context(request)
    dataset = require_owner(storage, request, dataset_id, min_role="viewer")
    if dataset["deleted_at"] is not None:
        raise HTTPException(409, "Khôi phục dataset khỏi Thùng rác trước khi tải mẫu.")
    if body.version is None:
        with storage.database.comparison_connection() as connection:
            rows = random_assets(connection, dataset_id, body.count, body.seed, body.labeled_only)
        orientations = storage.database.image_orientations(dataset_id, [bytes.fromhex(row["content_sha256"]) for row in rows])
    else:
        rows, orientations = frozen_assets(storage, dataset_id, body, body.version)
    user = current_user(request)
    storage.database.record_audit(user.user_id if user is not None else None, "dataset.samples_downloaded", dataset_id,
        {"n_images": len(rows), "dataset_version": body.version, "seed": body.seed})
    return SampleImages(items=[SampleImage.model_validate({**row,
        "orientation": orientations.get(row["content_sha256"], 1),
        "url": storage.s3.presign_preview_get(row["s3_bucket"], row["s3_key"])}) for row in rows])


@router.post("/v1/datasets/{dataset_id}/samples/labels", response_model=SampleLabelsPage)
def sample_labels(dataset_id: UUID, body: WorkspaceSelection, request: Request) -> SampleLabelsPage:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    assets, descriptors = selected_assets(storage, dataset_id, body)
    labels = read_labels(storage, assets, descriptors, frozen_reference_rows(storage, dataset_id, body.version, descriptors))
    return SampleLabelsPage(items=[SampleLabels(content_sha256=digest, labels=entries) for digest, entries in labels.items()])
