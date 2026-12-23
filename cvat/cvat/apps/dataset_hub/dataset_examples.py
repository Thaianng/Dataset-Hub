"""Example library ("thư viện mẫu"): a dataset points at another Hub dataset whose labelled pages show its
annotators how each label is drawn and transcribed.

The example dataset is an ordinary dataset, uploaded and labelled through the usual flows. This module only
links the two and gives readers of the target dataset (Hub administrators, its owner, and members of a partner
with an active engagement on it) a read-only view of the example dataset's current images and labels.
"""

import io
import re
import threading
from collections import OrderedDict
from uuid import UUID

from django.http import HttpResponse
from PIL import Image, ImageOps
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from cvat.apps.dataset_hub import audit
from cvat.apps.dataset_hub.viewing_guard import restricted_account
from cvat.apps.dataset_hub.partner_views import administrator, hub_application
from cvat.apps.engine.models import HubDatasetEngagement, HubDatasetExampleLink, HubPartnerMember, Label

MAX_PAGES = 2_000
MAX_IMAGE_BYTES = 64 * 1024 * 1024
PREVIEW_SIDE = 1600
HASH = re.compile(r"[0-9a-f]{64}")
_cache: "OrderedDict[tuple[str, int, int], dict[str, dict[str, object]]]" = OrderedDict()
_cache_lock = threading.Lock()


class LinkDraft(serializers.Serializer):
    example_dataset_id = serializers.UUIDField(allow_null=True)


def storage():
    return hub_application.state.storage


def can_read(request: Request, dataset_id: UUID) -> bool:
    if administrator(request):
        return True
    database = storage().database
    user = database.resolve_cvat_user(request.user.pk)
    if user is None:
        return False
    dataset = database.dataset(dataset_id)
    if dataset is not None and dataset.get("owner_id") == user.user_id:
        return True
    partners = HubPartnerMember.objects.filter(user_id=request.user.pk, user__is_active=True).values("partner_id")
    return HubDatasetEngagement.objects.filter(dataset_id=dataset_id, closed_at=None, partner_id__in=partners).exists()


def require_read(request: Request, dataset_id: UUID) -> None:
    # Unreadable and missing look the same, so the library does not reveal which datasets exist.
    if not can_read(request, dataset_id):
        raise NotFound("Example library not found")


def dataset_labels(dataset_id: UUID) -> set[str] | None:
    project = storage().database.cvat_project(dataset_id)
    if project is None:
        return None
    # Compared case-insensitively, as the annotation page passes its own spelling of the label.
    return {name.casefold() for name in
        Label.objects.filter(project_id=project.project_id, parent=None).values_list("name", flat=True)}


def example_assets(example_id: UUID) -> list[dict[str, object]]:
    with storage().database.comparison_connection() as db:
        rows = db.execute("""
            SELECT encode(a.content_sha256, 'hex'), min(a.original_name), i.width, i.height, b.s3_bucket, b.s3_key, b.mime
            FROM image_aliases a JOIN blobs b USING (content_sha256) JOIN display_images i USING (content_sha256)
            WHERE a.dataset_id = %s AND a.superseded_by IS NULL AND a.discarded_at IS NULL AND b.status = 'active'
            GROUP BY a.content_sha256, i.width, i.height, b.s3_bucket, b.s3_key, b.mime
            ORDER BY min(a.original_name) LIMIT %s""", (example_id, MAX_PAGES)).fetchall()
    return [{"hash": row[0], "name": row[1], "width": row[2], "height": row[3], "bucket": row[4], "key": row[5],
        "mime": row[6]} for row in rows]


def page_boxes(document: object) -> dict[str, list[dict[str, object]]]:
    """Boxes per image of one COCO document: pixel [x, y, w, h], category name and transcription."""
    images = {image.id: image.file_name for image in document.images}
    categories = {category.id: category.name for category in document.categories}
    result: dict[str, list[dict[str, object]]] = {}
    for annotation in document.annotations:
        if annotation.image_id not in images or annotation.category_id not in categories:
            continue
        if annotation.bbox is not None:
            box = [float(value) for value in annotation.bbox]
        elif isinstance(annotation.segmentation, list) and annotation.segmentation:
            xs = [value for polygon in annotation.segmentation for value in polygon[0::2]]
            ys = [value for polygon in annotation.segmentation for value in polygon[1::2]]
            box = [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]
        else:
            continue
        label = annotation.document_annotation.key if annotation.document_annotation is not None else \
            categories[annotation.category_id]
        result.setdefault(images[annotation.image_id], []).append({"label": label,
            "box": [round(value, 1) for value in box], "content": annotation.text or ""})
    return result


def library(example_id: UUID) -> dict[str, dict[str, object]]:
    """Current pages of the example dataset, cached until its working content changes."""
    database = storage().database
    # Workspace updates (removing images) run with the revision trigger suspended and bump the generation
    # instead; both must be in the key or a removed page stays in the cache.
    with database.comparison_connection() as db:
        row = db.execute("SELECT working_content_revision, working_generation FROM datasets WHERE dataset_id=%s",
            (example_id,)).fetchone()
    if row is None:
        raise NotFound("Example dataset not found")
    key = (str(example_id), int(row[0]), int(row[1]))
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    from storage_api.routers.cvat import load_documents
    assets = example_assets(example_id)
    from fastapi import HTTPException
    from storage_api.cvat_annotations import CVATAnnotationError
    try:
        documents, _, _, _ = load_documents(storage(), example_id, "object-detection",
            [asset["hash"] for asset in assets])
    except (HTTPException, CVATAnnotationError) as error:
        raise ValidationError(f"Labels of the example dataset cannot be read: {getattr(error, 'detail', error)}") from error
    boxes: dict[str, list[dict[str, object]]] = {}
    for document in documents:
        for digest, found in page_boxes(document).items():
            boxes.setdefault(digest, []).extend(found)
    pages = {asset["hash"]: {**asset, "boxes": boxes.get(asset["hash"], [])} for asset in assets}
    with _cache_lock:
        _cache[key] = pages
        while len(_cache) > 8:
            _cache.popitem(last=False)
    return pages


