"""Dataset-owned CVAT tasks; serialize provisioning with version checkpoints."""

from storage_api.models import TaskName
from storage_api.task_contracts import CVAT_FORMATS
import logging
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from storage_api.native_database import NativeDatabaseRoute
from pydantic import BaseModel, ConfigDict, Field

from storage_api.coco_document import CocoAnnotation, CocoCategory, CocoDocument, CocoImage
from storage_api.cvat_revert import native_meta
from storage_api.cvat_revert import apply_label_aliases, editable_image_labels, entry_definitions, image_label_document
from storage_api.workspace_models import ImageLabels
from storage_api.routers.asset_workspace import read_labels
from storage_api.cvat_content import ensure_content_attributes, ensure_custom_attributes
from storage_api.cvat_attributes import AttributeDefinition, specs_by_name
from storage_api.cvat_annotations import CVATAnnotationError, CVATAnnotations, CVATDataMeta, coco_to_annotations, frame_hash
from storage_api.cvat_client import CVATConnector, CVATError, configured_cvat
from storage_api.db.annotations import AnnotationSetRow
from storage_api.db.cvat import CVATProjectRow, CVATTaskAccess, CVATTaskRow
from storage_api.cvat_projects import ensure_project
from storage_api.cvat_assignment_delete import delete_saved_assignment
from storage_api.deps import StorageContext, actor_name, context, current_user, require_owner, require_image_dataset
from storage_api.errors import ConflictError
from storage_api.cvat_provision_labels import ProvisionLabelOptions, label_options, validate_label_names, builtin_labels, kie_field_names, declared_classes, CLOSED_SET_EXEMPT

router = APIRouter(route_class=NativeDatabaseRoute)


@router.get("/v1/datasets/{dataset_id}/cvat/label-options", response_model=ProvisionLabelOptions)
def provision_label_options(dataset_id: UUID, request: Request) -> ProvisionLabelOptions:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    try:
        return label_options(storage, dataset_id)
    except CVATError as error:
        raise HTTPException(502, str(error)) from error


@router.get("/v1/cvat/access", response_model=list[CVATTaskAccess])
def task_access(request: Request) -> list[CVATTaskAccess]:
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=403, detail="CVAT access requires an authenticated user")
    return context(request).database.cvat_task_access(user.user_id)


class ProvisionCVATRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    task: TaskName
    labels: list[str]
    capacity: int = Field(gt=0, le=1000)


class DeleteCVATAssignmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    deleted_tasks: int
    deleted_project: bool


def load_documents(
    storage: StorageContext, dataset_id: UUID, task: str, hashes: list[str],
) -> tuple[list[CocoDocument], dict[str, str], list[str], dict[str, list[AttributeDefinition]]]:
    """Assign the exact working labels, including unreviewed imports, to CVAT, with their attribute definitions."""
    assets = storage.database.workspace_assets(dataset_id, hashes)
    descriptors: dict[UUID, AnnotationSetRow] = {}
    for identifier in {value for asset in assets for value in asset.annotation_set_ids}:
        descriptor = storage.database.annotation_set_metadata(identifier)
        if descriptor is None:
            raise CVATAnnotationError(f"Working annotation disappeared: annotation_set_id={identifier}")
        descriptors[identifier] = descriptor
    documents: list[CocoDocument] = []
    scopes: set[str] = {task}
    chosen: list[ImageLabels] = []
    for digest, entries in read_labels(storage, assets, descriptors, None).items():
        for entry in editable_image_labels(entries):
            documents.append(image_label_document(entry, digest))
            scopes.add(entry.task)
            chosen.append(entry)
    documents = apply_label_aliases(documents, storage.database.cvat_label_aliases(dataset_id))
    return documents, {digest: digest for digest in hashes}, sorted(scopes), entry_definitions(chosen)


logger = logging.getLogger(__name__)


