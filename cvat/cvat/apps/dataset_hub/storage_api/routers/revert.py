"""Revert live data to a frozen version while preserving every frozen release."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from storage_api.native_database import NativeDatabaseRoute
from pydantic import ValidationError

from storage_api.cvat_annotations import CVATAnnotationError
from storage_api.cvat_client import CVATError
from storage_api.cvat_revert import prepare_tasks, apply_native_tasks
from storage_api.cvat_rebuild import rebuild_tasks, validate_rebuilds
from storage_api.deps import context, current_user, require_owner
from storage_api.errors import ConflictError
from storage_api.revert_models import RevertLabel, RevertMember, RevertRequest, WorkingState
from storage_api.routers.asset_workspace import selected_assets, read_labels, frozen_reference_rows
from storage_api.routers.versions import _require_version_by_dataset, _read_version_table
from storage_api.workspace_models import ImageLabels, WorkspaceSelection
from storage_api.version_content import read_manifest
from storage_client.kie_schema import DatasetKieSchemas

router = APIRouter(route_class=NativeDatabaseRoute)


class WorkingAccess(WorkingState):
    can_edit: bool


@router.get("/v1/datasets/{dataset_id}/working-state", response_model=WorkingAccess)
def working_state(dataset_id: UUID, request: Request) -> WorkingAccess:
    storage = context(request)
    dataset = require_owner(storage, request, dataset_id, min_role="viewer")
    user = current_user(request)
    can_edit = user is not None and (user.is_admin or dataset["owner_id"] == user.user_id or storage.database.dataset_member_role(dataset_id, user.user_id) == "editor")
    return WorkingAccess(**storage.database.working_state(dataset_id).model_dump(), can_edit=can_edit)


@router.post("/v1/datasets/{dataset_id}/versions/{dataset_version}/revert", response_model=WorkingState)
def revert_workspace(dataset_id: UUID, dataset_version: str, body: RevertRequest, request: Request) -> WorkingState:
    from django.db import transaction
    from rest_framework.exceptions import ValidationError as NativeValidationError
    from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict, CapacityUnavailable

    storage = context(request)
    dataset = require_owner(storage, request, dataset_id, min_role="viewer")
    user = current_user(request)
    if user is None or not (user.is_admin or dataset["owner_id"] == user.user_id):
        raise HTTPException(403, "Only the dataset owner or an admin can discard working changes")
    if body.confirm_version != dataset_version:
        raise HTTPException(422, "Type the exact version name to confirm replacing working data")
    source = _require_version_by_dataset(storage, dataset_id, dataset_version)
    schemas = read_manifest(storage.s3, source["manifest_uri"]).get("kie_schemas")
    restored_schemas = None if schemas is None else DatasetKieSchemas.model_validate(schemas).model_dump(mode="json", exclude_none=True)
    lock = storage.database.try_acquire_dataset_version_lock(dataset_id)
    if lock is None:
        raise HTTPException(409, "Dataset has an active annotation or version operation; wait for it to finish")
    try:
        if storage.database.active_prelabel_run_for_dataset(dataset_id) is not None:
            raise HTTPException(409, "Finish the active prelabel run before reverting")
        members = [RevertMember.model_validate(row) for row in _read_version_table(storage, source).to_pylist()]
        image_labels: dict[str, list[ImageLabels]] = {}
        descriptors: dict[UUID, RevertLabel] = {}
        for offset in range(0, len(members), 60):
            hashes = [member.content_sha256.hex() for member in members[offset:offset + 60]]
            assets, rows = selected_assets(storage, dataset_id, WorkspaceSelection(hashes=hashes, version=dataset_version))
            image_labels.update(read_labels(storage, assets, rows, frozen_reference_rows(storage, dataset_id, dataset_version, rows)))
            descriptors.update({identifier: RevertLabel(annotation_set_id=identifier, review_status=row.review_status, metadata=row.metadata)
                for identifier, row in rows.items()})
        if storage.database.working_state(dataset_id).reverting_to is None:
            validate_rebuilds(storage, dataset_id, image_labels)
        storage.database.begin_revert(dataset_id, dataset_version, body.expected_generation)
        rebuild_tasks(storage, dataset_id, image_labels, f"revert/{dataset_version}/{body.expected_generation}", user.display_name)
        plans = prepare_tasks(storage.database.cvat_tasks(dataset_id), image_labels, storage.database.cvat_label_aliases(dataset_id))
        # A failed cross-database operation remains locked and can be explicitly resumed.
        with transaction.atomic():
            apply_native_tasks(plans)
            storage.database.replace_workspace(dataset_id, dataset_version, members, list(descriptors.values()), user.display_name)
            storage.database.set_dataset_kie_schemas(dataset_id, restored_schemas)
        return storage.database.finish_revert(dataset_id, dataset_version, user.user_id)
    except (ConflictError, CapacityConflict) as error:
        raise HTTPException(409, str(error)) from error
    except CapacityUnavailable as error:
        raise HTTPException(503, str(error)) from error
    except CVATError as error:
        raise HTTPException(502, str(error)) from error
    except (CVATAnnotationError, ValidationError, NativeValidationError) as error:
        raise HTTPException(422, str(error)) from error
    finally:
        storage.database.release_dataset_version_lock(lock, dataset_id)
