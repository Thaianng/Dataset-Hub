"""Model Context Protocol endpoint so Claude (or another MCP client) can review labels and decide acceptance jobs.

Streamable HTTP transport in its stateless form: every JSON-RPC request is a POST answered with one
JSON body, no session and no server-sent stream. Authentication is the ordinary X-API-Key handled by
the app middleware, and every tool goes through the same require_owner checks as the REST routes,
so a key sees exactly the datasets it can already read. Only accept_job and return_job change anything:
they act as the API key's linked CVAT account, through the same acceptance-desk rules (Hub administrator,
holder of the job) and the same JobWriteSerializer transition as a decision made in CVAT.
"""

import base64
import json
import logging
from collections import Counter
from collections.abc import Callable
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from PIL import ImageDraw
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from storage_api import label_review_render as render
from storage_api import mcp_audit
from storage_api.cvat_annotations import frame_hash
from storage_api.deps import context, current_user, require_owner
from storage_api.models import DatasetSearchRequest, SearchRequest, Sha256Hex
from storage_api.native_database import NativeDatabaseRoute
from storage_api.routers.asset_workspace import frozen_reference_rows, read_labels, selected_assets
from storage_api.routers.assets import get_image, search_assets
from storage_api.routers.datasets import search_datasets
from storage_api.routers.label_search import LabelSearchRequest
from storage_api.routers.label_search import search_labels as run_label_search
from storage_api.workspace_models import ImageLabels, WorkspaceSelection

logger = logging.getLogger(__name__)
router = APIRouter(route_class=NativeDatabaseRoute)

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
MAX_JOB_IMAGES = 2000
INSTRUCTIONS = (
    "Dataset Hub images and labels for label review. To review a CVAT job call get_job, "
    "then for each image call view_image (numbered boxes drawn on the image) and get_labels (the same numbers "
    "with categories, boxes and attributes). Use view_image with crop_annotation=n to zoom into one box when text "
    "must be read. Report findings with the CVAT link of the frame; people fix labels in CVAT. "
    "accept_job and return_job decide an acceptance job: call them only when the user has asked for that "
    "decision on that job, never on your own initiative, and tell the user what you sent. "
    "To label or fix a frame call get_frame, then save_labels with the changes; save only what the user asked "
    "for and report what you changed. count_acceptance counts the images waiting for acceptance.")


class ToolError(Exception):
    """A tool failed in a way the model should read and react to."""


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FindDatasets(Arguments):
    query: Annotated[str | None, Field(description="Text in the dataset name or slug", max_length=256)] = None
    limit: Annotated[int, Field(ge=1, le=100)] = 20


class GetJob(Arguments):
    job_id: Annotated[int, Field(ge=1, description="CVAT job id, as in /tasks/<task>/jobs/<job>")]


class AcceptJob(GetJob):
    labels_version: Annotated[str, Field(min_length=8, max_length=64,
        description="labels_version from the get_job call whose images you reviewed")]
    note: Annotated[str, Field(max_length=2000, description="Optional remark kept in the audit log")] = ""


class Problem(Arguments):
    frame: Annotated[int, Field(ge=0, description="Frame number from get_job")]
    note: Annotated[str, Field(min_length=3, max_length=1000, description="What is wrong, for the annotator")]


class ReturnJob(GetJob):
    problems: Annotated[list[Problem], Field(min_length=1, max_length=200,
        description="One entry per problem: frame and a note the annotator can act on")]


class ListRework(Arguments):
    dataset_id: UUID
    job_ids: Annotated[list[int] | None, Field(max_length=500, description="Only these jobs; omit for the dataset")] = None
    limit: Annotated[int, Field(ge=1, le=1000, description="Most images to list")] = 300


class CountAcceptance(Arguments):
    dataset_id: Annotated[UUID | None, Field(description="Only this dataset; omit for every dataset this key can read")] = None


class ListImages(Arguments):
    dataset_id: UUID
    query: Annotated[str, Field(max_length=500, description="Text in the file name")] = ""
    limit: Annotated[int, Field(ge=1, le=200)] = 50
    cursor: str | None = None


class SearchLabels(Arguments):
    dataset_id: UUID
    category: Annotated[str, Field(max_length=200, description="Exact label category")] = ""
    text_contains: Annotated[str, Field(max_length=500, description="Text inside labels, 3+ characters")] = ""
    limit: Annotated[int, Field(ge=1, le=100)] = 50
    version: Annotated[str | None, Field(description="Frozen version; omit for the working copy")] = None
    cursor: UUID | None = None
    index_key: Annotated[str | None, Field(max_length=500, description="From the previous page")] = None


class GetLabels(Arguments):
    dataset_id: UUID
    content_sha256: Sha256Hex
    version: Annotated[str | None, Field(description="Frozen version; omit for the working copy")] = None


class ViewImage(GetLabels):
    draw_labels: bool = True
    crop_annotation: Annotated[int | None, Field(ge=1, description="Zoom into annotation n from get_labels")] = None
    max_side: Annotated[int, Field(ge=256, le=render.MAX_SIDE)] = render.MAX_SIDE


