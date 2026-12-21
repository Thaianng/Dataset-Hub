"""Serialize native job assignment and Hub allocation against one activated capacity.

The lock lives in CVAT's transaction, alongside native assignee/stage/state writes.
No remote PATCH is issued while holding it: allocation uses the native serializer.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import wraps
from typing import TYPE_CHECKING

import psycopg
from django.db import connection, transaction
from django.db.models import Q
from pydantic import BaseModel
from rest_framework.exceptions import APIException

if TYPE_CHECKING:
    from cvat.apps.engine.models import Job
    from cvat.apps.engine.serializers import JobWriteSerializer


class CapacityConflict(APIException):
    status_code = 409
    default_code = "annotator_capacity_exceeded"


class CapacityUnavailable(APIException):
    status_code = 503
    default_code = "annotator_capacity_unavailable"


class TargetAssignment(BaseModel):
    assignee_id: int | None
    stage: str
    state: str


@contextmanager
def capacity_transaction() -> Iterator[None]:
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [708634921])
        yield


@contextmanager
def annotation_transaction() -> Iterator[None]:
    """Allow independent task edits while excluding assignment, restore and release."""
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock_shared(%s)", [708634921])
        yield


def active_annotation_jobs() -> Q:
    return Q(hub_retired=False) & ((Q(stage="annotation") & ~Q(state="completed")) | Q(state="rejected"))


def image_capacities(user_ids: list[int]) -> dict[int, int]:
    from cvat.apps.engine.models import HubAnnotatorCapacity

    return dict(HubAnnotatorCapacity.objects.filter(user_id__in=user_ids,
        max_active_images__isnull=False).values_list("user_id", "max_active_images"))


def capacity_task_ids() -> list[int]:
    """Read through the shared query without requiring an ASGI lifespan in workers."""
    from storage_api.db.cvat import managed_task_ids
    from storage_api.settings import load_settings

    try:
        with psycopg.connect(load_settings().database_url, connect_timeout=5) as metadata:
            return managed_task_ids(metadata)
    except psycopg.OperationalError as error:
        raise CapacityUnavailable(f"Cannot check job capacity: Hub metadata database is unavailable: {error}") from error


def guard_job_capacity(
    handler: Callable[["JobWriteSerializer", "Job", dict[str, object]], "Job"],
) -> Callable[["JobWriteSerializer", "Job", dict[str, object]], "Job"]:
    @wraps(handler)
    def guarded(serializer: "JobWriteSerializer", instance: "Job", values: dict[str, object]) -> "Job":
        from cvat.apps.engine.models import HubWorkforceLimit, Job
        from django.utils import timezone

        with capacity_transaction():
            instance.refresh_from_db()
            from storage_api.settings import load_settings
            with psycopg.connect(load_settings().database_url, connect_timeout=5) as metadata:
                deleting = metadata.execute("SELECT 1 FROM cvat_assignment_deletions d JOIN cvat_tasks t USING(dataset_id) WHERE t.task_id=%s", (instance.segment.task_id,)).fetchone()
            if deleting:
                raise CapacityConflict("Assignment deletion is pending; finish it before changing job assignment or review state")
            if "view" in serializer.context and "request" in serializer.context:
                serializer.context["view"].check_object_permissions(serializer.context["request"], instance)
            from cvat.apps.dataset_hub.workforce_review import transition
            request = serializer.context.get("request")
            actor = request.user.pk if request is not None else serializer.context.get("hub_actor_id")
            requested_assignee = "assignee" in values
            if serializer.context.get("hub_version_restore") is not True:
                held_stage = instance.stage
                values = transition(instance, values, actor)
                if request is not None and held_stage == "acceptance" and values.get("stage", held_stage) != held_stage:
                    from cvat.apps.dataset_hub.acceptance_returns import (
                        open_issue_notes,
                        record_cvat_return,
                    )
                    record_cvat_return(request, instance, open_issue_notes(instance))
            # A rejection keeps the annotator only while they have room; otherwise the job waits for allocation.
            returned = not requested_assignee and values.get("state") == "rejected" and values.get("assignee") is not None
            if values.get("state") in {"in progress", "completed", "rejected"} or values.get("stage") in {"validation", "acceptance"}:
                Job.objects.filter(pk=instance.pk, hub_started_at=None).update(hub_started_at=timezone.now())
            instance.refresh_from_db()
            from cvat.apps.dataset_hub.workforce_review import team_for_task
            from cvat.apps.engine.models import HubDatasetEngagement
            team = team_for_task(instance.segment.task_id)
            if team is not None and HubDatasetEngagement.objects.filter(dataset_id=team.dataset_id, closed_at=None).exists():
                return handler(serializer, instance, values)
            limit = HubWorkforceLimit.objects.filter(pk=1).first()
            if limit is None:
                return handler(serializer, instance, values)
            task_ids = capacity_task_ids()
            if instance.segment.task_id not in task_ids or instance.type != "annotation":
                return handler(serializer, instance, values)
            instance.refresh_from_db()
            stage = values.get("stage", instance.stage)
            target = TargetAssignment.model_validate({"assignee_id": values.get("assignee", instance.assignee_id),
                "stage": stage, "state": values.get("state", "new" if stage != instance.stage else instance.state)})
            active = (target.stage == "annotation" and target.state != "completed") or target.state == "rejected"
            if target.assignee_id is not None and active:
                assigned = Job.objects.filter(active_annotation_jobs(), segment__task_id__in=task_ids,
                    type="annotation", assignee_id=target.assignee_id).exclude(pk=instance.pk)
                count = assigned.count()
                full = None
                if count >= limit.max_active_jobs:
                    full = (f"Cannot assign job {instance.pk}: user {target.assignee_id} already has "
                        f"{count} active Hub jobs; limit={limit.max_active_jobs}. Choose another annotator or leave the job unassigned.")
                image_limit = image_capacities([target.assignee_id]).get(target.assignee_id)
                if full is None and image_limit is not None:
                    images = sum(job.segment.frame_count for job in assigned.select_related("segment__task__data"))
                    incoming = instance.segment.frame_count
                    if images + incoming > image_limit:
                        full = (f"Cannot assign job {instance.pk}: user {target.assignee_id} has "
                            f"{images} active images/pages, job requires {incoming}, limit={image_limit}. "
                            "Choose another annotator or increase their image quota in Accounts.")
                if full is not None:
                    if not returned:
                        raise CapacityConflict(full)
                    values = {**values, "assignee": None}
            return handler(serializer, instance, values)
    return guarded
