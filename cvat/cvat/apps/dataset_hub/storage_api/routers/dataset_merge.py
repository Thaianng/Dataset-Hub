"""Create an independent dataset from two live sources and their saved CVAT labels."""

from collections.abc import Iterator
from contextlib import contextmanager, ExitStack
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from psycopg.errors import UniqueViolation
from pydantic import ValidationError

from storage_api.cvat_annotations import CVATAnnotationError
from storage_api.cvat_client import CVATError, configured_cvat
from storage_api.cvat_sync import checkpoint_cvat, task_revision
from storage_api.dataset_merge import MergePreview, MergeRequest, MergeSources, prepare_merge, write_merge
from storage_api.deps import StorageContext, context, current_user, describe_dataset, require_owner
from storage_api.errors import ConflictError
from storage_api.models import DatasetResponse

router = APIRouter()


@contextmanager
def locked_sources(storage: StorageContext, request: Request, source_ids: list[UUID]) -> Iterator[None]:
    user = current_user(request)
    if user is None or user.dataset_scope is not None:
        raise HTTPException(403, "Merging requires a user account with edit access to both sources")
    with ExitStack() as locks:
        for identifier in sorted(source_ids):
            require_owner(storage, request, identifier, min_role="editor")
            lock = storage.database.try_acquire_dataset_version_lock(identifier)
            if lock is None:
                raise ConflictError(f"Source dataset is busy; wait for its current operation: dataset_id={identifier}")
            locks.callback(storage.database.release_dataset_version_lock, lock, identifier)
            if storage.database.working_state(identifier).reverting_to is not None:
                raise ConflictError(f"Finish the pending workspace operation: dataset_id={identifier}")
            if storage.database.active_prelabel_run_for_dataset(identifier) is not None:
                raise ConflictError(f"Finish prelabeling before merging: dataset_id={identifier}")
            if any(not row.ready for row in storage.database.cvat_tasks(identifier)):
                raise ConflictError(f"Finish creating the CVAT tasks before merging: dataset_id={identifier}")
        for identifier in sorted(source_ids):
            checkpoint_cvat(storage, identifier, user.display_name)
        yield


@router.post("/v1/datasets/merge/preview", response_model=MergePreview)
def preview(body: MergeSources, request: Request) -> MergePreview:
    storage = context(request)
    try:
        with locked_sources(storage, request, body.source_ids):
            with storage.database.comparison_connection() as connection:
                return prepare_merge(connection, body.source_ids)
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error
    except (CVATAnnotationError, ValidationError) as error:
        raise HTTPException(422, str(error)) from error
    except CVATError as error:
        raise HTTPException(502, f"Cannot synchronize the source CVAT annotations: {error}") from error


@router.post("/v1/datasets/merge", response_model=DatasetResponse, status_code=201)
def merge(body: MergeRequest, request: Request) -> DatasetResponse:
    from django.db import transaction
    from cvat.apps.engine import models

    storage = context(request)
    user = current_user(request)
    if user is None or user.dataset_scope is not None:
        raise HTTPException(403, "Merging requires an authenticated user account")
    try:
        with locked_sources(storage, request, body.source_ids):
            existing = storage.database.dataset(body.dataset_id)
            if existing is not None:
                if existing["owner_id"] != user.user_id or existing["metadata"].get("merge_request") != body.model_dump(mode="json"):
                    raise ConflictError("Destination ID already exists with a different merge request")
                return describe_dataset(storage, body.dataset_id)
            tasks = [row for identifier in body.source_ids for row in storage.database.cvat_tasks(identifier)]
            with transaction.atomic():
                list(models.Task.objects.select_for_update().filter(pk__in=[row.task_id for row in tasks]).order_by("pk"))
                client = configured_cvat() if tasks else None
                for row in tasks:
                    if row.sync_revision != task_revision(client.task(row.task_id), client.jobs(row.task_id)):
                        raise ConflictError(f"Saved CVAT annotations changed; preview again: task_id={row.task_id}")
                with storage.database.comparison_connection() as connection:
                    snapshot = prepare_merge(connection, body.source_ids)
                    if {source.dataset_id: source.working_content_revision for source in snapshot.sources} != body.expected_revisions:
                        raise ConflictError("Source data changed since preview; preview again before merging")
                    write_merge(connection, body, user.user_id, user.display_name)
        return describe_dataset(storage, body.dataset_id)
    except UniqueViolation as error:
        raise HTTPException(409, f"Destination ID or slug already exists: slug={body.slug}, constraint={error.diag.constraint_name}") from error
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error
    except (CVATAnnotationError, ValidationError) as error:
        raise HTTPException(422, str(error)) from error
    except CVATError as error:
        raise HTTPException(502, f"Cannot synchronize the source CVAT annotations: {error}") from error