class GetFrame(Arguments):
    job_id: Annotated[int, Field(ge=1)]
    frame: Annotated[int, Field(ge=0, description="Frame number from get_job")]
    view: Annotated[bool, Field(description="Include the image with numbered shapes")] = True
    max_side: Annotated[int, Field(ge=256, le=render.MAX_SIDE)] = render.MAX_SIDE


class NewShape(Arguments):
    label: Annotated[str, Field(min_length=1, max_length=128, description="A label name from get_frame")]
    type: Literal["rectangle", "polygon"] = "rectangle"
    points: Annotated[list[float], Field(min_length=4, max_length=2000,
        description="rectangle: [x1, y1, x2, y2]; polygon: [x1, y1, x2, y2, x3, y3, ...] in image pixels")]
    attributes: Annotated[dict[str, str], Field(description="Attribute name to value; omitted ones take defaults")] = {}


class ShapeChange(Arguments):
    id: Annotated[int, Field(ge=1, description="Shape id from get_frame")]
    label: Annotated[str | None, Field(max_length=128)] = None
    points: Annotated[list[float] | None, Field(min_length=4, max_length=2000)] = None
    attributes: Annotated[dict[str, str], Field(description="Only the attributes to change")] = {}


class SaveLabels(Arguments):
    job_id: Annotated[int, Field(ge=1)]
    frame: Annotated[int, Field(ge=0)]
    add: Annotated[list[NewShape], Field(max_length=200)] = []
    update: Annotated[list[ShapeChange], Field(max_length=200)] = []
    delete: Annotated[list[int], Field(max_length=200, description="Shape ids to remove")] = []


def text(value: str) -> dict[str, Any]:
    return {"type": "text", "text": value}


def json_text(value: Any) -> dict[str, Any]:
    return text(json.dumps(value, ensure_ascii=False, indent=1, default=str))


def pick(row: dict[str, Any], keys: list[str]) -> dict[str, Any]:
    return {key: row[key] for key in keys if row.get(key) not in (None, [], {}, "")}


def site(request: Request) -> str:
    return str(request.base_url).rstrip("/")


def find_datasets(request: Request, args: FindDatasets) -> list[dict[str, Any]]:
    page = search_datasets(DatasetSearchRequest(query=args.query, limit=args.limit), request)
    return [json_text({"total": page.total, "items": [
        pick(item.model_dump(mode="json"), ["dataset_id", "slug", "pretty_name", "status", "readiness",
                                             "task_categories", "description"]) for item in page.items]})]


def get_job(request: Request, args: GetJob) -> list[dict[str, Any]]:
    from cvat.apps.dataset_hub.job_frames import relative_frames
    from cvat.apps.engine.models import HubAcceptanceAssignment, Image, Job

    storage = context(request)
    unavailable = ToolError(f"Job {args.job_id} does not exist or this API key cannot read its dataset")
    job = Job.objects.select_related("segment__task__data", "assignee").filter(pk=args.job_id, type="annotation").first()
    if job is None:
        raise unavailable
    task_id = job.segment.task_id
    dataset_id = storage.database.cvat_task_dataset(task_id)
    if dataset_id is None:
        raise unavailable
    try:
        require_owner(storage, request, dataset_id, min_role="viewer")
    except HTTPException as error:
        raise unavailable from error
    frames = sorted(relative_frames(job))
    if len(frames) > MAX_JOB_IMAGES:
        raise ToolError(f"Job {args.job_id} has {len(frames)} images; review at most {MAX_JOB_IMAGES} per job")
    rows = Image.objects.filter(data_id=job.segment.task.data_id, frame__in=frames).order_by("frame").values_list("frame", "path")
    holder = HubAcceptanceAssignment.objects.filter(job_id=job.pk).values_list("reviewer_id", flat=True).first()
    if holder is not None:
        from django.contrib.auth import get_user_model

        holder = get_user_model().objects.filter(pk=holder).values_list("username", flat=True).first()
    base = f"{site(request)}/tasks/{task_id}/jobs/{job.pk}"
    version = None
    if job.stage == "acceptance":
        from cvat.apps.dataset_hub.acceptance_desk import labels_version
        version = labels_version(job)
    return [json_text({
        "job_id": job.pk, "task_id": task_id, "task_name": job.segment.task.name, "dataset_id": str(dataset_id),
        "stage": job.stage, "state": job.state, "annotator": job.assignee.username if job.assignee else None,
        "acceptance_holder": holder, "labels_version": version, "cvat_url": base,
        "images": [{"n": index, "frame": frame, "name": path, "content_sha256": frame_hash(path),
                    "cvat_url": f"{base}?frame={frame}"} for index, (frame, path) in enumerate(rows, start=1)],
    })]


def list_images(request: Request, args: ListImages) -> list[dict[str, Any]]:
    page = search_assets(SearchRequest(dataset_id=args.dataset_id, query=args.query, limit=args.limit,
                                       cursor=args.cursor), request)
    return [json_text({"next_cursor": page.next_cursor, "items": [
        pick(item.model_dump(mode="json"), ["content_sha256", "original_name", "original_path", "width", "height"])
        for item in page.items]})]


