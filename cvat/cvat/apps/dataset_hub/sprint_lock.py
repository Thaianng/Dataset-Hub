"""Partner work stops when its sprint ends.

An engagement is locked once one of its sprints has ended and no sprint covers today: partner accounts keep
read access but can no longer label, review, assign or redistribute. The allocation worker then hands the
engagement over once per ended sprint: unfinished jobs move to acceptance, where the Hub acceptance pool
fixes and accepts them without the partner's per-image approvals. A new sprint lifts the lock.

A job acceptance sends back is the exception: the partner corrects, reviews and resubmits it while the rest of
the engagement stays locked.
"""

import logging
from datetime import date
from uuid import UUID

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from storage_api.app import app as hub_application

from cvat.apps.engine.models import (
    HubDatasetEngagement,
    HubJobHandover,
    HubPartnerSprint,
    HubSprintHandover,
    Job,
)

logger = logging.getLogger(__name__)
LOCKED_MESSAGE = "The sprint for this dataset has ended: partner work is read-only until a new sprint starts"


def sprint_today() -> date:
    from cvat.apps.dataset_hub.partner_sprints import SPRINT_TIMEZONE
    return timezone.localdate(timezone=SPRINT_TIMEZONE)


def engagement_locked(engagement_id: int, today: date | None = None) -> bool:
    today = today or sprint_today()
    sprints = HubPartnerSprint.objects.filter(engagements=engagement_id)
    return sprints.filter(ends_on__lt=today).exists() and not sprints.filter(starts_on__lte=today, ends_on__gte=today).exists()


def locked_engagement(user_id: int, dataset_id: UUID | None) -> HubDatasetEngagement | None:
    """The caller's open engagement on the dataset when the caller is a partner member and its sprint has ended."""
    if dataset_id is None:
        return None
    from cvat.apps.dataset_hub.partner_scope import partner_membership
    member = partner_membership(user_id)
    if member is None:
        return None
    engagement = HubDatasetEngagement.objects.filter(partner_id=member.partner_id, dataset_id=dataset_id, closed_at=None).first()
    return engagement if engagement is not None and engagement_locked(engagement.pk) else None


def returned_for_correction(job: Job, engagement: HubDatasetEngagement) -> bool:
    """Whether acceptance sent this job back after the sprint ended.

    The handover moves every unfinished job to acceptance, so a job that existed then and is back in annotation
    or validation can only have been returned. Until the latest ended sprint is handed over, nothing qualifies.
    """
    if job.stage == "acceptance":
        return False
    sprint = HubPartnerSprint.objects.filter(engagements=engagement, ends_on__lt=sprint_today()).order_by("-ends_on", "-pk").first()
    return HubSprintHandover.objects.filter(sprint=sprint, engagement=engagement, created_at__gte=job.created_date).exists()


def job_locked(user_id: int, job: Job) -> bool:
    engagement = locked_engagement(user_id, hub_application.state.storage.database.cvat_task_dataset(job.segment.task_id))
    return engagement is not None and not returned_for_correction(job, engagement)


def require_job_unlocked(user_id: int, job: Job) -> None:
    if job_locked(user_id, job):
        raise PermissionDenied(LOCKED_MESSAGE)


def require_engagement_unlocked(user_id: int, engagement: HubDatasetEngagement) -> None:
    if locked_engagement(user_id, engagement.dataset_id) is not None:
        raise PermissionDenied(LOCKED_MESSAGE)


def handed_over(job: Job) -> bool:
    return HubJobHandover.objects.filter(job=job).exists()


def hand_over_ended_sprints() -> list[int]:
    """Move unfinished jobs of every newly locked engagement to acceptance; returns the moved job ids."""
    moved: list[int] = []
    today = sprint_today()
    for sprint in HubPartnerSprint.objects.filter(ends_on__lt=today).order_by("ends_on", "pk"):
        engagements = sprint.engagements.filter(closed_at=None, released_version=None).exclude(
            Q(sprint_handovers__sprint=sprint))
        for engagement in engagements:
            if engagement_locked(engagement.pk, today):
                moved.extend(hand_over(sprint, engagement))
    return moved


def hand_over(sprint: HubPartnerSprint, engagement: HubDatasetEngagement) -> list[int]:
    from cvat.apps.dataset_hub import audit
    from cvat.apps.dataset_hub.acceptance_desk import route_to_reviewer
    from cvat.apps.dataset_hub.partner_views import engagement_jobs
    from cvat.apps.dataset_hub.workforce_capacity import capacity_transaction
    with capacity_transaction():
        if HubSprintHandover.objects.filter(sprint=sprint, engagement=engagement).exists():
            return []
        jobs = list(engagement_jobs(engagement).filter(stage__in=["annotation", "validation"]).order_by("pk"))
        now = timezone.now()
        for job in jobs:
            Job.objects.filter(pk=job.pk).update(stage="acceptance", state="new", updated_date=now)
            HubJobHandover.objects.update_or_create(job=job, defaults={"sprint": sprint, "previous_stage": job.stage})
            route_to_reviewer(job, engagement.dataset_id, engagement.created_by)
        ids = [job.pk for job in jobs]
        HubSprintHandover.objects.create(sprint=sprint, engagement=engagement, job_ids=ids)
        audit.record(None, "workflow", "sprint.handed_over", actor_id=None, partner_id=engagement.partner_id,
            target=f"{sprint.name} / engagement #{engagement.pk}",
            detail={"sprint_id": sprint.pk, "engagement_id": engagement.pk, "jobs": len(ids), "job_ids": ids[:500]})
    logger.info("Sprint ended: moved unfinished jobs to acceptance",
        extra={"sprint_id": sprint.pk, "engagement_id": engagement.pk, "jobs": len(ids)})
    return ids