def discard_failed_upload(task_id: int) -> bool:
    """Detach the empty data a failed CVAT upload leaves behind so the images can be attached again.

    CVAT refuses a second data upload once a task has a data record, and a failed upload
    (for example when the media cache dropped its connection) keeps that record with no
    frames. Returns False when the task already has frames: those need a human decision.
    """
    from cvat.apps.engine.models import Task
    from django.db import transaction

    with transaction.atomic():
        task = Task.objects.select_for_update().get(pk=task_id)
        data = task.data
        if data is None:
            return True
        if data.size or task.segment_set.exists() or data.images.exists():
            return False
        # Task.data cascades, so unlink the task before deleting the empty data record.
        task.data = None
        task.save(update_fields=["data"])
        data.delete()
    return True


# CVAT's import worker runs each job in a forked process. When that process dies (a segfault in a native
# library, an OOM kill) the request fails with this message although the images are fine, so attach them again.
WORKER_CRASH = "Work-horse terminated unexpectedly"
UPLOAD_ATTEMPTS = 3


def attach_images(storage: StorageContext, client: CVATConnector, row: CVATTaskRow, hashes: list[bytes]) -> str:
    """Request id of the task's image upload: the persisted one, or a new one after a failed upload."""
    if row.request_id is not None:
        status = client.request_status(row.request_id)
        if status is None or status.status == "failed":
            reason = "expired" if status is None else status.message
            if not discard_failed_upload(row.task_id):
                raise CVATError(f"CVAT task {row.task_id} upload failed ({reason}) but the task already has frames; "
                                "inspect or delete the task before retrying")
            logger.warning("Retrying a failed CVAT upload", extra={"task_id": row.task_id, "request_id": row.request_id})
            storage.database.clear_cvat_request(row.task_id)
            row = row.model_copy(update={"request_id": None})
    if row.request_id is not None:
        return row.request_id
    if client.task(row.task_id).data is not None:
        raise CVATError(f"CVAT task {row.task_id} has data but no persisted upload request; inspect it before retrying")
    binding = client.cloud_binding()
    keys: list[str] = []
    for content_hash in hashes:
        blob = storage.database.blob(content_hash)
        if blob is None:
            raise CVATError(f"Hub image disappeared: content_sha256={content_hash.hex()}")
        if blob.s3_bucket != binding.bucket or not blob.s3_key.startswith(binding.prefix):
            raise CVATError(f"Hub image is outside the fixed cloud storage: bucket={blob.s3_bucket}, key={blob.s3_key}")
        keys.append(blob.s3_key)
    request_id = client.attach_cloud_images(row.task_id, binding.id, keys)
    storage.database.set_cvat_request(row.task_id, request_id)
    return request_id


def upload_task_images(storage: StorageContext, client: CVATConnector, row: CVATTaskRow, hashes: list[bytes]) -> None:
    for attempt in range(1, UPLOAD_ATTEMPTS + 1):
        request_id = attach_images(storage, client, row, hashes)
        row = row.model_copy(update={"request_id": request_id})
        try:
            client.wait_for_request(request_id)
            return
        except CVATError as error:
            if WORKER_CRASH not in str(error) or attempt == UPLOAD_ATTEMPTS:
                raise
            logger.warning("CVAT worker crashed while creating a task; attaching the images again",
                extra={"task_id": row.task_id, "request_id": request_id, "attempt": attempt})


BOX_TASKS = frozenset({"object-detection", "image-segmentation"})