def search_labels(request: Request, args: SearchLabels) -> list[dict[str, Any]]:
    page = run_label_search(args.dataset_id, LabelSearchRequest(version=args.version, category=args.category,
        text=args.text_contains, limit=args.limit, cursor=args.cursor, index_key=args.index_key), request)
    return [json_text({"state": page.state, "error": page.error, "index_key": page.index_key,
        "next_cursor": page.next_cursor, "items": [
            pick(item.model_dump(mode="json"), ["content_sha256", "original_name", "width", "height"])
            for item in page.items]})]


def image_labels(request: Request, args: GetLabels) -> list[ImageLabels]:
    storage = context(request)
    require_owner(storage, request, args.dataset_id, min_role="viewer")
    assets, descriptors = selected_assets(storage, args.dataset_id,
                                          WorkspaceSelection(hashes=[args.content_sha256], version=args.version))
    references = frozen_reference_rows(storage, args.dataset_id, args.version, descriptors)
    return read_labels(storage, assets, descriptors, references)[args.content_sha256]


def numbered(labels: list[ImageLabels]) -> tuple[list[tuple[int, ImageLabels, dict[str, Any]]], list[ImageLabels]]:
    """Annotations numbered from 1 across label sets, and label sets that are not COCO-like."""
    shapes: list[tuple[int, ImageLabels, dict[str, Any]]] = []
    other: list[ImageLabels] = []
    for entry in labels:
        annotations = entry.label.get("annotations") if isinstance(entry.label, dict) else None
        if not isinstance(annotations, list):
            other.append(entry)
            continue
        for annotation in annotations:
            if isinstance(annotation, dict):
                shapes.append((len(shapes) + 1, entry, annotation))
    return shapes, other


def described(number: int, entry: ImageLabels, annotation: dict[str, Any]) -> dict[str, Any]:
    return {"n": number, "task": entry.task, "category": annotation.get("category_name", annotation.get("category_id")),
            **pick(annotation, ["bbox", "attributes", "text", "transcription"]),
            "has_polygon": bool(annotation.get("segmentation"))}


def get_labels(request: Request, args: GetLabels) -> list[dict[str, Any]]:
    labels = image_labels(request, args)
    shapes, other = numbered(labels)
    return [json_text({
        "revisions": [pick(entry.model_dump(mode="json"), ["annotation_set_id", "task", "source_system", "created_by",
            "created_at", "review_status", "annotation_format", "image_orientation"]) for entry in labels],
        "annotations": [described(number, entry, annotation) for number, entry, annotation in shapes],
        "other_labels": [{"task": entry.task, "format": entry.annotation_format, "label": entry.label} for entry in other],
    })]


def view_image(request: Request, args: ViewImage) -> list[dict[str, Any]]:
    storage = context(request)
    labels = image_labels(request, args)  # checks dataset access before any byte is read
    orientations = {entry.image_orientation for entry in labels} or {1}
    if len(orientations) > 1:
        raise ToolError(f"Label revisions disagree on image orientation: {sorted(orientations)}")
    orientation = orientations.pop()
    meta = get_image(args.content_sha256, request)
    content = storage.s3.read_object(meta.s3_bucket, meta.s3_key, storage.settings.max_image_bytes, "MAX_IMAGE_BYTES")
    image = render.upright(content, orientation)
    shapes, _ = numbered(labels)
    note = f"{image.width}x{image.height} px, orientation {orientation}, {len(shapes)} annotations"
    if args.crop_annotation is not None:
        match = next(((number, entry, annotation) for number, entry, annotation in shapes
                      if number == args.crop_annotation), None)
        target = render.shape(args.crop_annotation, match[2]) if match else None
        if target is None or target.box is None:
            raise ToolError(f"Annotation {args.crop_annotation} has no box; valid numbers are 1..{len(shapes)}")
        region, box = render.crop(image, target.box)
        region = region.convert("RGB")
        ImageDraw.Draw(region).rectangle(box, outline=render.colour(target.category), width=2)
        legend = described(*match)
        return [{"type": "image", "mimeType": "image/jpeg",
                 "data": base64.b64encode(render.jpeg(region, args.max_side)).decode()},
                text(f"{note}. Zoom on annotation {args.crop_annotation}, its box outlined thinly:"),
                json_text(legend)]
    if args.draw_labels:
        image = render.draw_shapes(image, [render.shape(number, annotation) for number, _, annotation in shapes])
    return [{"type": "image", "mimeType": "image/jpeg",
             "data": base64.b64encode(render.jpeg(image, args.max_side)).decode()},
            text(f"{note}. Numbers on the image match get_labels:"),
            json_text([{"n": number, "category": annotation.get("category_name"),
                        **pick(annotation, ["attributes", "text", "transcription"])}
                       for number, _, annotation in shapes])]


