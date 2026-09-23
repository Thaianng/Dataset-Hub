"""Enforce two-level review and per-job rejection quotas under the capacity lock.

Native job assignee always identifies the annotator. Reviewers share the dataset
review queue; reviewer approval is required before the manager completes a job.
"""

from typing import TYPE_CHECKING
from uuid import UUID

import psycopg
from django.contrib.auth import get_user_model
from django.db.models import F
from pydantic import BaseModel
from rest_framework.exceptions import PermissionDenied, ValidationError

from storage_api.settings import load_settings
from storage_api.db import workforce_planning as store
from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict, active_annotation_jobs, capacity_task_ids, image_capacities

if TYPE_CHECKING:
    from cvat.apps.engine.models import Job


class ReviewTeam(BaseModel):
    dataset_id: UUID
    revision: int
    manager_id: int | None
    reviewers: list[int]
    annotators: list[int]
    rejection_limit: int


def team_for_task(task_id: int) -> ReviewTeam | None:
    """Resolve active role grants without blocking saved-label reads for stale teams."""
    from cvat.apps.engine.models import HubWorkforceLimit

    limit = HubWorkforceLimit.objects.filter(pk=1).first()
    if limit is None or limit.max_rejections_per_unit is None:
        return None
    with psycopg.connect(load_settings().database_url, connect_timeout=5) as db:
        row = db.execute("SELECT dataset_id FROM cvat_tasks WHERE task_id=%s AND NOT archived", (task_id,)).fetchone()
        if row is None:
            return None
        team = store.team(db, row[0])
        if team is None:
            return None
        people = {person.id: person.cvat_id for person in store.people(db)}
    active = set(get_user_model().objects.filter(pk__in=people.values(), is_active=True).values_list("pk", flat=True))
    people = {person: native_id for person, native_id in people.items() if native_id in active}
    return ReviewTeam(dataset_id=row[0], revision=team.revision, manager_id=people.get(team.manager_id),
        reviewers=[people[person] for person in team.reviewer_ids if person in people],
        annotators=[people[person] for person in team.annotator_ids if person in people], rejection_limit=limit.max_rejections_per_unit)


def can_review(team: ReviewTeam, job: "Job", actor: int) -> bool:
    if job.stage == "validation":
        return actor in team.reviewers and actor != job.assignee_id
    if job.stage == "acceptance":
        return actor == team.manager_id and actor != job.assignee_id
    return False


def validate_rejected_frames(job: "Job", frames: list[int]) -> None:
    if not frames or len(set(frames)) != len(frames) or not set(frames).issubset(set(job.segment.frame_set)):
        raise ValidationError("Rejected frames must be distinct frames belonging to this job")


def rejection_key(job: "Job") -> str:
    return f"job:{job.pk}"


def record_rejection(job: "Job", team: ReviewTeam, annotator_id: int) -> int:
    from cvat.apps.engine.models import HubRejectionCount

    counter, created = HubRejectionCount.objects.get_or_create(dataset_id=team.dataset_id,
        annotator_id=annotator_id, unit_key=rejection_key(job), defaults={"count": 1})
    if created:
        return 1
    HubRejectionCount.objects.filter(pk=counter.pk).update(count=F("count") + 1)
    counter.refresh_from_db(fields=["count"])
    return counter.count


def eligible_annotators(job: "Job", team: ReviewTeam) -> list[int]:
    from cvat.apps.engine.models import HubRejectionCount

    blocked = set(HubRejectionCount.objects.filter(dataset_id=team.dataset_id, unit_key=rejection_key(job),
        count__gte=team.rejection_limit).values_list("annotator_id", flat=True))
    return list(get_user_model().objects.filter(pk__in=set(team.annotators) - blocked, is_active=True).values_list("pk", flat=True))


def replacement(job: "Job", team: ReviewTeam) -> int | None:
    from cvat.apps.engine.models import HubWorkforceLimit, Job

    limit = HubWorkforceLimit.objects.get(pk=1)
    eligible = eligible_annotators(job, team)
    loads = {person: (0, 0) for person in eligible}
    for active in Job.objects.filter(active_annotation_jobs(), type="annotation", assignee_id__in=eligible,
            segment__task_id__in=capacity_task_ids()).exclude(pk=job.pk).select_related("segment__task__data"):
        count, images = loads[active.assignee_id]
        loads[active.assignee_id] = (count + 1, images + active.segment.frame_count)
    image_limits = image_capacities(eligible)
    available = [person for person in eligible if loads[person][0] < limit.max_active_jobs
        and (person not in image_limits or loads[person][1] + job.segment.frame_count <= image_limits[person])]
    if job.assignee_id in available:
        return job.assignee_id
    return min(available, key=lambda person: (loads[person][1], loads[person][0], person)) if available else None


