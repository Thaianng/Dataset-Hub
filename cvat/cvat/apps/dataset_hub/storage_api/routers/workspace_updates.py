"""Apply working image membership and label edits without changing frozen versions."""

import json
from uuid import UUID
from fastapi import APIRouter, HTTPException, Request
from storage_api.native_database import NativeDatabaseRoute
from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from storage_api.cvat_client import CVATError
from storage_api.cvat_annotations import CVATAnnotationError
from storage_api.cvat_revert import prepare_tasks, apply_native_tasks
from storage_api.cvat_rebuild import rebuild_tasks, validate_rebuilds
from storage_api.cvat_sync import checkpoint_cvat, native_task_revision
from storage_api.deps import StorageContext, context, current_user, require_owner
from storage_api.errors import ConflictError, AnnotationValidationError, ObjectIntegrityError, ObjectMissingError, ObjectTooLargeError
from storage_api.annotation import validate_against_dataset
from storage_api.models import Sha256Hex, AnnotationValidateRequest, TaskName
from storage_client.kie_schema import DatasetKieSchemas
from storage_api.dataset_schema_update import stage_dataset_schemas
from storage_api.revert_models import RevertLabel, WorkingState
from storage_api.db.asset_workspace import WorkspaceAsset
from storage_api.db.annotations import AnnotationSetRow
from storage_api.workspace_models import ImageLabels, WorkspaceSelection
from storage_api.workspace_state import WorkspaceMember, working_members
from storage_api.routers.asset_workspace import selected_assets, read_labels

router = APIRouter(route_class=NativeDatabaseRoute)


class WorkspaceUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    update_id: UUID
    expected_generation: int = Field(ge=0)
    remove_hashes: list[Sha256Hex] = Field(max_length=10000)
    annotation_set_ids: list[UUID] = Field(max_length=100)
    kie_schemas: DatasetKieSchemas | None = None


class WorkspacePreflightRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    task: TaskName
    annotation_references: list[str] = Field(max_length=100000)
    remove_hashes: list[Sha256Hex] = Field(max_length=10000)


class WorkspacePreflightResponse(BaseModel):
    generation: int
    affected_jobs: list[int]


@router.get("/v1/datasets/{dataset_id}/workspace/kie-schemas", response_model=DatasetKieSchemas | None)
def dataset_schemas(dataset_id: UUID, request: Request) -> DatasetKieSchemas | None:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    dataset = storage.database.dataset(dataset_id)
    if dataset is None:
        raise HTTPException(404, f"Dataset no longer exists: dataset_id={dataset_id}")
    value = dataset["metadata"].get("kie_schemas")
    return None if value is None else DatasetKieSchemas.model_validate(value)


@router.post("/v1/datasets/{dataset_id}/workspace/preflight", response_model=WorkspacePreflightResponse)
def preflight_update(dataset_id: UUID, body: WorkspacePreflightRequest, request: Request) -> WorkspacePreflightResponse:
    from storage_api.workspace_preflight import reopening_jobs, assignment_loads, capacity_conflicts
    from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict, CapacityUnavailable
    try:
        storage = context(request)
        require_owner(storage, request, dataset_id)
        if current_user(request) is None:
            raise HTTPException(403, "Workspace updates require an authenticated user")
        state = storage.database.working_state(dataset_id)
        if state.reverting_to is not None:
            raise HTTPException(409, f"Resume the pending operation before uploading: {state.reverting_to}")
        if storage.database.active_prelabel_run_for_dataset(dataset_id) is not None:
            raise HTTPException(409, "Finish the active prelabel run before uploading")
        storage.database.assert_task_accepts_format(body.task, "coco")
        resolved, ambiguous, _ = storage.database.resolve_asset_references(dataset_id, set(body.annotation_references))
        if ambiguous:
            raise HTTPException(422, f"Ambiguous annotation image references: {sorted(ambiguous)[:20]}")
        if body.remove_hashes:
            active = storage.database.active_dataset_image_hashes(dataset_id, [bytes.fromhex(value) for value in body.remove_hashes])
            missing = set(body.remove_hashes) - {value.hex() for value in active}
            if missing:
                raise HTTPException(409, f"Images selected for removal are no longer active: {sorted(missing)[:20]}")
        jobs = reopening_jobs(storage, dataset_id, set(resolved.values()) | set(body.remove_hashes), body.task)
        conflicts = capacity_conflicts(jobs, assignment_loads(jobs))
        if conflicts:
            raise HTTPException(409, {"code": "annotator_capacity_exceeded", "conflicts": conflicts,
                "action": "Reassign or unassign the affected jobs before uploading, or adjust their capacity"})
        return WorkspacePreflightResponse(generation=state.generation, affected_jobs=[job.job_id for job in jobs])
    except (ConflictError, CapacityConflict) as error:
        raise HTTPException(409, str(error)) from error
    except CapacityUnavailable as error:
        raise HTTPException(503, str(error)) from error
    except AnnotationValidationError as error:
        raise HTTPException(422, str(error)) from error
    except CVATError as error:
        raise HTTPException(502, str(error)) from error


class UpdatePlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    request: WorkspaceUpdateRequest
    members: list[WorkspaceMember]
    labels: list[RevertLabel]
    image_labels: dict[str, list[ImageLabels]]


def update_plan(storage: StorageContext, dataset_id: UUID, body: WorkspaceUpdateRequest, actor: str) -> UpdatePlan:
    members = working_members(storage, dataset_id)
    removing = set(body.remove_hashes)
    missing = removing - {member.content_sha256.hex() for member in members}
    if missing:
        raise ConflictError(f"Images are no longer in the working dataset: hashes={sorted(missing)}")
    retained = [member for member in members if member.content_sha256.hex() not in removing]
    image_labels: dict[str, list[ImageLabels]] = {}
    descriptors: dict[UUID, RevertLabel] = {}
    all_assets: list[WorkspaceAsset] = []
    all_rows: dict[UUID, AnnotationSetRow] = {}
    for offset in range(0, len(retained), 60):
        hashes = [member.content_sha256.hex() for member in retained[offset:offset + 60]]
        assets, rows = selected_assets(storage, dataset_id, WorkspaceSelection(hashes=hashes, version=None))
        all_assets.extend(assets)
        all_rows.update(rows)
        descriptors.update({identifier: RevertLabel(annotation_set_id=identifier, review_status=row.review_status, metadata=row.metadata)
            for identifier, row in rows.items()})
    image_labels = read_labels(storage, all_assets, all_rows, None)
    by_hash = {member.content_sha256.hex(): member for member in retained}
    schema_ids: list[UUID] = []
    if body.kie_schemas is not None:
        schema_rows = dict(all_rows)
        for identifier in body.annotation_set_ids:
            row = storage.database.annotation_set(identifier)
            if row is None or row.dataset_id != dataset_id:
                raise ConflictError(f"Uploaded labels do not belong to this dataset: annotation_set_id={identifier}")
            schema_rows[identifier] = row
        schema_ids = stage_dataset_schemas(storage, dataset_id, body.update_id, list(schema_rows.values()), body.kie_schemas, actor)
    for identifier in [*body.annotation_set_ids, *schema_ids]:
        row = storage.database.annotation_set_metadata(identifier)
        if row is None or row.dataset_id != dataset_id:
            raise ConflictError(f"Uploaded labels do not belong to this dataset: annotation_set_id={identifier}")
        report = validate_against_dataset(storage.s3, storage.database, AnnotationValidateRequest(
            dataset_id=dataset_id, task=row.task, annotation_format=row.annotation_format,
            landing_key=row.landing_key, original_name=row.original_name), storage.settings.max_annotation_bytes)
        if not report.supported or not report.fits:
            raise AnnotationValidationError(f"Uploaded labels do not match working images: annotation_set_id={identifier}")
        # A stored COCO artifact may include merged older images. Only apply the uploaded image references.
        hashes = report.matched_hashes
        missing_hashes = set(hashes) - by_hash.keys()
        if missing_hashes:
            raise ConflictError(f"Uploaded labels reference removed images: annotation_set_id={identifier}, hashes={sorted(missing_hashes)}")
        assets = [WorkspaceAsset(content_sha256=digest, references=[by_hash[digest].original_name, *([by_hash[digest].original_path] if by_hash[digest].original_path else [])],
            annotation_set_ids=[identifier], task_ids=[]) for digest in hashes]
        imported = read_labels(storage, assets, {identifier: row}, None)
        review = row.review_status if identifier in schema_ids else "pending"
        for digest, entries in imported.items():
            if identifier in schema_ids:
                source_id = UUID(str(row.metadata["schema_source_annotation_set_id"]))
                if not any(entry.annotation_set_id == source_id for entry in image_labels[digest]):
                    continue
                retained_entries = [entry for entry in image_labels[digest] if entry.annotation_set_id != source_id]
            else:
                retained_entries = [entry for entry in image_labels[digest] if entry.task != row.task or
                    descriptors[entry.annotation_set_id].metadata.get("label_scope", "page") != row.metadata.get("label_scope", "page")]
            image_labels[digest] = retained_entries + [entry.model_copy(update={"review_status": review}) for entry in entries]
        descriptors[identifier] = RevertLabel(annotation_set_id=identifier, review_status=review,
            metadata={key: value for key, value in row.metadata.items() if key != "kie_schema_staged"})
    target = [member.model_copy(update={"annotation_set_ids": [entry.annotation_set_id for entry in image_labels[member.content_sha256.hex()]]}) for member in retained]
    used = {identifier for member in target for identifier in member.annotation_set_ids}
    return UpdatePlan(request=body, members=target, labels=[descriptors[identifier] for identifier in used], image_labels=image_labels)