def list_rework(request: Request, args: ListRework) -> list[dict[str, Any]]:
    """Images whose latest review is a rejection: the partner page's "Cần sửa" count, job by job."""
    from django.contrib.auth import get_user_model

    from cvat.apps.dataset_hub.dataset_jobs import dataset_annotation_jobs
    from cvat.apps.engine.models import (
        HubAcceptanceAssignment,
        HubDatasetEngagement,
        HubFrameReview,
        HubJobReview,
        HubPartnerGroup,
        Image,
    )

    storage = context(request)
    require_owner(storage, request, args.dataset_id, min_role="viewer")
    generation = storage.database.working_state(args.dataset_id).generation
    engagement = HubDatasetEngagement.objects.filter(dataset_id=args.dataset_id, closed_at=None).select_related("partner").first()
    jobs = dataset_annotation_jobs(storage.database, args.dataset_id)
    if args.job_ids:
        jobs = jobs.filter(pk__in=args.job_ids)
    # Same selection as partner_statistics.engagement_image_statistics, so the totals match the partner page.
    rejected = HubFrameReview.objects.filter(job__in=jobs, decision="rejected", workspace_generation=generation)
    if engagement is not None:
        rejected = rejected.filter(reviewed_at__gte=engagement.created_at)
    total = rejected.count()
    rows = list(rejected.select_related("job__segment__task").order_by("job_id", "frame")[:args.limit])
    job_rows = {row.job.pk: row.job for row in rows}
    validators = dict(HubJobReview.objects.filter(job_id__in=job_rows).values_list("job_id", "reviewed_by"))
    holders = dict(HubAcceptanceAssignment.objects.filter(job_id__in=job_rows).values_list("job_id", "reviewer_id"))
    group_ids = {job.hub_group_id for job in job_rows.values()}
    groups = dict(HubPartnerGroup.objects.filter(pk__in=group_ids).values_list("pk", "name"))
    group_reviewers: dict[int, list[str]] = {}
    for group, reviewer in HubPartnerGroup.objects.filter(pk__in=group_ids).exclude(reviewers=None).values_list(
            "pk", "reviewers__user__username").order_by("pk", "reviewers__user__username"):
        group_reviewers.setdefault(group, []).append(reviewer)
    people = set(validators.values()) | set(holders.values()) | {job.assignee_id for job in job_rows.values()} | {
        row.actor_id for row in rows} | {row.annotator_id for row in rows}
    names = dict(get_user_model().objects.filter(pk__in=people - {None}).values_list("pk", "username"))
    paths = {(data, frame): path for data, frame, path in Image.objects.filter(
        data_id__in={job.segment.task.data_id for job in job_rows.values()},
        frame__in={row.frame for row in rows}).values_list("data_id", "frame", "path")}

    def waiting(job: Any) -> tuple[str, list[str]]:
        def named(*ids: int | None) -> list[str]:
            return [names[person] for person in ids if person in names]
        if job.stage == "annotation" and job.state != "completed":
            return "annotator", named(job.assignee_id)
        if job.stage == "validation":
            # Entering validation clears the job's reviewer; any partner reviewer may take it, the group's first.
            return "reviewer", named(validators.get(job.pk)) or group_reviewers.get(job.hub_group_id, [])
        if job.stage == "acceptance" and job.state != "completed":
            return "acceptance", named(holders.get(job.pk))
        return f"{job.stage}/{job.state}", []

    listed: dict[int, dict[str, Any]] = {}
    for row in rows:
        job = row.job
        if job.pk not in listed:
            who, person = waiting(job)
            listed[job.pk] = {"job_id": job.pk, "task_id": job.segment.task_id, "group": groups.get(job.hub_group_id),
                "annotator": names.get(job.assignee_id), "stage": job.stage, "state": job.state,
                "waiting_for": who, "waiting_people": person,
                "cvat_url": f"{site(request)}/tasks/{job.segment.task_id}/jobs/{job.pk}", "images": []}
        path = paths.get((job.segment.task.data_id, row.frame))
        listed[job.pk]["images"].append({"frame": row.frame, "name": path,
            "content_sha256": frame_hash(path) if path else None, "reason": row.reason,
            "rejected_by": names.get(row.actor_id), "annotator_then": names.get(row.annotator_id),
            "rejected_at": row.reviewed_at, "cvat_url": f"{listed[job.pk]['cvat_url']}?frame={row.frame}"})
    summary: dict[str, dict[str, int]] = {}
    for item in listed.values():
        bucket = summary.setdefault(item["waiting_for"], {"jobs": 0, "images": 0})
        bucket["jobs"] += 1
        bucket["images"] += len(item["images"])
    return [json_text({"dataset_id": str(args.dataset_id),
        "partner": engagement.partner.name if engagement is not None else None,
        "rejected_images": total, "listed_images": len(rows), "by_waiting_for": summary, "jobs": list(listed.values())})]