def finish_task(storage: StorageContext, row: CVATTaskRow) -> None:
    client = configured_cvat()
    hashes = storage.database.cvat_task_assets(row.task_id)
    upload_task_images(storage, client, row, hashes)
    # Images already corrected in this dataset are shown corrected before any label lands on them.
    from cvat.apps.dataset_hub.frame_orientation import sync_task_orientations
    sync_task_orientations(storage, row.dataset_id, row.task_id)
    meta = native_meta(row.task_id)
    documents, references, label_tasks, definitions = load_documents(storage, row.dataset_id, row.task, [frame_hash(frame.name) for frame in meta.frames])
    text_categories = {category.name for document in documents for category in document.categories
        if any(annotation.category_id == category.id and annotation.text is not None for annotation in document.annotations)}
    from storage_api.cvat_fields import document_keys, ensure_native_fields
    from storage_api.cvat_content import content_attributes, named_fields, unused_classes
    ensure_native_fields(row.task_id, document_keys(documents))
    labels = client.labels(row.task_id)
    if text_categories and set(label_tasks) <= BOX_TASKS:
        # Boxes here carry text, so a class nobody has drawn yet gets the text field too. Classes that tag whole
        # images must not: their tags hold no text.
        present = content_attributes(labels)
        text_categories |= unused_classes([label for label in labels if label.name not in present])
    fields = named_fields(labels)
    attributes = ensure_content_attributes(row.task_id, text_categories | set(fields) | {"KIE", "QA", "OCR"})
    labels = ensure_custom_attributes(row.task_id, definitions)
    converted = coco_to_annotations(documents, references, meta.frames, {label.name: label.id for label in labels}, row.task,
                                    attributes, fields, specs_by_name(labels))
    existing = CVATAnnotations.model_validate_json(client.request("GET", f"tasks/{row.task_id}/annotations", None).content)
    if existing.shapes or existing.tags or existing.tracks:
        expected = converted.model_dump(exclude={"version"}, exclude_none=True)
        actual = existing.model_dump(exclude={"version"}, exclude_none=True)
        for rows in (expected, actual):
            for kind in ("shapes", "tags"):
                for item in rows[kind]:
                    item.pop("id", None)
        if actual != expected:
            raise CVATError(f"CVAT task {row.task_id} contains different annotations while provisioning is unfinished")
    elif converted.shapes or converted.tags:
        client.request("PUT", f"tasks/{row.task_id}/annotations", converted.model_dump(mode="json", exclude_none=True))
    with storage.database.comparison_connection() as connection:
        connection.execute("UPDATE cvat_tasks SET label_tasks=%s WHERE task_id=%s", (label_tasks, row.task_id))
    storage.database.finish_cvat_upload(row.task_id)


class LabelAliases(BaseModel):
    """source class name -> CVAT class it is shown as, or None to leave those boxes out of CVAT."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    aliases: dict[str, str | None]


@router.get("/v1/datasets/{dataset_id}/cvat/label-aliases", response_model=LabelAliases)
def get_label_aliases(dataset_id: UUID, request: Request) -> LabelAliases:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    return LabelAliases(aliases=storage.database.cvat_label_aliases(dataset_id))


@router.put("/v1/datasets/{dataset_id}/cvat/label-aliases", response_model=LabelAliases)
def put_label_aliases(dataset_id: UUID, body: LabelAliases, request: Request) -> LabelAliases:
    """Replace the dataset's aliases. Targets must be classes of the CVAT project, never another alias."""
    storage = context(request)
    require_owner(storage, request, dataset_id)
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=403, detail="A user identity is required")
    for source, target in body.aliases.items():
        if not source.strip() or source != source.strip() or target == source or (target is not None and target != target.strip()):
            raise HTTPException(status_code=422, detail=f"Alias {source!r} -> {target!r} must use trimmed, different names")
        if target in body.aliases:
            raise HTTPException(status_code=422, detail=f"Alias target {target!r} is itself aliased; point {source!r} at the final class")
    project = storage.database.cvat_project(dataset_id)
    classes = {label.name for label in configured_cvat().project_labels(project.project_id)} if project is not None else set()
    missing = sorted({target for target in body.aliases.values() if target is not None} - classes)
    if missing:
        raise HTTPException(status_code=422, detail=f"Alias targets are not classes of the CVAT project: {missing}")
    previous = storage.database.cvat_label_aliases(dataset_id)
    storage.database.replace_cvat_label_aliases(dataset_id, body.aliases, actor_name(request))
    storage.database.record_audit(user.user_id, "cvat.label_aliases_updated", dataset_id,
        {"before": previous, "after": body.aliases})
    return LabelAliases(aliases=storage.database.cvat_label_aliases(dataset_id))


@router.get("/v1/datasets/{dataset_id}/cvat/tasks", response_model=list[CVATTaskRow])
def list_tasks(dataset_id: UUID, request: Request) -> list[CVATTaskRow]:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    return storage.database.cvat_tasks(dataset_id)