def transition(job: "Job", values: dict[str, object], actor: int | None) -> dict[str, object]:
    from cvat.apps.engine.models import HubAllocation, HubJobReview, HubRejectionCount

    team = team_for_task(job.segment.task_id)
    if team is None:
        return values
    updated = dict(values)
    frames = updated.pop("hub_rejected_frames", None)
    stage = str(updated.get("stage", job.stage))
    state = str(updated.get("state", "new" if stage != job.stage else job.state))
    target = (stage, state)
    previous = (job.stage, job.state)
    if target == previous:
        if frames is not None:
            raise CapacityConflict("This rejection has already been applied; refresh the job")
        if "assignee" in updated and updated["assignee"] != job.assignee_id and job.stage != "annotation":
            raise CapacityConflict("Return the job for correction before changing its annotator")
        if "assignee" in updated and updated["assignee"] is not None:
            if updated["assignee"] not in team.annotators:
                raise ValidationError("Assignee must belong to the dataset annotator team")
            if updated["assignee"] not in eligible_annotators(job, team):
                raise CapacityConflict("This annotator has reached the rejection limit for this job")
        return updated
    if actor is None:
        raise PermissionDenied("An authenticated actor is required to change the review workflow")
    if "assignee" in updated and updated["assignee"] != job.assignee_id:
        raise ValidationError("Change the assignee separately from a review transition")
    if state == "rejected":
        if not can_review(team, job, actor) or job.assignee_id is None:
            raise PermissionDenied("Only the reviewer or acceptance manager for the current stage may reject this job")
        selected = list(job.segment.frame_set) if frames is None else frames
        if not isinstance(selected, list) or any(type(frame) is not int for frame in selected):
            raise ValidationError("hub_rejected_frames must be a list of frame numbers")
        validate_rejected_frames(job, selected)
        record_rejection(job, team, job.assignee_id)
        HubJobReview.objects.filter(job=job).delete()
        assignee = replacement(job, team)
        if assignee is None:
            HubAllocation.objects.get_or_create(dataset_id=team.dataset_id, defaults={
                "team_revision": team.revision, "annotator_ids": team.annotators, "error": ""})
        return {**updated, "stage": "annotation", "state": "rejected", "assignee": assignee}
    if frames is not None:
        raise ValidationError("Rejected frames are only accepted with state=rejected")
    if job.stage == "annotation" and target == ("validation", "new"):
        if actor != job.assignee_id or job.assignee_id not in team.annotators:
            raise PermissionDenied("Only the assigned annotator may submit this job")
        HubJobReview.objects.filter(job=job).delete()
    elif job.stage == "validation" and target == ("acceptance", "new"):
        if not can_review(team, job, actor):
            raise PermissionDenied("Only a dataset reviewer may send this job for acceptance")
        HubJobReview.objects.update_or_create(job=job, defaults={"reviewed_by": actor})
    elif job.stage == "acceptance" and target == ("acceptance", "completed"):
        if not can_review(team, job, actor):
            raise PermissionDenied("Only the dataset manager may complete acceptance")
        if not HubJobReview.objects.filter(job=job, reviewed_by__in=team.reviewers).exists():
            raise CapacityConflict("Reviewer approval is missing or its reviewer left the team; return this job for review first")
    elif job.stage == "acceptance" and target == ("validation", "new"):
        if actor != team.manager_id:
            raise PermissionDenied("Only the dataset manager may request another review")
        HubJobReview.objects.filter(job=job).delete()
    elif stage == job.stage and stage in {"validation", "acceptance"} and state in {"new", "in progress"}:
        if not can_review(team, job, actor) or job.state == "completed":
            raise PermissionDenied("Only the reviewer for this stage may change review progress")
    elif job.stage == "annotation" and stage == "annotation" and state in {"new", "in progress"}:
        if actor != job.assignee_id or actor not in team.annotators:
            raise PermissionDenied("Only the assigned annotator may change annotation progress")
    else:
        raise CapacityConflict("Required workflow: annotation → validation/new → acceptance/new → acceptance/completed. Reject to return for corrections.")
    return updated


def review_task_ids(actor: int) -> list[int]:
    from cvat.apps.engine.models import HubWorkforceLimit

    if not HubWorkforceLimit.objects.filter(pk=1, max_rejections_per_unit__isnull=False).exists():
        return []
    with psycopg.connect(load_settings().database_url, connect_timeout=5) as db:
        rows = db.execute("""SELECT t.task_id FROM cvat_tasks t
            JOIN workforce_team_drafts w USING(dataset_id)
            JOIN datasets d USING(dataset_id)
            JOIN users u ON u.cvat_user_id=%s AND u.disabled_at IS NULL
            WHERE NOT t.archived AND t.ready AND d.working_revert_version IS NULL
            AND (w.configuration->>'manager_id'=u.user_id::text
                OR w.configuration->'reviewer_ids' ? u.user_id::text)""", (actor,)).fetchall()
    return [row[0] for row in rows]


def sync_project_managers() -> None:
    from cvat.apps.engine.models import HubWorkforceLimit, Project
    from django.utils import timezone

    if not HubWorkforceLimit.objects.filter(pk=1, max_rejections_per_unit__isnull=False).exists():
        return
    with psycopg.connect(load_settings().database_url, connect_timeout=5) as db:
        rows = db.execute("""SELECT p.project_id,u.cvat_user_id FROM cvat_projects p
            JOIN workforce_team_drafts w USING(dataset_id)
            JOIN users u ON u.user_id::text=w.configuration->>'manager_id'
            WHERE u.disabled_at IS NULL AND u.cvat_user_id IS NOT NULL""").fetchall()
    for project_id, manager_id in rows:
        Project.objects.filter(pk=project_id).exclude(assignee_id=manager_id).update(
            assignee_id=manager_id, assignee_updated_date=timezone.now())


def rejection_exclusions(jobs: list["Job"]) -> dict[int, set[int]]:
    from cvat.apps.engine.models import HubRejectionCount

    if not jobs:
        return {}
    team = team_for_task(jobs[0].segment.task_id)
    if team is None or not HubRejectionCount.objects.filter(dataset_id=team.dataset_id, count__gte=team.rejection_limit).exists():
        return {}
    return {job.pk: set(team.annotators) - set(eligible_annotators(job, team)) for job in jobs}
