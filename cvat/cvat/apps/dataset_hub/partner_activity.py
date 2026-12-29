"""Read activity by actor, job and recorded stage within one partner engagement."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone as datetime_timezone
from typing import Literal
from uuid import UUID

from django.shortcuts import get_object_or_404
from django.utils import timezone
from pydantic import BaseModel, Field
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from cvat.apps.dataset_hub.partner_views import engagement_jobs, require_reviewer
from cvat.apps.dataset_hub.partner_groups import scoped_review_jobs
from cvat.apps.dataset_hub.partner_scope import partner_membership
from cvat.apps.engine.models import HubDatasetEngagement, HubPartnerMember, Job
from storage_api.errors import ActivityUnavailableError
from storage_api.work_events import EventParameters, EventTime, event_query


class ActivityPeriod(serializers.Serializer):
    days = serializers.IntegerField(min_value=1, max_value=90)


class ActivityQuery(ActivityPeriod):
    page = serializers.IntegerField(min_value=1, max_value=10000)


class JobReference(BaseModel):
    id: int = Field(gt=0)
    task_id: int = Field(gt=0)


class PersonTimeRow(BaseModel):
    user_id: int = Field(gt=0)
    name: str = Field(min_length=1)
    stage: Literal["annotation", "validation", "acceptance", "unclassified"]
    working_ms: int = Field(ge=0)
    last_seen: EventTime


class WorkTimeRow(BaseModel):
    user_id: int = Field(gt=0)
    name: str = Field(min_length=1)
    job_id: int = Field(gt=0)
    stage: Literal["annotation", "validation", "acceptance", "unclassified"]
    working_ms: int = Field(ge=0)
    last_seen: EventTime
    total: int = Field(ge=0)
    total_working_ms: int = Field(ge=0)


class ActivityUnavailable(APIException):
    status_code = 503


@dataclass(frozen=True)
class ActivityWindow:
    dataset_id: UUID
    job_tasks: dict[int, int]
    started: datetime
    ended: datetime


def activity_job_references(engagement: HubDatasetEngagement, member: HubPartnerMember | None) -> dict[int, int]:
    if engagement.closed_at is not None:
        if engagement.summary is None:
            raise ValidationError("Closed engagement is missing its saved job list")
        references = [JobReference.model_validate(job) for job in engagement.summary.get("history_jobs", engagement.summary["jobs"])]
        jobs = {job.id: job.task_id for job in references}
    else:
        tasks = engagement_jobs(engagement).values_list("segment__task_id", flat=True)
        jobs = dict(Job.objects.filter(segment__task_id__in=tasks, type="annotation").values_list("pk", "segment__task_id"))
    if member is not None and member.reviewer and not member.administrator:
        visible = set(scoped_review_jobs(Job.objects.filter(pk__in=jobs), member.user_id).values_list("pk", flat=True))
        return {identifier: task for identifier, task in jobs.items() if identifier in visible}
    return jobs


def window_filter(windows: list[ActivityWindow], actor: int | None, parameters: EventParameters) -> str:
    """ClickHouse predicate for work time inside each window's jobs, optionally for one actor."""
    predicates: list[str] = []
    for index, window in enumerate(windows):
        parameters[f"jobs_{index}"] = list(window.job_tasks)
        parameters[f"started_{index}"] = window.started.astimezone(datetime_timezone.utc).isoformat()
        parameters[f"ended_{index}"] = window.ended.astimezone(datetime_timezone.utc).isoformat()
        predicates.append(f"""(job_id IN {{jobs_{index}:Array(UInt64)}}
            AND timestamp >= parseDateTime64BestEffort({{started_{index}:String}}, 6, 'UTC')
            AND timestamp < parseDateTime64BestEffort({{ended_{index}:String}}, 6, 'UTC'))""")
    actor_filter = ""
    if actor is not None:
        parameters["actor"] = actor
        actor_filter = "AND user_id = {actor:UInt64}"
    return f"scope='send:working_time' AND user_id > 0 {actor_filter} AND ({' OR '.join(predicates)})"