@router.delete("/v1/datasets/{dataset_id}/cvat/assignment", response_model=DeleteCVATAssignmentResponse)
def delete_assignment(dataset_id: UUID, request: Request) -> DeleteCVATAssignmentResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    from storage_api.routers.workforce_planning import require_manager
    require_manager(dataset_id, request)
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=403, detail="A user identity is required")
    lock = storage.database.try_acquire_dataset_version_lock(dataset_id)
    if lock is None:
        raise HTTPException(status_code=409, detail="Dataset has an active annotation or version operation")
    try:
        if storage.database.working_state(dataset_id).reverting_to is not None:
            raise HTTPException(409, "Finish the pending dataset update or revert before deleting assignments")
        with storage.database.comparison_connection() as connection:
            connection.execute("DELETE FROM cvat_provision_runs WHERE dataset_id=%s", (dataset_id,))
        deleted_tasks, deleted_project = delete_saved_assignment(storage, dataset_id, actor_name(request))
        storage.database.record_audit(user.user_id, "cvat.assignment_deleted", dataset_id, {
            "deleted_tasks": deleted_tasks,
            "deleted_project": deleted_project,
        })
        return DeleteCVATAssignmentResponse(deleted_tasks=deleted_tasks, deleted_project=deleted_project)
    except (CVATError, CVATAnnotationError) as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    finally:
        try:
            if storage.database.cvat_assignment_deletion(dataset_id) == "saving":
                with storage.database.comparison_connection() as connection:
                    connection.execute("DELETE FROM cvat_assignment_deletions WHERE dataset_id=%s AND phase='saving'", (dataset_id,))
        finally:
            storage.database.release_dataset_version_lock(lock, dataset_id)


@router.post("/v1/datasets/{dataset_id}/cvat/provision", response_model=list[CVATTaskRow], status_code=201)
def provision(dataset_id: UUID, body: ProvisionCVATRequest, request: Request) -> list[CVATTaskRow]:
    storage = context(request)
    dataset = require_owner(storage, request, dataset_id)
    from cvat.apps.engine.models import HubDatasetEngagement
    require_image_dataset(storage, dataset_id, "Giao việc gán nhãn CVAT")
    if HubDatasetEngagement.objects.filter(dataset_id=dataset_id, closed_at=None).exists():
        raise HTTPException(409, "Create jobs from the partner portal for this active engagement")
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=403, detail="A user identity is required")
    cvat_user_id = storage.database.cvat_user_id(user.user_id)
    if cvat_user_id is None:
        raise HTTPException(status_code=409, detail="Link your CVAT account before creating annotation tasks")
    if body.task not in CVAT_FORMATS:
        raise HTTPException(status_code=422, detail=f"CVAT COCO exchange does not support task={body.task!r}")
    lock = storage.database.try_acquire_dataset_version_lock(dataset_id)
    if lock is None:
        raise HTTPException(status_code=409, detail="Dataset has an active annotation or version operation")
    try:
        if storage.database.cvat_assignment_deletion(dataset_id) is not None:
            raise HTTPException(409, "Assignment deletion is pending; resume Xóa phân công before creating tasks")
        with storage.database.comparison_connection() as connection:
            running = connection.execute("SELECT 1 FROM cvat_provision_runs WHERE dataset_id=%s AND state='queued'", (dataset_id,)).fetchone()
        if running:
            raise HTTPException(409, "Full-dataset job creation is already running")
        from storage_api.cvat_projects import reconcile_missing_tasks
        reconcile_missing_tasks(storage, dataset_id)
        validate_label_names(storage, dataset_id, body.task, body.labels)
        ensure_project(storage, dataset_id, dataset["slug"], body.labels, kie_field_names(body.task, body.labels))
        hashes = storage.database.cvat_pending_assets(dataset_id, body.task, body.capacity)
        provision_batch(storage, dataset_id, dataset["slug"], body.task, body.labels, hashes, cvat_user_id, actor_name(request))
        return storage.database.cvat_tasks(dataset_id)
    except ConflictError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except CVATAnnotationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except CVATError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    finally:
        storage.database.release_dataset_version_lock(lock, dataset_id)


