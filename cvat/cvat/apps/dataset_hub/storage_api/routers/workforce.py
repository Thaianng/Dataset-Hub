"""Dataset-scoped assignment and activity views over native CVAT jobs and events."""

from __future__ import annotations

from typing import Annotated, Literal, TYPE_CHECKING
from uuid import UUID

from django.contrib.auth import get_user_model
from django.db.models import Count, Q, QuerySet
from fastapi import APIRouter, HTTPException, Query, Request
from storage_api.native_database import NativeDatabaseRoute
from pydantic import BaseModel

if TYPE_CHECKING:
    from cvat.apps.engine.models import Job
from storage_api.cvat_client import CVATError, CVATRequestError, configured_cvat
from storage_api.deps import context, current_user, require_owner
from storage_api.work_events import EventRow, EventTime, event_query, work_logs, workflow_outcomes

router = APIRouter(route_class=NativeDatabaseRoute, prefix="/v1/datasets/{dataset_id}/workforce")
admin_router = APIRouter(route_class=NativeDatabaseRoute, prefix="/v1/admin/annotators")


class Person(BaseModel):
    id: int
    name: str


class JobItem(BaseModel):
    id: int
    task_id: int
    task_name: str
    assignee_id: int | None
    assignee_name: str | None
    images: int
    stage: str
    state: str
    can_review: bool
    two_level_review: bool


class JobPage(BaseModel):
    partner_managed: bool
    manager: bool
    can_annotate: bool
    current_user_id: int | None
    candidates: list[Person]
    total: int
    unassigned: int
    pending: int
    approved: int
    items: list[JobItem]


def access(dataset_id: UUID, request: Request) -> tuple[bool, int | None]:
    storage = context(request)
    row = require_owner(storage, request, dataset_id, min_role="viewer")
    user = current_user(request)
    if user is None:
        raise HTTPException(403, "An authenticated user is required for workforce management")
    from storage_api.db import workforce_planning as store
    with storage.database.comparison_connection() as connection:
        team = store.team(connection, dataset_id)
    return user.is_admin or row["owner_id"] == user.user_id or (team is not None and team.manager_id == user.user_id), storage.database.cvat_user_id(user.user_id)


def dataset_jobs(dataset_id: UUID, request: Request) -> QuerySet[Job]:
    from cvat.apps.dataset_hub.dataset_jobs import dataset_annotation_jobs

    return dataset_annotation_jobs(context(request).database, dataset_id)


def pending_review() -> Q:
    return ((Q(stage__in=("validation", "acceptance")) & ~Q(stage="acceptance", state="completed"))
        | Q(stage="annotation", state="completed")) & ~Q(state="rejected")


def candidates(dataset_id: UUID, request: Request) -> list[Person]:
    database = context(request).database
    from cvat.apps.engine.models import HubWorkforceLimit
    from storage_api.db import workforce_planning as store
    if HubWorkforceLimit.objects.filter(pk=1, max_rejections_per_unit__isnull=False).exists():
        with database.comparison_connection() as connection:
            team = store.team(connection, dataset_id)
            if team is not None:
                ids = [person.cvat_id for person in store.people(connection) if person.id in team.annotator_ids]
                return [Person(id=user.id, name=user.username) for user in
                    get_user_model().objects.filter(id__in=ids, is_active=True).order_by("username")]
    owner = database.dataset_access(dataset_id)["owner_id"]
    members = database.list_dataset_members(dataset_id)
    hub_ids = {owner, *(member["user_id"] for member in members if member["role"] == "editor")}
    ids = [database.cvat_user_id(user_id) for user_id in hub_ids] + database.annotator_ids()
    return [Person(id=user.id, name=user.username) for user in
        get_user_model().objects.filter(id__in=[value for value in ids if value is not None], is_active=True).order_by("username")]