def linked(dataset_id: UUID) -> HubDatasetExampleLink | None:
    return HubDatasetExampleLink.objects.filter(dataset_id=dataset_id).first()


def summary(page: dict[str, object], content: bool) -> dict[str, object]:
    boxes = page["boxes"] if content else [{"label": box["label"], "box": box["box"]} for box in page["boxes"]]
    return {"id": page["hash"], "stem": page["name"], "width": page["width"], "height": page["height"], "boxes": boxes}


@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def examples(request: Request, dataset_id: UUID) -> Response:
    database = storage().database
    if request.method == "PUT":
        if not administrator(request):
            raise PermissionDenied("Only Hub administrators may choose the example dataset")
        draft = LinkDraft(data=request.data)
        draft.is_valid(raise_exception=True)
        example_id = draft.validated_data["example_dataset_id"]
        if database.dataset(dataset_id) is None:
            raise NotFound("Dataset not found")
        if example_id is not None and (example_id == dataset_id or database.dataset(example_id) is None):
            raise ValidationError("Choose another existing dataset as the example library")
        previous = linked(dataset_id)
        before = str(previous.example_dataset_id) if previous else None
        if example_id is None:
            HubDatasetExampleLink.objects.filter(dataset_id=dataset_id).delete()
        else:
            HubDatasetExampleLink.objects.update_or_create(dataset_id=dataset_id,
                defaults={"example_dataset_id": example_id, "updated_by": request.user.pk})
        audit.record(request, "labels", "dataset.example_library_changed", target=f"dataset {dataset_id}",
            detail={"dataset_id": str(dataset_id), "example_dataset_id": {"before": before,
                "after": str(example_id) if example_id else None}})
    require_read(request, dataset_id)
    dataset = database.dataset(dataset_id)
    link = linked(dataset_id)
    example = database.dataset(link.example_dataset_id) if link else None
    pages = list(library(link.example_dataset_id).values()) if example is not None else []
    known = dataset_labels(dataset_id)
    counts: dict[str, int] = {}
    for page in pages:
        for box in page["boxes"]:
            counts[box["label"]] = counts.get(box["label"], 0) + 1
    return Response({"can_edit": administrator(request), "dataset_name": dataset.get("pretty_name", "") if dataset else "",
        "example": {"id": str(link.example_dataset_id), "name": example.get("pretty_name", "")} if example else None,
        "labels": [{"name": name, "count": count, "in_dataset": known is None or name.casefold() in known}
            for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))],
        "pages": [summary(page, False) for page in pages]})


def example_page(request: Request, dataset_id: UUID, content_hash: str) -> dict[str, object]:
    require_read(request, dataset_id)
    link = linked(dataset_id)
    page = library(link.example_dataset_id).get(content_hash) if link and HASH.fullmatch(content_hash) else None
    if page is None:
        raise NotFound("Example not found")
    return page


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def example(request: Request, dataset_id: UUID, content_hash: str) -> Response:
    return Response(summary(example_page(request, dataset_id, content_hash), True))


def preview(content: bytes) -> bytes:
    with Image.open(io.BytesIO(content)) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    image.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE))
    output = io.BytesIO()
    image.save(output, format="JPEG", quality=82, optimize=True)
    return output.getvalue()


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def example_image(request: Request, dataset_id: UUID, content_hash: str) -> HttpResponse:
    page = example_page(request, dataset_id, content_hash)
    s3 = storage().s3
    # Partner accounts always get the preview: 1600 px reads well and the original stays inside the Hub.
    if request.query_params.get("variant") == "original" and not restricted_account(request.user.pk):
        content = s3.read_object(page["bucket"], page["key"], MAX_IMAGE_BYTES, "example image")
        media_type = str(page["mime"])
    else:
        key = f"{s3.thumbnail_key(content_hash).removesuffix('.jpg')}.preview-{PREVIEW_SIDE}.jpg"
        if s3.thumbnail_exists(key):
            content = s3.read_object(s3.bucket, key, MAX_IMAGE_BYTES, "example preview")
        else:
            content = preview(s3.read_object(page["bucket"], page["key"], MAX_IMAGE_BYTES, "example image"))
            s3.put_thumbnail(key, content)
        media_type = "image/jpeg"
    response = HttpResponse(content, content_type=media_type)
    # Content-addressed: the bytes behind this URL never change.
    response["Cache-Control"] = "private, max-age=604800, immutable"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def job_library(request: Request, job_id: int) -> Response:
    """Which example library the annotation page of this job may open; 404 when there is none to show."""
    from cvat.apps.engine.models import Job
    task_id = Job.objects.filter(pk=job_id).values_list("segment__task_id", flat=True).first()
    if task_id is None:
        raise NotFound("Example library not found")
    with storage().database.comparison_connection() as db:
        row = db.execute("SELECT dataset_id FROM cvat_tasks WHERE task_id = %s", (task_id,)).fetchone()
    if row is None or linked(row[0]) is None:
        raise NotFound("Example library not found")
    require_read(request, row[0])
    return Response({"dataset_id": str(row[0])})