def work_time_by_person(windows: list[ActivityWindow], actor: int | None) -> dict[int, int]:
    """Total working milliseconds per person across the windows."""
    if not windows:
        return {}
    parameters: EventParameters = {}
    condition = window_filter(windows, actor, parameters)
    try:
        result = event_query(f"""SELECT user_id, sum(JSONExtractInt(payload,'working_time')) AS working_ms
            FROM events WHERE {condition} GROUP BY user_id""", parameters, subject=f"dataset {windows[0].dataset_id}")
    except ActivityUnavailableError as error:
        raise ActivityUnavailable(detail=str(error)) from error
    return {int(user_id): int(working_ms) for user_id, working_ms in result.result_rows}


STAGE = """if(JSONExtractString(payload,'job_stage') IN ('annotation','validation','acceptance'),
                JSONExtractString(payload,'job_stage'),'unclassified')"""


def work_time_by_stage(windows: list[ActivityWindow]) -> list[PersonTimeRow]:
    """Totals per person and stage in one read, so new events cannot shift rows between pages."""
    if not windows:
        return []
    parameters: EventParameters = {}
    condition = window_filter(windows, None, parameters)
    try:
        result = event_query(f"""SELECT user_id,argMax(user_name,timestamp) AS name,{STAGE} AS stage,
            sum(JSONExtractInt(payload,'working_time')) AS working_ms,max(timestamp) AS last_seen
            FROM events WHERE {condition} GROUP BY user_id,stage ORDER BY user_id,stage""",
            parameters, subject=f"dataset {windows[0].dataset_id}")
    except ActivityUnavailableError as error:
        raise ActivityUnavailable(detail=str(error)) from error
    return [PersonTimeRow.model_validate(dict(zip(result.column_names, row))) for row in result.result_rows]


def work_time_page(windows: list[ActivityWindow], actor: int | None, page: int) -> Response:
    if not windows:
        return Response({"items": [], "total": 0, "total_working_ms": 0})

    parameters: EventParameters = {"offset": (page - 1) * 20}
    job_tasks: dict[int, int] = {}
    for window in windows:
        job_tasks.update(window.job_tasks)
    condition = window_filter(windows, actor, parameters)
    try:
        result = event_query(f"""SELECT user_id,job_id,argMax(user_name,timestamp) AS name,
            {STAGE} AS stage,
            sum(JSONExtractInt(payload,'working_time')) AS working_ms,max(timestamp) AS last_seen,
            count() OVER () AS total, sum(working_ms) OVER () AS total_working_ms FROM events
            WHERE {condition}
            GROUP BY user_id,job_id,stage ORDER BY working_ms DESC,user_id,job_id,stage
            LIMIT 20 OFFSET {{offset:UInt64}}""", parameters, subject=f"dataset {windows[0].dataset_id}")
    except ActivityUnavailableError as error:
        raise ActivityUnavailable(detail=str(error)) from error
    rows = [WorkTimeRow.model_validate(dict(zip(result.column_names, row))) for row in result.result_rows]
    return Response({
        "items": [{**row.model_dump(mode="json", exclude={"total", "total_working_ms"}), "task_id": job_tasks[row.job_id]}
                  for row in rows],
        "total": rows[0].total if rows else 0, "total_working_ms": rows[0].total_working_ms if rows else 0,
    })


def activity_windows(request: Request, engagement: HubDatasetEngagement, days: int) -> list[ActivityWindow]:
    now = timezone.now()
    jobs = activity_job_references(engagement, partner_membership(request.user.pk))
    started = max(engagement.created_at, now - timedelta(days=days))
    ended = engagement.closed_at or now
    return [ActivityWindow(engagement.dataset_id, jobs, started, ended)] if jobs and started < ended else []


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def engagement_activity(request: Request, engagement_id: int) -> Response:
    engagement = get_object_or_404(HubDatasetEngagement, pk=engagement_id)
    require_reviewer(request, engagement)
    query = ActivityQuery(data=request.query_params)
    query.is_valid(raise_exception=True)
    return work_time_page(activity_windows(request, engagement, query.validated_data["days"]),
        None, query.validated_data["page"])


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def engagement_activity_people(request: Request, engagement_id: int) -> Response:
    engagement = get_object_or_404(HubDatasetEngagement, pk=engagement_id)
    require_reviewer(request, engagement)
    query = ActivityPeriod(data=request.query_params)
    query.is_valid(raise_exception=True)
    rows = work_time_by_stage(activity_windows(request, engagement, query.validated_data["days"]))
    return Response({"items": [row.model_dump(mode="json") for row in rows]})