def count_acceptance(request: Request, args: CountAcceptance) -> list[dict[str, Any]]:
    """Images waiting for acceptance and already accepted, per dataset and per holder, as the acceptance desk counts them."""
    from cvat.apps.dataset_hub.acceptance_desk import OPEN_STATES, people, pool
    from cvat.apps.dataset_hub.dataset_jobs import dataset_annotation_jobs
    from cvat.apps.dataset_hub.job_frames import relative_frames
    from cvat.apps.engine.models import HubAcceptanceAssignment, HubDatasetEngagement, Job

    storage = context(request)
    if args.dataset_id is not None:
        require_owner(storage, request, args.dataset_id, min_role="viewer")
        jobs = dataset_annotation_jobs(storage.database, args.dataset_id)
    else:
        jobs = Job.objects.filter(type="annotation", hub_retired=False)
    jobs = list(jobs.filter(stage="acceptance").select_related("segment__task__data").order_by("pk"))
    datasets = storage.database.cvat_task_datasets(sorted({job.segment.task_id for job in jobs}))
    readable: dict[UUID, bool] = {}

    def can_read(dataset_id: UUID) -> bool:
        if dataset_id not in readable:
            try:
                require_owner(storage, request, dataset_id, min_role="viewer")
                readable[dataset_id] = True
            except HTTPException:
                readable[dataset_id] = False
        return readable[dataset_id]

    by_dataset: dict[UUID, list[Any]] = {}
    for job in jobs:
        row = datasets.get(job.segment.task_id)
        if row is not None and can_read(row["dataset_id"]):
            by_dataset.setdefault(row["dataset_id"], []).append(job)
    engagements = {item.dataset_id: item for item in HubDatasetEngagement.objects.filter(
        dataset_id__in=by_dataset, closed_at=None).select_related("partner")}
    pools = {item.pk: set(pool(item)) for item in engagements.values()}
    holders = {job_id: (engagement_id, reviewer) for job_id, engagement_id, reviewer in HubAcceptanceAssignment.objects.filter(
        job_id__in=[job.pk for job in jobs]).values_list("job_id", "engagement_id", "reviewer_id")}
    user = current_user(request)
    me = storage.database.cvat_user_id(user.user_id) if user is not None else None
    names = {row["task_id"]: row["pretty_name"] for row in datasets.values()}

    report = []
    total: Counter = Counter()
    for dataset_id, members in by_dataset.items():
        engagement = engagements.get(dataset_id)
        counts: Counter = Counter()
        held: dict[int | None, Counter] = {}
        for job in members:
            images = len(relative_frames(job))
            if job.state == "completed":
                counts["accepted_jobs"] += 1
                counts["accepted_images"] += images
                continue
            if job.state not in OPEN_STATES:
                continue
            counts["open_jobs"] += 1
            counts["open_images"] += images
            # Same rule as the desk: a holder outside the current pool leaves the job unassigned.
            engagement_id, reviewer = holders.get(job.pk, (None, None))
            if engagement is None or engagement_id != engagement.pk or reviewer not in pools[engagement.pk]:
                reviewer = None
            bucket = held.setdefault(reviewer, Counter())
            bucket["jobs"] += 1
            bucket["images"] += images
        total.update(counts)
        named = people({reviewer for reviewer in held if reviewer is not None})
        unassigned = held.pop(None, Counter())
        entry = {"dataset_id": str(dataset_id), "dataset_name": names.get(members[0].segment.task_id),
            "partner": engagement.partner.name if engagement is not None else None,
            "open_jobs": counts["open_jobs"], "open_images": counts["open_images"],
            "accepted_jobs": counts["accepted_jobs"], "accepted_images": counts["accepted_images"],
            "unassigned": {"jobs": unassigned["jobs"], "images": unassigned["images"]},
            "holders": sorted(({"name": named.get(reviewer, str(reviewer)), "jobs": bucket["jobs"],
                "images": bucket["images"]} for reviewer, bucket in held.items()), key=lambda item: -item["images"])}
        if me is not None:
            mine = held.get(me, Counter())
            entry["mine"] = {"jobs": mine["jobs"], "images": mine["images"]}
        report.append(entry)
    report.sort(key=lambda item: -item["open_images"])
    return [json_text({"open_images": total["open_images"], "open_jobs": total["open_jobs"],
        "accepted_images": total["accepted_images"], "accepted_jobs": total["accepted_jobs"], "datasets": report})]


def job_frame(request: Request, job_id: int, frame: int):
    """The job, its dataset and the frame's image hash, after the caller's dataset read check."""
    from cvat.apps.dataset_hub.job_frames import relative_frames
    from cvat.apps.engine.models import Image, Job

    storage = context(request)
    unavailable = ToolError(f"Job {job_id} does not exist or this key cannot read its dataset")
    job = Job.objects.select_related("segment__task__data").filter(pk=job_id, type="annotation", hub_retired=False).first()
    if job is None:
        raise unavailable
    dataset_id = storage.database.cvat_task_dataset(job.segment.task_id)
    if dataset_id is None:
        raise unavailable
    try:
        require_owner(storage, request, dataset_id, min_role="viewer")
    except HTTPException as error:
        raise unavailable from error
    if frame not in relative_frames(job):
        raise ToolError(f"Frame {frame} is not in job {job_id}; use the frame numbers from get_job")
    path = Image.objects.filter(data_id=job.segment.task.data_id, frame=frame).values_list("path", flat=True).first()
    return job, dataset_id, frame_hash(path) if path else None


