"""Inspect the exact labels of an image without switching to task-level screens."""

from collections import defaultdict
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from storage_api.native_database import NativeDatabaseRoute
from pydantic import BaseModel, ConfigDict

from storage_api.annotation_match import extract_references
from storage_api.db.assets import resolve_reference_rows
from storage_api.task_contracts import is_empty_checkpoint
from storage_api.annotation_preview import parse_annotation_preview
from storage_api.cvat_annotations import CVATDataMeta, frame_hash
from storage_api.cvat_attributes import ATTRIBUTE_DEFINITIONS_KEY
from storage_api.cvat_client import CVATError, configured_cvat
from storage_api.db.annotations import AnnotationSetRow
from storage_api.db.asset_workspace import WorkspaceAsset
from storage_api.deps import Sha256Path, StorageContext, context, current_user, require_owner
from storage_api.image_orientation import label_orientation
from storage_api.errors import AnnotationPreviewError, CursorValidationError, ObjectIntegrityError, ObjectMissingError, ObjectTooLargeError
from storage_api.models import AnnotationSetSearchRequest
from storage_api.routers.versions import _annotation_set_from_snapshot, _require_version_by_dataset
from storage_api.version_content import read_manifest
from storage_api.workspace_models import ImageEditTarget, ImageLabels, ImageRevision, ImageSelection, ImageSummary, ImageWorkspace, WorkspaceSelection

router = APIRouter(route_class=NativeDatabaseRoute)