def apply_plan(storage: StorageContext, dataset_id: UUID, update_id: UUID, plan: UpdatePlan, actor: str) -> None:
    from django.db import transaction
    rebuild_tasks(storage, dataset_id, plan.image_labels, f"update/{update_id}", actor)
    plans = prepare_tasks(storage.database.cvat_tasks(dataset_id), plan.image_labels,
        storage.database.cvat_label_aliases(dataset_id))
    with transaction.atomic():
        apply_native_tasks(plans)
        storage.database.replace_workspace(dataset_id, f"@update/{update_id}", plan.members, plan.labels, actor)
        if plan.request.kie_schemas is not None:
            storage.database.set_dataset_kie_schemas(dataset_id, plan.request.kie_schemas.model_dump(mode="json", exclude_none=True))


@router.post("/v1/datasets/{dataset_id}/workspace/updates", response_model=WorkingState)
def apply_update(dataset_id: UUID, body: WorkspaceUpdateRequest, request: Request) -> WorkingState:
    from django.db import transaction
    from cvat.apps.engine import models
    from rest_framework.exceptions import ValidationError as NativeValidationError
    from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict, CapacityUnavailable

    storage = context(request)
    dataset = require_owner(storage, request, dataset_id, min_role="viewer")
    user = current_user(request)
    if user is None or not (user.is_admin or dataset["owner_id"] == user.user_id or storage.database.dataset_member_role(dataset_id, user.user_id) == "editor"):
        raise HTTPException(403, "Only an owner, editor or admin can update working data")
    existing = storage.database.read_workspace_update(body.update_id, dataset_id)
    if existing is not None:
        if UpdatePlan.model_validate(existing["payload"]).request != body:
            raise HTTPException(409, "Update ID already belongs to a different request")
        return resume_update(dataset_id, body.update_id, request)
    if storage.database.working_state(dataset_id).reverting_to is not None:
        raise HTTPException(409, "Finish the pending operation before starting another update")
    try:
        lock = storage.database.wait_for_dataset_version_lock(dataset_id, 30)
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error
    try:
        if storage.database.active_prelabel_run_for_dataset(dataset_id) is not None:
            raise ConflictError("Finish the active prelabel run before updating working data")
        checkpoint_cvat(storage, dataset_id, user.display_name)
        revision = storage.database.workspace_content_revision(dataset_id)
        plan = update_plan(storage, dataset_id, body, user.display_name)
        validate_rebuilds(storage, dataset_id, plan.image_labels)
        rows = storage.database.cvat_tasks(dataset_id)
        # Lock native editors before validating the checkpoint and publishing the pending plan.
        with transaction.atomic():
            list(models.Task.objects.select_for_update().filter(pk__in=[row.task_id for row in rows]).order_by("pk"))
            for row in rows:
                if not row.ready or row.sync_revision != native_task_revision(row.task_id):
                    raise ConflictError(f"CVAT task changed during update preparation; retry: task_id={row.task_id}")
            payload: dict[str, JsonValue] = json.loads(plan.model_dump_json())
            storage.database.store_workspace_update(body.update_id, dataset_id, payload, body.expected_generation, revision)
        apply_plan(storage, dataset_id, body.update_id, plan, user.display_name)
        storage.database.finish_workspace_update(body.update_id, dataset_id, user.user_id)
        return storage.database.working_state(dataset_id)
    except (ConflictError, CapacityConflict) as error:
        raise HTTPException(409, str(error)) from error
    except CapacityUnavailable as error:
        raise HTTPException(503, str(error)) from error
    except (CVATAnnotationError, AnnotationValidationError, ValidationError, NativeValidationError) as error:
        raise HTTPException(422, str(error)) from error
    except ObjectMissingError as error:
        raise HTTPException(404, f"Uploaded label file is unavailable; upload it again: {error}") from error
    except ObjectTooLargeError as error:
        raise HTTPException(413, str(error)) from error
    except ObjectIntegrityError as error:
        raise HTTPException(502, str(error)) from error
    except CVATError as error:
        raise HTTPException(502, str(error)) from error
    finally:
        storage.database.release_dataset_version_lock(lock, dataset_id)


