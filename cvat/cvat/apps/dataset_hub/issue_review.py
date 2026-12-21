"""Keep native issues within the same team, task lock and acceptance boundary as labels."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request

from cvat.apps.dataset_hub.acceptance_desk import awaits_acceptance, reports_acceptance_issues
from cvat.apps.dataset_hub.partner_scope import require_partner_task
from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict, annotation_transaction
from cvat.apps.dataset_hub.workforce_review import team_for_job
from cvat.apps.engine.models import HubDatasetEngagement, Job, Task
from cvat.apps.iam.dataset_hub_permissions import is_hub_admin
from storage_api.app import app as hub_application

IssueRole = Literal["admin", "reviewer", "annotator"]


def issue_role(job: Job, actor: int) -> IssueRole | None:
    if job.hub_retired:
        raise CapacityConflict("This job was redistributed; open its replacement job")
    require_partner_task(actor, job.segment.task_id)
    team = team_for_job(job)
    if team is None:
        return None
    if is_hub_admin(actor) or get_user_model().objects.filter(pk=actor, is_active=True, is_superuser=True).exists():
        return "admin"
    if actor in team.reviewers:
        return "reviewer"
    if actor == job.assignee_id and actor in team.annotators:
        return "annotator"
    if reports_acceptance_issues(job, actor):
        return "reviewer"
    raise PermissionDenied("Only this job's annotator, dataset reviewers, its acceptance reviewer and Hub administrators may access its issues")


@contextmanager
def issue_transaction(job_id: int, actor: int) -> Iterator[tuple[Job, IssueRole | None]]:
    with annotation_transaction():
        job = get_object_or_404(Job.objects.select_related("segment__task__data"), pk=job_id)
        Task.objects.select_for_update().get(pk=job.segment.task_id)
        job.refresh_from_db()
        role = issue_role(job, actor)
        if role is not None:
            dataset_id = hub_application.state.storage.database.cvat_task_dataset(job.segment.task_id)
            state = hub_application.state.storage.database.working_state(dataset_id)
            if state.reverting_to is not None or hub_application.state.storage.database.cvat_assignment_deletion(dataset_id) is not None:
                raise CapacityConflict("Dataset update is pending; finish it before changing review issues")
            if HubDatasetEngagement.objects.filter(dataset_id=dataset_id, closed_at=None, released_version__isnull=False).exists():
                raise CapacityConflict("This engagement has been published; its review issues are read-only")
        yield job, role


def withdraw_approval(request: Request, job: Job, frame: int, reason: str, notes: list[tuple[int | None, str]]) -> None:
    """An issue takes back the image's approval, and sends an accepted job back to review.

    While the job waits for acceptance the issue is only a note: it blocks acceptance until resolved, and its holder
    either fixes the labels or returns the job on purpose. Sending it back here would lock the holder out mid-fix.
    """
    from cvat.apps.dataset_hub.acceptance_returns import record_cvat_return
    from cvat.apps.dataset_hub.frame_review import invalidate_reviews
    if not awaits_acceptance(job) and invalidate_reviews(job, {frame}, request.user.pk, reason):
        record_cvat_return(request, job, notes)