class FrozenImage(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    content_sha256: bytes
    original_name: str
    original_path: str | None
    annotation_set_ids: list[str]


def selected_assets(storage: StorageContext, dataset_id: UUID, body: WorkspaceSelection) -> tuple[list[WorkspaceAsset], dict[UUID, AnnotationSetRow]]:
    if body.version is None:
        assets = storage.database.workspace_assets(dataset_id, body.hashes)
        descriptors: dict[UUID, AnnotationSetRow] = {}
        for annotation_id in {value for asset in assets for value in asset.annotation_set_ids}:
            row = storage.database.annotation_set_metadata(annotation_id)
            if row is None:
                raise HTTPException(409, f"Label revision disappeared: annotation_set_id={annotation_id}; refresh the image")
            descriptors[annotation_id] = row
    else:
        version = _require_version_by_dataset(storage, dataset_id, body.version)
        table = storage.iceberg.read_dataset_state_assets(str(dataset_id), int(version["members_snapshot_id"]), body.hashes)
        members = [FrozenImage.model_validate(row) for row in table.to_pylist()]
        assets = [WorkspaceAsset(content_sha256=row.content_sha256.hex(),
            references=[row.original_name] + ([row.original_path] if row.original_path else []),
            annotation_set_ids=[UUID(value) for value in row.annotation_set_ids], task_ids=[]) for row in members]
        snapshot = read_manifest(storage.s3, str(version["manifest_uri"])).get("annotation_sets_snapshot")
        if not isinstance(snapshot, dict):
            raise HTTPException(422, "Version manifest has no annotation snapshot")
        descriptors = {}
        for annotation_id in {value for asset in assets for value in asset.annotation_set_ids}:
            entry = snapshot.get(str(annotation_id))
            if not isinstance(entry, dict):
                raise HTTPException(422, f"Version manifest is missing annotation_set_id={annotation_id}")
            descriptors[annotation_id] = _annotation_set_from_snapshot(annotation_id, entry)
    missing = set(body.hashes) - {asset.content_sha256 for asset in assets}
    if missing:
        raise HTTPException(404, f"Images are not in the selected dataset/version: hashes={sorted(missing)}, version={body.version!r}")
    return assets, descriptors


def image_revision(row: AnnotationSetRow) -> ImageRevision:
    return ImageRevision(annotation_set_id=row.annotation_set_id, task=row.task, source_system=row.source_system,
        created_by=row.created_by, created_at=row.created_at, review_status=row.review_status)


def read_labels(storage: StorageContext, assets: list[WorkspaceAsset], descriptors: dict[UUID, AnnotationSetRow], frozen_references: list[tuple[str | None, str, str]] | None) -> dict[str, list[ImageLabels]]:
    result: dict[str, list[ImageLabels]] = {asset.content_sha256: [] for asset in assets}
    linked: dict[UUID, list[WorkspaceAsset]] = defaultdict(list)
    for asset in assets:
        for annotation_id in asset.annotation_set_ids:
            linked[annotation_id].append(asset)
    try:
        for annotation_id, members in linked.items():
            row = descriptors[annotation_id]
            definitions = row.metadata.get(ATTRIBUTE_DEFINITIONS_KEY)
            content = storage.s3.read_annotation_preview(row.s3_bucket, row.s3_key,
                storage.settings.max_annotation_bytes, "MAX_ANNOTATION_BYTES",
                row.content_sha256, row.size_bytes)
            names, reason, supported = extract_references(content, row.annotation_format, row.original_name)
            if not supported:
                raise HTTPException(422, f"Cannot inspect stored image references: annotation_set_id={annotation_id}, reason={reason}")
            saved_references = storage.database.annotation_reference_rows(row.dataset_id, annotation_id)
            selected_hashes = {asset.content_sha256 for asset in members}
            scoped_frozen = [] if "merge_source_annotation_set_id" in row.metadata else [
                value for value in frozen_references or [] if value[2] in selected_hashes]
            resolved, ambiguous = resolve_reference_rows(names, saved_references + scoped_frozen)
            if ambiguous:
                raise HTTPException(409, f"Ambiguous stored label references: annotation_set_id={annotation_id}, references={ambiguous}")
            references: dict[str, set[str]] = {name: {digest} for name, digest in resolved.items() if digest in selected_hashes}
            preview = parse_annotation_preview(content, row.annotation_format, row.original_name, None, set(references))
            found: set[str] = set()
            for entry in preview.rows:
                if entry.asset_reference not in references:
                    continue
                matches = references[entry.asset_reference]
                if len(matches) != 1:
                    raise HTTPException(409, f"Ambiguous image reference in labels: reference={entry.asset_reference!r}, annotation_set_id={annotation_id}")
                content_hash = next(iter(matches))
                found.add(content_hash)
                if is_empty_checkpoint(entry.label):
                    continue
                result[content_hash].append(ImageLabels(**image_revision(row).model_dump(),
                    annotation_format=row.annotation_format, label=entry.label,
                    attribute_definitions=definitions, image_orientation=label_orientation(row.metadata, content_hash)))
            missing = {asset.content_sha256 for asset in members} - found
            if missing:
                raise HTTPException(422, f"Stored labels do not contain the linked image references: annotation_set_id={annotation_id}, hashes={sorted(missing)}")
    except AnnotationPreviewError as error:
        raise HTTPException(422, str(error)) from error
    except ObjectMissingError as error:
        raise HTTPException(404, str(error)) from error
    except ObjectTooLargeError as error:
        raise HTTPException(413, str(error)) from error
    except ObjectIntegrityError as error:
        raise HTTPException(502, str(error)) from error
    return result


def frozen_reference_rows(storage: StorageContext, dataset_id: UUID, version_name: str | None,
                          descriptors: dict[UUID, AnnotationSetRow]) -> list[tuple[str | None, str, str]] | None:
    if version_name is None or not any(row.annotation_format == "coco" and row.source_system != "cvat" for row in descriptors.values()):
        return None
    version = _require_version_by_dataset(storage, dataset_id, version_name)
    return storage.iceberg.read_dataset_state_references(str(dataset_id), int(version["members_snapshot_id"]))


@router.post("/v1/datasets/{dataset_id}/workspace/summary", response_model=list[ImageSummary])
def workspace_summary(dataset_id: UUID, body: WorkspaceSelection, request: Request) -> list[ImageSummary]:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    assets, descriptors = selected_assets(storage, dataset_id, body)
    labels = read_labels(storage, assets, descriptors, frozen_reference_rows(storage, dataset_id, body.version, descriptors))
    summaries: list[ImageSummary] = []
    for asset in assets:
        entries = labels[asset.content_sha256]
        counts = [len(entry.label["annotations"]) for entry in entries
                  if isinstance(entry.label, dict) and isinstance(entry.label.get("annotations"), list)]
        label_count = sum(counts) if len(counts) == len(entries) else None
        summaries.append(ImageSummary(content_sha256=asset.content_sha256,
            label_count=label_count,
            status="labeled" if (label_count > 0 if label_count is not None else bool(entries)) else "unlabeled"))
    return summaries


def edit_targets(storage: StorageContext, dataset_id: UUID, asset: WorkspaceAsset) -> list[ImageEditTarget]:
    targets: list[ImageEditTarget] = []
    if not asset.task_ids:
        return targets
    client = configured_cvat()
    try:
        tasks = {row.task_id: row for row in storage.database.cvat_tasks(dataset_id)}
        for task_id in asset.task_ids:
            meta = CVATDataMeta.model_validate_json(client.request("GET", f"tasks/{task_id}/data/meta", None).content)
            frames = [index for index, frame in enumerate(meta.frames) if frame_hash(frame.name) == asset.content_sha256]
            if len(frames) != 1:
                raise HTTPException(409, f"Cannot locate a unique CVAT frame: task_id={task_id}, hash={asset.content_sha256}")
            frame = frames[0]
            jobs = [job for job in client.jobs(task_id)
                if (frame in job.included_frames if job.included_frames is not None else job.start_frame <= frame <= job.stop_frame)]
            if not jobs:
                raise HTTPException(409, f"No CVAT job contains frame={frame}, task_id={task_id}")
            for job in jobs:
                targets.append(ImageEditTarget(task=tasks[task_id].task, task_id=task_id, job_id=job.id, frame=frame,
                    url=f"/tasks/{task_id}/jobs/{job.id}?frame={frame}"))
    except CVATError as error:
        raise HTTPException(502, str(error)) from error
    return targets


@router.post("/v1/datasets/{dataset_id}/workspace/images/{content_hash}", response_model=ImageWorkspace)
def image_workspace(dataset_id: UUID, content_hash: Sha256Path, body: ImageSelection, request: Request) -> ImageWorkspace:
    storage = context(request)
    dataset = require_owner(storage, request, dataset_id, min_role="viewer")
    assets, descriptors = selected_assets(storage, dataset_id, WorkspaceSelection(hashes=[content_hash], version=body.version))
    user = current_user(request)
    can_edit = body.version is None and body.revision is None and user is not None and storage.database.working_state(dataset_id).reverting_to is None and (
        user.is_admin or dataset["owner_id"] == user.user_id or storage.database.dataset_member_role(dataset_id, user.user_id) == "editor")
    if body.revision is not None:
        if body.version is not None:
            raise HTTPException(422, "Choose either an immutable version or a saved revision")
        if not storage.database.annotation_contains_asset(dataset_id, body.revision, content_hash):
            raise HTTPException(404, "The requested label revision does not belong to this dataset image")
        row = storage.database.annotation_set_metadata(body.revision)
        if row is None:
            raise HTTPException(404, f"Label revision not found: annotation_set_id={body.revision}")
        descriptors = {body.revision: row}
        bundle = row.metadata.get("cvat_bundle_id")
        if row.source_system == "cvat" and isinstance(bundle, str):
            with storage.database.comparison_connection() as connection:
                siblings = connection.execute("""SELECT s.annotation_set_id FROM annotation_sets s
                    JOIN annotation_set_assets sa USING(annotation_set_id)
                    WHERE s.dataset_id=%s AND s.source_system='cvat' AND s.metadata->>'cvat_bundle_id'=%s
                        AND sa.content_sha256=%s AND NOT (s.metadata ? 'cvat_pending_snapshot')""",
                    (dataset_id, bundle, bytes.fromhex(content_hash))).fetchall()
            for (identifier,) in siblings:
                sibling = storage.database.annotation_set_metadata(identifier)
                if sibling is None:
                    raise HTTPException(409, f"Label bundle disappeared: annotation_set_id={identifier}")
                descriptors[identifier] = sibling
        assets = [assets[0].model_copy(update={"annotation_set_ids": list(descriptors)})]
    try:
        history = storage.database.search_annotation_sets(AnnotationSetSearchRequest(
            dataset_id=dataset_id, asset_sha256=content_hash, limit=20, cursor=body.history_cursor)) if body.version is None else None
    except CursorValidationError as error:
        raise HTTPException(422, str(error)) from error
    return ImageWorkspace(labels=read_labels(storage, assets, descriptors, frozen_reference_rows(storage, dataset_id, body.version, descriptors))[content_hash],
        history=[image_revision(row) for row in history.items
                 if row.source_system != "cvat" or row.metadata.get("cvat_bundle_anchor") is not False] if history is not None else [],
        history_cursor=history.next_cursor if history is not None else None,
        edit_targets=edit_targets(storage, dataset_id, assets[0]) if can_edit else [], can_edit=can_edit)