@router.get("/jobs", response_model=JobPage)
def jobs(dataset_id: UUID, request: Request, page: Annotated[int, Query(ge=1)], mine: bool,
         person: Annotated[int, Query(ge=0)], status: Literal["all", "unassigned", "pending", "approved"] ) -> JobPage:
    manager, user_id = access(dataset_id, request)
    queryset = dataset_jobs(dataset_id, request)
    from cvat.apps.dataset_hub.workforce_review import review_job_ids
    reviewing = user_id is not None and queryset.filter(pk__in=review_job_ids(user_id)).exists()
    if (not manager and not reviewing) or mine:
        queryset = queryset.filter(assignee_id=user_id) if user_id is not None else queryset.none()
    if person:
        queryset = queryset.filter(assignee_id=person)
    if status == "unassigned":
        queryset = queryset.filter(assignee_id__isnull=True)
    elif status == "pending":
        queryset = queryset.filter(pending_review())
    elif status == "approved":
        queryset = queryset.filter(stage="acceptance", state="completed")
    totals = queryset.aggregate(total=Count("id"), unassigned=Count("id", filter=Q(assignee_id__isnull=True)),
        pending=Count("id", filter=pending_review()),
        approved=Count("id", filter=Q(stage="acceptance", state="completed")))
    rows = queryset.select_related("segment__task", "assignee").order_by("id")[(page-1)*20:page*20]
    can_annotate = manager or context(request).database.dataset_member_role(dataset_id, current_user(request).user_id) == "editor"
    from cvat.apps.iam.dataset_hub_permissions import can_review_job
    from cvat.apps.dataset_hub.workforce_review import team_for_task
    from cvat.apps.engine.models import HubDatasetEngagement
    return JobPage(partner_managed=HubDatasetEngagement.objects.filter(dataset_id=dataset_id, closed_at=None).exists(), manager=manager, can_annotate=can_annotate, current_user_id=user_id, candidates=candidates(dataset_id, request) if manager else [],
        **totals, items=[JobItem(id=job.id, task_id=job.segment.task_id, task_name=job.segment.task.name,
            assignee_id=job.assignee_id, assignee_name=job.assignee.username if job.assignee else None,
            images=job.segment.frame_count, stage=job.stage, state=job.state,
            can_review=can_review_job(user_id, job) if user_id is not None else False,
            two_level_review=team_for_task(job.segment.task_id) is not None) for job in rows])


class Assignment(BaseModel):
    assignee_id: int | None


def change_job(dataset_id: UUID, job_id: int, request: Request, change: dict[str, int | str | list[int] | None]) -> None:
    from cvat.apps.engine.serializers import JobWriteSerializer
    from rest_framework.exceptions import APIException
    job = dataset_jobs(dataset_id, request).filter(pk=job_id).first()
    if job is None:
        raise HTTPException(404, "Job does not belong to this dataset")
    actor = context(request).database.cvat_user_id(current_user(request).user_id)
    try:
        serializer = JobWriteSerializer(job, data=change, partial=True, context={"hub_actor_id": actor})
        serializer.is_valid(raise_exception=True)
        serializer.save()
    except APIException as error:
        raise HTTPException(error.status_code, str(error.detail)) from error
    context(request).database.record_audit(current_user(request).user_id, "job.updated", dataset_id,
        {"job_id": job_id, **change})


@router.put("/jobs/{job_id}/assignee")
def assign(dataset_id: UUID, job_id: int, body: Assignment, request: Request) -> dict[str, bool]:
    manager, _ = access(dataset_id, request)
    if not manager:
        raise HTTPException(403, "Only the dataset owner or admin can assign jobs")
    if context(request).database.working_state(dataset_id).reverting_to is not None:
        raise HTTPException(409, "Finish the dataset update or revert before changing assignments")
    if not dataset_jobs(dataset_id, request).filter(id=job_id).exists():
        raise HTTPException(404, "Job does not belong to this dataset")
    if body.assignee_id is not None and body.assignee_id not in {person.id for person in candidates(dataset_id, request)}:
        raise HTTPException(422, "Assignee must be an active dataset owner or editor with CVAT login")
    change_job(dataset_id, job_id, request, {"assignee": body.assignee_id})
    return {"ok": True}


@router.post("/jobs/{job_id}/submit")
def submit(dataset_id: UUID, job_id: int, request: Request) -> dict[str, bool]:
    manager, user_id = access(dataset_id, request)
    require_owner(context(request), request, dataset_id, min_role="editor")
    job = dataset_jobs(dataset_id, request).filter(id=job_id).first()
    if job is None:
        raise HTTPException(404, "Job does not belong to this dataset")
    if not manager and (user_id is None or job.assignee_id != user_id):
        raise HTTPException(403, "Only the assignee or dataset manager can submit this job")
    if job.stage != "annotation":
        raise HTTPException(409, "Job is already in review or acceptance")
    change_job(dataset_id, job_id, request, {"stage": "validation", "state": "new"})
    return {"ok": True}