def get_frame(request: Request, args: GetFrame) -> list[dict[str, Any]]:
    from cvat.apps.dataset_hub import mcp_labels

    storage = context(request)
    job, dataset_id, content_hash = job_frame(request, args.job_id, args.frame)
    shapes = mcp_labels.frame_shapes(job, args.frame)
    listed = mcp_labels.readable(job, shapes)
    facts = {"job_id": job.pk, "frame": args.frame, "stage": job.stage, "state": job.state,
             "cvat_url": f"{site(request)}/tasks/{job.segment.task_id}/jobs/{job.pk}?frame={args.frame}",
             "labels": mcp_labels.describe_labels(mcp_labels.label_spec(job)), "shapes": listed}
    if not args.view or content_hash is None:
        return [json_text(facts)]
    orientation = storage.database.image_orientations(dataset_id, [bytes.fromhex(content_hash)]).get(content_hash, 1)
    meta = get_image(content_hash, request)
    content = storage.s3.read_object(meta.s3_bucket, meta.s3_key, storage.settings.max_image_bytes, "MAX_IMAGE_BYTES")
    image = render.upright(content, orientation)
    drawn = []
    for row, shape in zip(listed, shapes):
        points = shape["points"]
        xs, ys = points[0::2], points[1::2]
        annotation: dict[str, Any] = {"category_name": row["label"],
                                      "bbox": [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]}
        if shape["type"] == "polygon":
            annotation["segmentation"] = [points]
        drawn.append(render.shape(row["n"], annotation))
    image = render.draw_shapes(image, drawn)
    facts["image"] = {"width": image.width, "height": image.height, "orientation": orientation}
    return [{"type": "image", "mimeType": "image/jpeg", "data": base64.b64encode(render.jpeg(image, args.max_side)).decode()},
            text("Numbers on the image are 'n' below; change shapes by their 'id'. Coordinates are in image pixels."),
            json_text(facts)]


def save_labels(request: Request, args: SaveLabels) -> list[dict[str, Any]]:
    from django.contrib.auth import get_user_model

    from cvat.apps.dataset_hub import mcp_labels

    if not (args.add or args.update or args.delete):
        raise ToolError("Nothing to save: pass add, update or delete")
    job, dataset_id, _ = job_frame(request, args.job_id, args.frame)
    actor = acting_cvat_user(request)
    cvat_user = get_user_model().objects.get(pk=actor)
    try:
        counts = mcp_labels.save(job, args.frame, cvat_user, [item.model_dump() for item in args.add],
            [item.model_dump() for item in args.update], list(args.delete))
    except mcp_labels.LabelError as error:
        raise ToolError(f"{error}. Call get_frame to see what is saved now.") from error
    user = current_user(request)
    context(request).database.record_audit(user.user_id if user else None, "labels.saved_via_mcp", dataset_id,
        {"job_id": job.pk, "frame": args.frame, **counts})
    shapes = mcp_labels.readable(job, mcp_labels.frame_shapes(job, args.frame))
    return [text(f"Saved frame {args.frame} of job {job.pk}: {counts['added']} added, {counts['updated']} updated, "
                 f"{counts['deleted']} deleted."), json_text({"shapes": shapes})]


def acting_cvat_user(request: Request) -> int:
    user = current_user(request)
    cvat_user = context(request).database.cvat_user_id(user.user_id) if user is not None else None
    if cvat_user is None:
        raise ToolError("This API key's account is not linked to a CVAT account, so it cannot act on jobs")
    return cvat_user


def decided(action: Callable[[], None]) -> None:
    from rest_framework.exceptions import APIException

    from cvat.apps.dataset_hub.acceptance_desk import error_text
    try:
        action()
    except APIException as error:
        raise ToolError(error_text(error)) from error


def accept_job(request: Request, args: AcceptJob) -> list[dict[str, Any]]:
    from cvat.apps.dataset_hub.acceptance_desk import accept_held_job

    actor = acting_cvat_user(request)
    decided(lambda: accept_held_job(args.job_id, actor, args.labels_version, args.note))
    return [text(f"Job {args.job_id} accepted.")]


def return_job(request: Request, args: ReturnJob) -> list[dict[str, Any]]:
    from cvat.apps.dataset_hub.acceptance_desk import return_held_job

    actor = acting_cvat_user(request)
    decided(lambda: return_held_job(args.job_id, actor, [item.model_dump() for item in args.problems]))
    frames = sorted({item.frame for item in args.problems})
    return [text(f"Job {args.job_id} returned to validation; frames {frames} marked rejected with your notes.")]