def provision_batch(storage: StorageContext, dataset_id: UUID, slug: str, task_type: str, labels_requested: list[str], hashes: list[bytes], cvat_user_id: int, actor: str) -> None:
    """Provision one durable batch while the caller holds the dataset lock."""
    from storage_api.cvat_projects import ensure_provision_project
    rows = storage.database.cvat_tasks(dataset_id)
    unfinished = [row for row in rows if not row.ready]
    fields = kie_field_names(task_type, labels_requested)
    if unfinished:
        ensure_provision_project(storage, dataset_id, slug, labels_requested, fields)
        for row in unfinished:
            finish_task(storage, row)
    else:
        if hashes:
            documents, references, label_tasks, definitions = load_documents(storage, dataset_id, task_type, [value.hex() for value in hashes])
            project = storage.database.cvat_project(dataset_id)
            configured = configured_cvat().project_labels(project.project_id) if project is not None else []
            found = {category.name for document in documents for category in document.categories}
            existing = {label.name for label in configured}
            known = set(builtin_labels(task_type)) | set(labels_requested)
            # The first task fixes the class list, so it takes the classes of every label file and not only those of
            # its own few images. Until then the project holds at most the classes named in this very request.
            starting = not rows and existing <= known
            known |= existing
            if starting and task_type not in CLOSED_SET_EXEMPT:
                known |= declared_classes(storage, dataset_id)
            unknown = sorted(found - known)
            if not starting and configured and unknown and task_type not in CLOSED_SET_EXEMPT:
                # An agreed class list is not extended by stray prelabel names such as a table column heading.
                raise CVATAnnotationError(f"Prelabel classes are not in the CVAT project: {', '.join(repr(name) for name in unknown)}. "
                    "Map each to an existing class (or to none) in the dataset's CVAT label aliases, "
                    "or add it as a new class in the \"Lớp nhãn\" field of the job creation form")
            labels = sorted(known | found)
            if not labels or any(not label.strip() for label in labels):
                raise CVATAnnotationError("Specify non-empty label names in the dataset Labeling tab, or upload COCO categories before creating CVAT tasks")
            # Validate geometry before creating any remote resource.
            dimensions = storage.database.image_dimensions(hashes)
            orientations = storage.database.image_orientations(dataset_id, hashes)
            from storage_api.cvat_annotations import CVATFrame
            from storage_api.image_orientation import mapping
            frames = [CVATFrame(name=value.hex(), orientation=orientations.get(value.hex(), 1),
                width=(size := mapping(orientations.get(value.hex(), 1), *dimensions[value.hex()]).output_size)[0], height=size[1])
                for value in hashes]
            coco_to_annotations(documents, references, frames, {label: index for index, label in enumerate(labels)}, task_type,
                {label: index for index, label in enumerate(labels)}, {},
                {name: {item.name: (index, item) for index, item in enumerate(items)} for name, items in definitions.items()})
            title = f"{slug} / {task_type} / {len(rows) + 1}"
            project = ensure_provision_project(storage, dataset_id, slug, labels, fields)
            task = configured_cvat().create_task(title, project.project_id, cvat_user_id)
            storage.database.create_cvat_task(task.id, dataset_id, task_type, title, actor, hashes, label_tasks)
            row = next(row for row in storage.database.cvat_tasks(dataset_id) if row.task_id == task.id)
            finish_task(storage, row)
        elif rows:
            ensure_provision_project(storage, dataset_id, slug, [])


@router.post("/v1/datasets/{dataset_id}/cvat/project", response_model=CVATProjectRow)
def reconcile_project(dataset_id: UUID, request: Request) -> CVATProjectRow:
    storage = context(request)
    dataset = require_owner(storage, request, dataset_id)
    lock = storage.database.try_acquire_dataset_version_lock(dataset_id)
    if lock is None:
        raise HTTPException(status_code=409, detail="Dataset has an active annotation or version operation")
    try:
        return ensure_project(storage, dataset_id, dataset["slug"], [])
    except CVATError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    finally:
        storage.database.release_dataset_version_lock(lock, dataset_id)