class Activity(BaseModel):
    user_id: int
    name: str
    working_ms: int
    changes: int
    last_seen: EventTime | None
    assigned: int
    in_progress: int
    pending: int
    approved: int
    rejected: int
    submitted_jobs: int
    accepted_jobs: int
    rejected_jobs: int
    submissions: int
    acceptances: int
    rejections: int
    accepted_images: int


class ActivityPage(BaseModel):
    items: list[Activity]


class AnnotatorJobItem(BaseModel):
    id: int
    task_id: int
    task_name: str
    dataset_id: UUID
    dataset_name: str
    images: int
    stage: str
    state: str
    partner: bool


class AnnotatorJobPage(BaseModel):
    total: int
    items: list[AnnotatorJobItem]


def require_hub_admin(request: Request) -> None:
    user = current_user(request)
    if user is None or not user.is_admin:
        raise HTTPException(403, "Only a Dataset Hub admin can view global annotator performance")


JOB_COUNT_FIELDS = ("assigned", "in_progress", "pending", "approved", "rejected")
OUTCOME_FIELDS = ("submitted_jobs", "accepted_jobs", "rejected_jobs", "submissions", "acceptances", "rejections", "accepted_images")


def job_counts(jobs: QuerySet[Job]) -> dict[int, dict[str, object]]:
    rows = jobs.values("assignee_id", "assignee__username").annotate(assigned=Count("id"),
        in_progress=Count("id", filter=Q(stage="annotation", state="in progress")),
        pending=Count("id", filter=pending_review()),
        approved=Count("id", filter=Q(stage="acceptance", state="completed")),
        rejected=Count("id", filter=Q(state="rejected")))
    return {row["assignee_id"]: row for row in rows}


def activity_item(person_id: int, name: str, logs: dict[int, EventRow], totals: dict[int, dict[str, object]],
                  outcomes: dict[int, EventRow]) -> Activity:
    """Event names win over the account name because they reflect what the person saw while working."""
    return Activity.model_validate({
        "user_id": person_id, "name": name, "working_ms": 0, "changes": 0, "last_seen": None, **logs.get(person_id, {}),
        **{key: totals.get(person_id, {}).get(key, 0) for key in JOB_COUNT_FIELDS},
        **{key: 0 for key in OUTCOME_FIELDS}, **outcomes.get(person_id, {}),
    })


class EventItem(BaseModel):
    timestamp: EventTime
    scope: str
    task_id: int | None
    job_id: int | None
    count: int | None


class EventPage(BaseModel):
    items: list[EventItem]
    more: bool


@router.get("/activity/{person_id}/events", response_model=EventPage)
def person_events(dataset_id: UUID, person_id: int, request: Request,
                  days: Annotated[int, Query(ge=1, le=90)], page: Annotated[int, Query(ge=1)]) -> EventPage:
    manager, user_id = access(dataset_id, request)
    if not manager and person_id != user_id:
        raise HTTPException(403, "You can only view your own activity")
    task_ids = [row.task_id for row in context(request).database.cvat_tasks(dataset_id)]
    if not task_ids:
        return EventPage(items=[], more=False)
    result = event_query("""SELECT timestamp,scope,task_id,job_id,count FROM events
        WHERE task_id IN {tasks:Array(UInt64)} AND user_id={person:UInt64}
        AND timestamp >= now() - toIntervalDay({days:UInt32})
        AND scope IN ('save:job','create:shapes','update:shapes','delete:shapes','create:tags','update:tags','delete:tags','load:job','update:job')
        ORDER BY timestamp DESC LIMIT 21 OFFSET {offset:UInt64}""",
        {"tasks":task_ids, "person":person_id, "days":days, "offset":(page-1)*20}, subject=f"dataset {dataset_id}")
    return EventPage(items=[EventItem.model_validate(dict(zip(result.column_names,row))) for row in result.result_rows[:20]],
        more=len(result.result_rows)>20)


@router.get("/activity", response_model=ActivityPage)
def activity(dataset_id: UUID, request: Request, days: Annotated[int, Query(ge=1, le=90)]) -> ActivityPage:
    manager, user_id = access(dataset_id, request)
    task_ids = [row.task_id for row in context(request).database.cvat_tasks(dataset_id)]
    if not task_ids or (not manager and user_id is None):
        return ActivityPage(items=[])
    people = None if manager else [user_id]
    subject = f"dataset {dataset_id}"
    logs = work_logs(task_ids, days, people, subject=subject)
    queryset = dataset_jobs(dataset_id, request).exclude(assignee_id=None)
    if not manager:
        queryset = queryset.filter(assignee_id=user_id)
    totals = job_counts(queryset)
    outcomes = workflow_outcomes(task_ids, days, people, subject=subject)
    return ActivityPage(items=[activity_item(person_id, totals.get(person_id, {}).get("assignee__username", ""),
        logs, totals, outcomes) for person_id in sorted(logs.keys() | totals.keys() | outcomes.keys())])