TOOLS: dict[str, tuple[str, type[Arguments], Callable[[Request, Any], list[dict[str, Any]]]]] = {
    "find_datasets": ("Find datasets by name; returns dataset_id for the other tools.", FindDatasets, find_datasets),
    "get_job": (("A CVAT job: its dataset, stage, annotator, acceptance holder and every image with its frame, "
                "content_sha256 and CVAT link. Start here to review a job."), GetJob, get_job),
    "list_images": ("List images in a dataset, optionally filtered by file name. Pass next_cursor to page.",
                    ListImages, list_images),
    "search_labels": (("Find images whose labels have a category and/or contain text. state='building' means Hub "
                      "is still indexing; retry later. For the next page pass next_cursor and index_key."),
                      SearchLabels, search_labels),
    "get_labels": (("Labels of one image, numbered 1..n the same way view_image draws them, with who saved them "
                   "and their review status."), GetLabels, get_labels),
    "view_image": (("The image as annotators saw it (rotation corrected) with numbered label boxes. "
                   "crop_annotation=n zooms into one box so small text can be read."), ViewImage, view_image),
    "list_rework": (("Images whose latest review is a rejection (the partner page's 'Cần sửa' image count), grouped "
                     "by job, with who must act next (annotator, reviewer or acceptance), the reason and CVAT links."),
                    ListRework, list_rework),
    "count_acceptance": (("Count images waiting for acceptance (open acceptance jobs) and already accepted, per dataset, "
                          "with each holder's open jobs and images, the unassigned ones and yours ('mine'). "
                          "Same numbers as the acceptance desk. Omit dataset_id for every dataset you can read."),
                         CountAcceptance, count_acceptance),
    "get_frame": (("Live CVAT labels of one job frame: the image with numbered shapes, each shape's id, label, "
                   "points and attributes, and the labels and attribute values this job allows. Use before save_labels."),
                  GetFrame, get_frame),
    "save_labels": (("Change the labels of one job frame in CVAT as you: add shapes, update shapes by id (label, "
                     "points, attributes) or delete shapes by id. Only when the user asked you to label or fix this "
                     "frame; the same CVAT rules apply as in the editor (your job, its stage). Say what you saved."),
                    SaveLabels, save_labels),
    "accept_job": (("Accept an acceptance job (marks it completed). Only when the user asked to accept this job. "
                    "Pass labels_version from get_job; it fails if labels changed since. You must hold the job."),
                   AcceptJob, accept_job),
    "return_job": (("Send an acceptance job back to validation for rework, rejecting the listed frames with notes "
                    "the annotator will see. Only when the user asked to return this job. You must hold the job."),
                   ReturnJob, return_job),
}
WRITES = {"accept_job", "return_job", "save_labels"}

PROMPTS = {
    "review_job": ("Review every image of a CVAT job and report label errors.", ["job_id"],
        ("Review the labels of CVAT job {job_id}.\n\n"
        "1. Call get_job. Go through its images in order.\n"
        "2. For each image call view_image and get_labels. Check every numbered annotation: right category; "
        "box tight around the object (not cut off, not loose); any text attribute matches the image character "
        "for character (diacritics, digits, spacing) - use view_image with crop_annotation=n when text is small. "
        "Also look for objects with no label and for duplicate boxes.\n"
        "3. Reply with one table of problems only: frame | n | category | problem | detail | CVAT link. "
        "Then a one-line summary: images checked, images with problems. Write 'uncertain' instead of guessing.\n"
        "4. Do not accept or return the job unless I asked for it. If I did: with no problems call accept_job "
        "with the labels_version from get_job; otherwise call return_job with one problem per frame.")),
    "review_image_labels": ("Checklist for reviewing the labels of one image.", ["dataset_id", "content_sha256"],
        ("Review the labels of image {content_sha256} in dataset {dataset_id}. Call get_labels and view_image, "
        "check category, box tightness and text of each numbered annotation (crop_annotation=n for small text), "
        "look for missing or duplicate labels, and reply with a table: n | category | verdict | detail.")),
}


def schema(model: type[Arguments]) -> dict[str, Any]:
    result = model.model_json_schema()
    result.pop("title", None)
    return result


def call_tool(request: Request, params: dict[str, Any]) -> dict[str, Any]:
    name = params.get("name")
    if name not in TOOLS:
        raise LookupError(f"Unknown tool: {name!r}")
    _, model, handler = TOOLS[name]
    try:
        arguments = model.model_validate(params.get("arguments") or {})
    except ValidationError as error:
        return {"content": [text(f"Invalid arguments: {error}")], "isError": True}
    try:
        storage, user = context(request), current_user(request)
        user_id = user.user_id if user is not None else None
        facts: dict[str, Any] = {}
        if name in mcp_audit.DECISIONS:
            facts = mcp_audit.decision_facts(storage, user_id, arguments.job_id)
        content = handler(request, arguments)
        if any(part["type"] == "image" for part in content):
            facts["image"] = True
        if name != "save_labels":  # writes labels.saved_via_mcp itself
            mcp_audit.record(storage, user_id, request.headers.get("user-agent", ""), name, arguments, facts)
        return {"content": content, "isError": False}
    except HTTPException as error:
        return {"content": [text(f"Dataset Hub refused ({error.status_code}): {error.detail}")], "isError": True}
    except (ToolError, ValueError) as error:
        return {"content": [text(str(error))], "isError": True}


def get_prompt(params: dict[str, Any]) -> dict[str, Any]:
    name = params.get("name")
    if name not in PROMPTS:
        raise LookupError(f"Unknown prompt: {name!r}")
    description, required, template = PROMPTS[name]
    arguments = params.get("arguments") or {}
    missing = [key for key in required if not arguments.get(key)]
    if missing:
        raise LookupError(f"Missing prompt arguments: {missing}")
    return {"description": description, "messages": [{"role": "user", "content": text(
        template.format(**{key: str(arguments[key]) for key in required}))}]}


