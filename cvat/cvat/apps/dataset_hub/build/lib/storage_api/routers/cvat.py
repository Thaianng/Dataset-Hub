"""Dataset-owned CVAT tasks; serialize provisioning with version checkpoints."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from storage_api.coco_to_labelstudio import CocoCategory, CocoDocument, CocoImage
from storage_api.cvat_revert import ImageCOCO
from storage_api.routers.asset_workspace import read_labels
from storage_api.cvat_content import ensure_content_attributes
from storage_api.cvat_annotations import CVATAnnotationError, CVATAnnotations, CVATDataMeta, coco_to_shapes, frame_hash
from storage_api.cvat_client import CVATError, configured_cvat
from storage_api.db.annotations import AnnotationSetRow
from storage_api.db.cvat import CVATProjectRow, CVATTaskAccess, CVATTaskRow
from storage_api.cvat_projects import ensure_project
from storage_api.deps import StorageContext, actor_name, context, current_user, require_owner

router = APIRouter()


@router.get("/v1/cvat/access", response_model=list[CVATTaskAccess])
def task_access(request: Request) -> list[CVATTaskAccess]:
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=403, detail="CVAT access requires an authenticated user")
    return context(request).database.cvat_task_access(user.user_id)


class ProvisionCVATRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    task: str
    labels: list[str]
    capacity: int = Field(gt=0, le=1000)


def load_documents(storage: StorageContext, dataset_id: UUID, task: str, hashes: list[str]) -> tuple[list[CocoDocument], dict[str, str]]:
    """Assign the exact working labels, including unreviewed imports, to CVAT."""
    assets = storage.database.workspace_assets(dataset_id, hashes)
    descriptors: dict[UUID, AnnotationSetRow] = {}
    for identifier in {value for asset in assets for value in asset.annotation_set_ids}:
        descriptor = storage.database.annotation_set_metadata(identifier)
        if descriptor is None:
            raise CVATAnnotationError(f"Working annotation disappeared: annotation_set_id={identifier}")
        descriptors[identifier] = descriptor
    documents: list[CocoDocument] = []
    for digest, entries in read_labels(storage, assets, descriptors, None).items():
        for entry in entries:
            if entry.task != task:
                continue
            if entry.annotation_format != "coco":
                raise CVATAnnotationError(f"CVAT assignment requires COCO shapes: format={entry.annotation_format}")
            parsed = ImageCOCO.model_validate(entry.label)
            documents.append(CocoDocument(images=[CocoImage(id=0, file_name=digest)],
                annotations=[value.model_copy(update={"image_id": 0, "category_id": index}) for index, value in enumerate(parsed.annotations)],
                categories=[CocoCategory(id=index, name=value.category_name) for index, value in enumerate(parsed.annotations)]))
    return documents, {digest: digest for digest in hashes}


def finish_task(storage: StorageContext, row: CVATTaskRow) -> None:
    client = configured_cvat()
    hashes = storage.database.cvat_task_assets(row.task_id)
    if row.request_id is None:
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
    else:
        request_id = row.request_id
    client.wait_for_request(request_id)
    meta = CVATDataMeta.model_validate_json(client.request("GET", f"tasks/{row.task_id}/data/meta", None).content)
    documents, references = load_documents(storage, row.dataset_id, row.task, [frame_hash(frame.name) for frame in meta.frames])
    text_categories = {category.name for document in documents for category in document.categories
        if any(annotation.category_id == category.id and annotation.text is not None for annotation in document.annotations)}
    attributes = ensure_content_attributes(row.task_id, text_categories)
    shapes = coco_to_shapes(documents, references, meta.frames, {label.name: label.id for label in client.labels(row.task_id)}, row.task, attributes)
    existing = CVATAnnotations.model_validate_json(client.request("GET", f"tasks/{row.task_id}/annotations", None).content)
    if existing.shapes or existing.tags or existing.tracks:
        raise CVATError(f"CVAT task {row.task_id} already contains annotations but provisioning is unfinished; reconcile its saved annotations before retrying to avoid overwriting work")
    client.put_annotations(row.task_id, shapes)
    storage.database.finish_cvat_upload(row.task_id)


@router.get("/v1/datasets/{dataset_id}/cvat/tasks", response_model=list[CVATTaskRow])
def list_tasks(dataset_id: UUID, request: Request) -> list[CVATTaskRow]:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    return storage.database.cvat_tasks(dataset_id)


@router.post("/v1/datasets/{dataset_id}/cvat/provision", response_model=list[CVATTaskRow], status_code=201)
def provision(dataset_id: UUID, body: ProvisionCVATRequest, request: Request) -> list[CVATTaskRow]:
    storage = context(request)
    dataset = require_owner(storage, request, dataset_id)
    user = current_user(request)
    if user is None:
        raise HTTPException(status_code=403, detail="A user identity is required")
    cvat_user_id = storage.database.cvat_user_id(user.user_id)
    if cvat_user_id is None:
        raise HTTPException(status_code=409, detail="Link your CVAT account before creating annotation tasks")
    if body.task not in {"object-detection", "zero-shot-object-detection", "image-segmentation"}:
        raise HTTPException(status_code=422, detail=f"CVAT COCO exchange does not support task={body.task!r}")
    lock = storage.database.try_acquire_dataset_version_lock(dataset_id)
    if lock is None:
        raise HTTPException(status_code=409, detail="Dataset has an active annotation or version operation")
    try:
        rows = storage.database.cvat_tasks(dataset_id)
        unfinished = [row for row in rows if not row.ready]
        if unfinished:
            ensure_project(storage, dataset_id, dataset["slug"], body.labels)
            for row in unfinished:
                finish_task(storage, row)
        else:
            hashes = storage.database.cvat_pending_assets(dataset_id, body.task, body.capacity)
            if hashes:
                documents, references = load_documents(storage, dataset_id, body.task, [value.hex() for value in hashes])
                labels = sorted(set(body.labels) | {category.name for document in documents for category in document.categories})
                if not labels or any(not label.strip() for label in labels):
                    raise CVATAnnotationError("Specify non-empty label names in the dataset Labeling tab, or upload COCO categories before creating CVAT tasks")
                # Validate geometry before creating any remote resource.
                dimensions = storage.database.image_dimensions(hashes)
                from storage_api.cvat_annotations import CVATFrame
                frames = [CVATFrame(name=value.hex(), width=dimensions[value.hex()][0], height=dimensions[value.hex()][1]) for value in hashes]
                coco_to_shapes(documents, references, frames, {label: index for index, label in enumerate(labels)}, body.task, {label: index for index, label in enumerate(labels)})
                title = f"{dataset['slug']} / {body.task} / {len(rows) + 1}"
                project = ensure_project(storage, dataset_id, dataset["slug"], labels)
                task = configured_cvat().create_task(title, project.project_id, cvat_user_id)
                storage.database.create_cvat_task(task.id, dataset_id, body.task, title, actor_name(request), hashes)
                row = next(row for row in storage.database.cvat_tasks(dataset_id) if row.task_id == task.id)
                finish_task(storage, row)
            elif rows:
                ensure_project(storage, dataset_id, dataset["slug"], [])
        return storage.database.cvat_tasks(dataset_id)
    except CVATAnnotationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except CVATError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    finally:
        storage.database.release_dataset_version_lock(lock, dataset_id)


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