@router.post("/v1/datasets/{dataset_id}/workspace/updates/{update_id}/resume", response_model=WorkingState)
def resume_update(dataset_id: UUID, update_id: UUID, request: Request) -> WorkingState:
    from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict, CapacityUnavailable
    from rest_framework.exceptions import ValidationError as NativeValidationError

    storage = context(request)
    dataset = require_owner(storage, request, dataset_id, min_role="viewer")
    user = current_user(request)
    if user is None or not (user.is_admin or dataset["owner_id"] == user.user_id or storage.database.dataset_member_role(dataset_id, user.user_id) == "editor"):
        raise HTTPException(403, "Only an owner, editor or admin can resume a workspace update")
    lock = storage.database.wait_for_dataset_version_lock(dataset_id, 30)
    try:
        stored = storage.database.read_workspace_update(update_id, dataset_id)
        if stored is None:
            raise ConflictError(f"Workspace update does not exist: update_id={update_id}")
        if stored["completed"]:
            return storage.database.working_state(dataset_id)
        if storage.database.working_state(dataset_id).reverting_to != f"@update/{update_id}":
            raise ConflictError("Another operation owns the working dataset")
        plan = UpdatePlan.model_validate(stored["payload"])
        apply_plan(storage, dataset_id, update_id, plan, user.display_name)
        storage.database.finish_workspace_update(update_id, dataset_id, user.user_id)
        return storage.database.working_state(dataset_id)
    except (ConflictError, CapacityConflict) as error:
        raise HTTPException(409, str(error)) from error
    except CapacityUnavailable as error:
        raise HTTPException(503, str(error)) from error
    except (CVATAnnotationError, NativeValidationError, ValidationError) as error:
        raise HTTPException(422, str(error)) from error
    except CVATError as error:
        raise HTTPException(502, str(error)) from error
    finally:
        storage.database.release_dataset_version_lock(lock, dataset_id)