def dispatch(request: Request, method: str, params: dict[str, Any]) -> dict[str, Any]:
    if method == "initialize":
        asked = params.get("protocolVersion")
        user = current_user(request)
        return {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                "capabilities": {"tools": {"listChanged": False}, "prompts": {"listChanged": False}},
                "serverInfo": {"name": "dataset-hub", "title": "Dataset Hub label review", "version": "1.0.0"},
                "instructions": INSTRUCTIONS + (f" Signed in as {user.display_name}." if user else "")}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": name, "description": description, "inputSchema": schema(model),
                           "annotations": {"readOnlyHint": name not in WRITES, "destructiveHint": name in WRITES,
                                           "idempotentHint": name not in WRITES, "openWorldHint": False}}
                          for name, (description, model, _) in TOOLS.items()]}
    if method == "tools/call":
        return call_tool(request, params)
    if method == "prompts/list":
        return {"prompts": [{"name": name, "description": description,
                             "arguments": [{"name": key, "required": True} for key in required]}
                            for name, (description, required, _) in PROMPTS.items()]}
    if method == "prompts/get":
        return get_prompt(params)
    if method in ("resources/list", "resources/templates/list"):
        return {"resources": []} if method == "resources/list" else {"resourceTemplates": []}
    raise NotImplementedError(method)


def rpc_error(identifier: Any, code: int, message: str) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": identifier, "error": {"code": code, "message": message}})


@router.post("/v1/mcp")
def mcp_endpoint(request: Request, message: Annotated[Any, Body()] = None) -> Response:
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return rpc_error(None, -32600, "Expected one JSON-RPC 2.0 request object")
    if "id" not in message:
        return Response(status_code=202)  # notifications (initialized, cancelled) need no answer
    identifier, params = message["id"], message.get("params") or {}
    if not isinstance(params, dict):
        return rpc_error(identifier, -32602, "params must be an object")
    try:
        result = dispatch(request, message["method"], params)
    except NotImplementedError as error:
        return rpc_error(identifier, -32601, f"Method not found: {error}")
    except LookupError as error:
        return rpc_error(identifier, -32602, str(error))
    except Exception:
        logger.exception("MCP request failed", extra={"method": message["method"]})
        return rpc_error(identifier, -32603, "Internal error; see the Dataset Hub server log")
    return JSONResponse({"jsonrpc": "2.0", "id": identifier, "result": result})


class TokenDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Annotated[str, Field(max_length=100)] = ""


def token_owner(request: Request):
    from storage_api import mcp_tokens
    user = current_user(request)
    if user is None:
        raise HTTPException(403, "Sign in to manage MCP tokens")
    if not mcp_tokens.eligible(context(request).database._pool, user.user_id):
        raise HTTPException(403, "MCP tokens are for Hub administrators and people who can edit a dataset")
    return user


@router.get("/v1/me/mcp-tokens")
def list_mcp_tokens(request: Request) -> dict[str, Any]:
    from storage_api import mcp_tokens
    user = current_user(request)
    if user is None:
        raise HTTPException(403, "Sign in to manage MCP tokens")
    pool = context(request).database._pool
    allowed = mcp_tokens.eligible(pool, user.user_id)
    return {"eligible": allowed, "lifetime_days": mcp_tokens.TOKEN_LIFETIME.days, "max_active": mcp_tokens.MAX_ACTIVE_TOKENS,
            "tokens": mcp_tokens.listed(pool, user.user_id) if allowed else []}


@router.post("/v1/me/mcp-tokens")
def create_mcp_token(request: Request, body: TokenDraft) -> JSONResponse:
    from storage_api import mcp_tokens
    user = token_owner(request)
    storage = context(request)
    try:
        row, raw = mcp_tokens.create(storage.database._pool, user.user_id, body.label.strip())
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    storage.database.record_audit(user.user_id, "user.mcp_token_created", None,
        {"token_id": str(row["token_id"]), "label": row["label"], "expires_at": row["expires_at"].isoformat()})
    payload = {**{key: (value.isoformat() if hasattr(value, "isoformat") else (str(value) if value is not None else None))
                  for key, value in row.items()}, "token": raw, "mcp_url": f"{site(request)}/v1/mcp"}
    return JSONResponse(payload, status_code=201, headers={"Cache-Control": "no-store"})


@router.delete("/v1/me/mcp-tokens/{token_id}")
def revoke_mcp_token(token_id: UUID, request: Request) -> Response:
    from storage_api import mcp_tokens
    user = current_user(request)
    if user is None:
        raise HTTPException(403, "Sign in to manage MCP tokens")
    storage = context(request)
    if not mcp_tokens.revoke(storage.database._pool, user.user_id, token_id):
        raise HTTPException(404, "No active MCP token with this id")
    storage.database.record_audit(user.user_id, "user.mcp_token_revoked", None, {"token_id": str(token_id)})
    return Response(status_code=204)


@router.get("/v1/mcp")
@router.delete("/v1/mcp")
def mcp_no_stream() -> Response:
    # Stateless server: no server-initiated stream and no session to delete.
    return Response(status_code=405, headers={"Allow": "POST"})