@admin_router.get("/performance", response_model=ActivityPage)
def annotator_performance(request: Request, days: Annotated[int, Query(ge=1, le=90)]) -> ActivityPage:
    from cvat.apps.engine.models import Job

    require_hub_admin(request)
    storage = context(request)
    task_ids = storage.database.all_cvat_task_ids()
    annotator_ids = storage.database.annotator_ids()
    if not annotator_ids:
        return ActivityPage(items=[])

    totals = job_counts(Job.objects.filter(segment__task_id__in=task_ids, type="annotation", assignee_id__in=annotator_ids))
    names = dict(
        get_user_model().objects.filter(id__in=annotator_ids, is_active=True).values_list("id", "username")
    )
    logs: dict[int, EventRow] = {}
    outcomes: dict[int, EventRow] = {}
    if task_ids:
        logs = work_logs(task_ids, days, annotator_ids, subject="all annotators")
        outcomes = workflow_outcomes(task_ids, days, annotator_ids, subject="all annotators")
    return ActivityPage(items=[activity_item(person_id, names[person_id], logs, totals, outcomes) for person_id in sorted(names)])


@admin_router.get("/{person_id}/jobs", response_model=AnnotatorJobPage)
def annotator_jobs(
    person_id: int,
    request: Request,
    page: Annotated[int, Query(ge=1)],
) -> AnnotatorJobPage:
    from cvat.apps.engine.models import HubDatasetEngagement, Job

    require_hub_admin(request)
    storage = context(request)
    if person_id not in storage.database.annotator_ids():
        raise HTTPException(404, f"Active annotator does not exist: person_id={person_id}")
    task_ids = storage.database.all_cvat_task_ids()
    queryset = Job.objects.filter(
        segment__task_id__in=task_ids,
        type="annotation",
        assignee_id=person_id,
    ).select_related("segment__task").order_by("state", "stage", "id")
    total = queryset.count()
    jobs = list(queryset[(page - 1) * 20:page * 20])
    datasets = storage.database.cvat_task_datasets([job.segment.task_id for job in jobs])
    partners = set(HubDatasetEngagement.objects.filter(closed_at=None,
        dataset_id__in={row["dataset_id"] for row in datasets.values()}).values_list("dataset_id", flat=True))
    return AnnotatorJobPage(total=total, items=[AnnotatorJobItem(
        id=job.id,
        task_id=job.segment.task_id,
        task_name=job.segment.task.name,
        dataset_id=datasets[job.segment.task_id]["dataset_id"],
        dataset_name=datasets[job.segment.task_id]["pretty_name"],
        images=job.segment.frame_count,
        stage=job.stage,
        state=job.state,
        partner=datasets[job.segment.task_id]["dataset_id"] in partners,
    ) for job in jobs])


class ReviewAction(BaseModel):
    action: Literal["review", "accept", "reject"]
    frames: list[int] | None


@router.post("/jobs/{job_id}/review")
def review_job(dataset_id: UUID, job_id: int, body: ReviewAction, request: Request) -> dict[str, bool]:
    _, actor = access(dataset_id, request)
    from cvat.apps.iam.dataset_hub_permissions import can_review_job
    job = dataset_jobs(dataset_id, request).filter(pk=job_id).first()
    if job is None:
        raise HTTPException(404, "Job does not belong to this dataset")
    if actor is None or not can_review_job(actor, job):
        raise HTTPException(403, "Only the reviewer or acceptance manager for this stage may review the job")
    changes: dict[str, int | str | list[int] | None]
    if body.action == "review":
        changes = {"stage": "acceptance", "state": "new"}
    elif body.action == "accept":
        changes = {"stage": "acceptance", "state": "completed"}
    else:
        changes = {"stage": "annotation", "state": "rejected"}
        if body.frames is not None:
            changes["hub_rejected_frames"] = body.frames
    change_job(dataset_id, job_id, request, changes)
    return {"ok": True}
