"""Read activity by actor, job and recorded stage within one partner engagement."""

from datetime import timedelta
from typing import Literal

from django.shortcuts import get_object_or_404
from django.utils import timezone
from fastapi import HTTPException
from pydantic import BaseModel, Field
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from cvat.apps.dataset_hub.partner_views import engagement_jobs, require_reviewer
from cvat.apps.engine.models import HubDatasetEngagement
from storage_api.routers.workforce import EventTime, event_query


class ActivityQuery(serializers.Serializer):
    days = serializers.IntegerField(min_value=1, max_value=90)
    page = serializers.IntegerField(min_value=1, max_value=10000)


class JobReference(BaseModel):
    id: int = Field(gt=0)
    task_id: int = Field(gt=0)


class WorkTimeRow(BaseModel):
    user_id: int = Field(gt=0)
    name: str = Field(min_length=1)
    job_id: int = Field(gt=0)
    stage: Literal["annotation", "validation", "acceptance", "unclassified"]
    working_ms: int = Field(ge=0)
    last_seen: EventTime
    total: int = Field(ge=0)


class ActivityUnavailable(APIException):
    status_code = 503


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def engagement_activity(request: Request, engagement_id: int) -> Response:
    engagement = get_object_or_404(HubDatasetEngagement, pk=engagement_id)
    require_reviewer(request, engagement)
    query = ActivityQuery(data=request.query_params)
    query.is_valid(raise_exception=True)
    now = timezone.now()
    if engagement.closed_at is not None:
        if engagement.summary is None:
            raise ValidationError("Closed engagement is missing its saved job list")
        references = [JobReference.model_validate(job) for job in engagement.summary.get("history_jobs", engagement.summary["jobs"])]
        jobs = {job.id: job.task_id for job in references}
    else:
        from cvat.apps.engine.models import Job
        tasks = engagement_jobs(engagement).values_list("segment__task_id", flat=True)
        jobs = dict(Job.objects.filter(segment__task_id__in=tasks, type="annotation").values_list("pk", "segment__task_id"))
    from cvat.apps.dataset_hub.partner_scope import partner_membership
    from cvat.apps.dataset_hub.partner_groups import scoped_review_jobs
    from cvat.apps.engine.models import Job
    member = partner_membership(request.user.pk)
    if member is not None and not member.administrator:
        visible = set(scoped_review_jobs(Job.objects.filter(pk__in=jobs), request.user.pk).values_list("pk", flat=True))
        jobs = {identifier: task for identifier, task in jobs.items() if identifier in visible}
    if not jobs:
        return Response({"items": [], "total": 0})
    parameters: dict[str, int | list[int] | str] = {
        "jobs": list(jobs), "started": max(engagement.created_at, now - timedelta(days=query.validated_data["days"])).isoformat(),
        "ended": (engagement.closed_at or now).isoformat(), "offset": (query.validated_data["page"] - 1) * 20,
    }
    try:
        result = event_query(engagement.dataset_id, """SELECT user_id,job_id,argMax(user_name,timestamp) AS name,
            if(JSONExtractString(payload,'job_stage') IN ('annotation','validation','acceptance'),
                JSONExtractString(payload,'job_stage'),'unclassified') AS stage,
            sum(JSONExtractInt(payload,'working_time')) AS working_ms,max(timestamp) AS last_seen,
            count() OVER () AS total FROM events
            WHERE scope='send:working_time' AND job_id IN {jobs:Array(UInt64)} AND user_id > 0
            AND timestamp >= parseDateTime64BestEffort({started:String})
            AND timestamp <= parseDateTime64BestEffort({ended:String})
            GROUP BY user_id,job_id,stage ORDER BY working_ms DESC,user_id,job_id,stage
            LIMIT 20 OFFSET {offset:UInt64}""", parameters)
    except HTTPException as error:
        raise ActivityUnavailable(detail=str(error.detail)) from error
    rows = [WorkTimeRow.model_validate(dict(zip(result.column_names, row))) for row in result.result_rows]
    return Response({"items": [{**row.model_dump(mode="json", exclude={"total"}), "task_id": jobs[row.job_id]}
        for row in rows], "total": rows[0].total if rows else 0})
