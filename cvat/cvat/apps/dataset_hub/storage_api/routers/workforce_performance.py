"""Per-annotator and per-image work report for one dataset: time on each image and its review result."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath
from typing import Annotated, Literal
from uuid import UUID

from django.contrib.auth import get_user_model
from django.db.models import Count
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from storage_api.deps import context
from storage_api.frame_work import IGNORED_SCOPES, ClientEvent, attribute_frames
from storage_api.native_database import NativeDatabaseRoute
from storage_api.routers.workforce import access, dataset_jobs
from storage_api.work_events import EventParameters, EventTime, event_query

router = APIRouter(route_class=NativeDatabaseRoute, prefix="/v1/datasets/{dataset_id}/workforce/performance")
Days = Annotated[int, Query(ge=1, le=90)]
Result = Literal["accepted", "rejected", "pending"]
IGNORED = ",".join(f"'{scope}'" for scope in sorted(IGNORED_SCOPES))


class PersonSummary(BaseModel):
    user_id: int
    name: str
    working_ms: int
    images: int
    jobs: int
    accepted: int
    rejected: int
    pending: int
    returned: int
    accuracy: float | None
    ms_per_image: int | None
    last_seen: EventTime | None


class PerformanceSummary(BaseModel):
    days: int
    people: list[PersonSummary]
    total: PersonSummary


class FrameRow(BaseModel):
    job_id: int
    task_id: int
    frame: int | None
    image: str | None
    content_sha256: str | None
    working_ms: int
    first_seen: EventTime | None
    last_seen: EventTime | None
    edited_at: EventTime | None
    result: Result
    reason: str
    reviewer: str | None
    reviewed_at: EventTime | None
    returned: int


@dataclass
class Row:
    working_ms: int = 0
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    edited_at: datetime | None = None
    result: Result = "pending"
    reason: str = ""
    reviewer_id: int | None = None
    reviewed_at: datetime | None = None
    returned: int = 0


@dataclass
class Report:
    rows: dict[tuple[int, int, int | None], Row] = field(default_factory=dict)
    tasks: dict[int, int] = field(default_factory=dict)  # job -> task


def client_events(task_ids: list[int], job_ids: list[int], days: int, person: int | None, dataset_id: UUID) -> list[ClientEvent]:
    person_filter = "" if person is None else "AND user_id = {person:UInt64}"
    parameters: EventParameters = {"tasks": task_ids, "jobs": job_ids, "days": days}
    if person is not None:
        parameters["person"] = person
    result = event_query(f"""SELECT user_id, job_id, scope, timestamp, duration, payload FROM events
        WHERE source = 'client' AND task_id IN {{tasks:Array(UInt64)}} AND job_id IN {{jobs:Array(UInt64)}}
        AND user_id IS NOT NULL AND scope NOT IN ({IGNORED})
        AND timestamp >= now() - toIntervalDay({{days:UInt32}}) {person_filter}
        ORDER BY user_id, timestamp""", parameters, subject=f"dataset {dataset_id}")
    return [ClientEvent(user_id=row[0], job_id=row[1], scope=row[2], timestamp=row[3].replace(tzinfo=timezone.utc)
        if row[3].tzinfo is None else row[3], duration_ms=row[4] or 0, payload=row[5]) for row in result.result_rows]


def build(dataset_id: UUID, request: Request, days: int, person: int | None) -> Report:
    """Rows are images with activity in the window: time spent, an edit, or a review decision."""
    from cvat.apps.engine.models import HubFrameProgress, HubFrameReview, HubFrameReviewEvent

    jobs = list(dataset_jobs(dataset_id, request).select_related("segment"))
    report = Report(tasks={job.id: job.segment.task_id for job in jobs})
    if not jobs:
        return report
    since = datetime.now(timezone.utc) - timedelta(days=days)
    job_ids = list(report.tasks)
    opening = {job.id: job.segment.start_frame for job in jobs}
    for (user, job, frame), work in attribute_frames(client_events(sorted(set(report.tasks.values())), job_ids, days, person,
            dataset_id), opening).items():
        row = report.rows.setdefault((user, job, frame), Row())
        row.working_ms, row.first_seen, row.last_seen = work.working_ms, work.first_seen, work.last_seen
    edits = HubFrameProgress.objects.filter(job_id__in=job_ids, edited_at__gte=since, edited_by__isnull=False)
    reviews = HubFrameReview.objects.filter(job_id__in=job_ids, reviewed_at__gte=since)
    if person is not None:
        edits, reviews = edits.filter(edited_by=person), reviews.filter(annotator_id=person)
    editors: dict[tuple[int, int], int] = {}
    for edit in edits:
        editors[(edit.job_id, edit.frame)] = edit.edited_by
        report.rows.setdefault((edit.edited_by, edit.job_id, edit.frame), Row()).edited_at = edit.edited_at
    returned = Counter({(entry["job_id"], entry["frame"]): entry["count"] for entry in HubFrameReviewEvent.objects.filter(
        job_id__in=job_ids, decision="rejected").values("job_id", "frame").annotate(count=Count("id"))})
    for review in reviews:
        # The assignee at decision time made the image; older decisions fall back to the last editor.
        owner = review.annotator_id or editors.get((review.job_id, review.frame))
        if owner is None:
            continue
        row = report.rows.setdefault((owner, review.job_id, review.frame), Row())
        row.result, row.reason, row.reviewer_id, row.reviewed_at = review.decision, review.reason, review.actor_id, review.reviewed_at
    for (user, job, frame), row in report.rows.items():
        row.returned = returned.get((job, frame), 0) if frame is not None else 0
    return report


def scope(dataset_id: UUID, request: Request, person: int | None) -> int | None:
    manager, me = access(dataset_id, request)
    if manager:
        return person
    if me is None or (person is not None and person != me):
        raise HTTPException(403, "You can only view your own performance")
    return me


def summarize(user_id: int, name: str, rows: list[tuple[tuple[int, int, int | None], Row]]) -> PersonSummary:
    images = [key for key, _ in rows if key[2] is not None]
    accepted = sum(row.result == "accepted" for _, row in rows)
    rejected = sum(row.result == "rejected" for _, row in rows)
    working_ms = sum(row.working_ms for _, row in rows)
    seen = [row.last_seen for _, row in rows if row.last_seen is not None]
    return PersonSummary(user_id=user_id, name=name, working_ms=working_ms, images=len(images),
        jobs=len({key[1] for key, _ in rows}), accepted=accepted, rejected=rejected, pending=len(images) - accepted - rejected,
        returned=sum(row.returned for _, row in rows), accuracy=accepted / (accepted + rejected) if accepted + rejected else None,
        ms_per_image=working_ms // len(images) if images and working_ms else None, last_seen=max(seen) if seen else None)


@router.get("", response_model=PerformanceSummary)
def performance(dataset_id: UUID, request: Request, days: Days) -> PerformanceSummary:
    report = build(dataset_id, request, days, scope(dataset_id, request, None))
    people: dict[int, list[tuple[tuple[int, int, int | None], Row]]] = {}
    for key, row in report.rows.items():
        people.setdefault(key[0], []).append((key, row))
    names = dict(get_user_model().objects.filter(id__in=people).values_list("id", "username"))
    summaries = sorted((summarize(user, names.get(user, f"#{user}"), rows) for user, rows in people.items()),
        key=lambda item: (-item.working_ms, item.name))
    return PerformanceSummary(days=days, people=summaries,
        total=summarize(0, "", [entry for rows in people.values() for entry in rows]))


@router.get("/{person_id}/frames", response_model=list[FrameRow])
def person_frames(dataset_id: UUID, person_id: int, request: Request, days: Days) -> list[FrameRow]:
    from cvat.apps.engine.models import Image, Job

    report = build(dataset_id, request, days, scope(dataset_id, request, person_id))
    rows = [(key, row) for key, row in report.rows.items() if key[0] == person_id]
    jobs = {job.id: job for job in Job.objects.filter(id__in={key[1] for key, _ in rows}).select_related("segment__task")}
    hashes: dict[tuple[int, int], str] = {}
    for job in jobs.values():
        for frame, path in Image.objects.filter(data_id=job.segment.task.data_id,
                frame__in=[key[2] for key, _ in rows if key[1] == job.id and key[2] is not None]).values_list("frame", "path"):
            stem = PurePosixPath(path).stem
            if len(stem) == 64:
                hashes[(job.id, frame)] = stem
    names: dict[str, str] = {}
    if hashes:
        with context(request).database.comparison_connection() as connection:
            names = {row[0].hex(): row[1] for row in connection.execute("""SELECT DISTINCT ON (content_sha256) content_sha256, original_path
                FROM image_aliases WHERE dataset_id=%s AND content_sha256 = ANY(%s) ORDER BY content_sha256, ingest_date, alias_id""",
                (dataset_id, [bytes.fromhex(value) for value in set(hashes.values())]))}
    reviewers = dict(get_user_model().objects.filter(id__in={row.reviewer_id for _, row in rows if row.reviewer_id}).values_list("id", "username"))
    result = []
    for (_, job, frame), row in rows:
        sha = hashes.get((job, frame)) if frame is not None else None
        result.append(FrameRow(job_id=job, task_id=report.tasks[job], frame=frame, image=names.get(sha) if sha else None,
            content_sha256=sha, working_ms=row.working_ms, first_seen=row.first_seen, last_seen=row.last_seen,
            edited_at=row.edited_at, result=row.result, reason=row.reason,
            reviewer=reviewers.get(row.reviewer_id) if row.reviewer_id else None, reviewed_at=row.reviewed_at, returned=row.returned))
    return sorted(result, key=lambda item: (item.job_id, item.frame if item.frame is not None else -1))
