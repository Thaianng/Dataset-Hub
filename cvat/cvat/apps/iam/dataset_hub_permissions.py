"""Apply current Hub membership to managed tasks, including native CVAT jobs."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db.models import QuerySet
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet
from rest_framework.exceptions import PermissionDenied
from storage_api.app import app as hub_application
from storage_api.deps import StorageContext

if TYPE_CHECKING:
    from cvat.apps.engine.models import Job


@dataclass(frozen=True)
class JobReviewAccess:
    two_level_review: bool
    can_review: bool


def task_roles(user_id: int) -> dict[int, str | None]:
    storage: StorageContext = hub_application.state.storage
    user = storage.database.resolve_cvat_user(user_id)
    if user is None:
        raise PermissionDenied("Link an active Dataset Hub account before accessing annotations")
    return {entry.task_id: entry.role for entry in storage.database.cvat_task_access(user.user_id)}


def allowed_task_scope(role: str | None, scope: str) -> bool:
    if role == "admin":
        return True
    if role is None:
        return False
    if scope in {"view", "view:annotations", "view:data", "view:metadata", "view:validation_layout"}:
        return True
    return role == "editor" and scope in {
        "update:annotations", "delete:annotations", "update:stage", "update:state",
    }


def project_roles(user_id: int) -> dict[int, str | None]:
    storage: StorageContext = hub_application.state.storage
    user = storage.database.resolve_cvat_user(user_id)
    if user is None:
        raise PermissionDenied("Link an active Dataset Hub account before accessing projects")
    return {entry.project_id: entry.role for entry in storage.database.cvat_project_access(user.user_id)}


def filter_projects(queryset: QuerySet, native_queryset: QuerySet, roles: dict[int, str | None]) -> QuerySet:
    readable = [project_id for project_id, role in roles.items() if role is not None]
    return native_queryset.exclude(pk__in=roles) | queryset.filter(pk__in=readable).distinct()


def filter_tasks(queryset: QuerySet, native_queryset: QuerySet, roles: dict[int, str | None]) -> QuerySet:
    readable = [task_id for task_id, role in roles.items() if role not in {None, "archived"}]
    return native_queryset.exclude(pk__in=roles) | queryset.filter(pk__in=readable).distinct()


def filter_jobs(queryset: QuerySet, native_queryset: QuerySet, roles: dict[int, str | None]) -> QuerySet:
    readable = [task_id for task_id, role in roles.items() if role not in {None, "archived"}]
    return native_queryset.exclude(segment__task_id__in=roles) | queryset.filter(segment__task_id__in=readable).distinct()


def labels_editable(user, job, administrator: bool) -> bool:
    """Who may change a team job's labels now: the annotator while annotating, its reviewers while annotating or
    reviewing (they fix in place), the acceptance pool member holding an open acceptance job (they fix in place too,
    as administrators do), and Hub administrators at any stage, acceptance included."""
    if administrator:
        return True
    from cvat.apps.dataset_hub.acceptance_desk import holds_open_acceptance_job
    from cvat.apps.dataset_hub.workforce_review import team_for_job
    job_team = team_for_job(job)
    reviewer = job_team is not None and user.pk in job_team.reviewers
    allowed = not job.hub_retired and ((job.stage == "annotation" and (job.assignee_id == user.pk or reviewer))
        or (job.stage == "validation" and reviewer)
        or (job.stage == "acceptance" and holds_open_acceptance_job(job, user.pk)))
    initial = job.stage == "annotation" and job.state == "new" and job.assignee_id is None and job.hub_started_at is None
    return allowed or (initial and user.is_superuser)


def guard_workspace_annotations(handler: Callable[[GenericViewSet, Request, int], Response]) -> Callable[[GenericViewSet, Request, int], Response]:
    """Reject saves from editors opened before a revert, under the native task lock."""
    from functools import wraps
    from django.utils import timezone
    from cvat.apps.dataset_hub.workforce_capacity import annotation_transaction
    from rest_framework.exceptions import APIException
    from cvat.apps.engine import models

    class WorkspaceConflict(APIException):
        status_code = 409
        default_code = "workspace_reverted"

    @wraps(handler)
    def guarded(view: GenericViewSet, request: Request, pk: int) -> Response:
        with annotation_transaction():
            resource = view.get_object()
            task_id = resource.segment.task_id if isinstance(resource, models.Job) else resource.id
            storage: StorageContext = hub_application.state.storage
            dataset_id = storage.database.cvat_task_dataset(task_id)
            if dataset_id is None:
                return handler(view, request, pk)
            models.Task.objects.select_for_update().get(pk=task_id)
            resource.refresh_from_db()
            view.check_object_permissions(request, resource)
            if isinstance(resource, models.Job) and request.method not in {"GET", "HEAD", "OPTIONS"}:
                revision = request.headers.get("X-Hub-Assignment")
                if resource.hub_assignment_revision and revision != str(resource.hub_assignment_revision):
                    raise WorkspaceConflict("Job assignment or frame membership changed. Reload the job before saving annotations")
            state = storage.database.working_state(dataset_id)
            if request.method not in {"GET", "HEAD", "OPTIONS"} and storage.database.cvat_assignment_deletion(dataset_id) is not None:
                raise WorkspaceConflict("CVAT assignment deletion is pending. Resume deletion in Dataset Hub before saving annotations.")
            if state.reverting_to is not None:
                raise WorkspaceConflict("Dataset working data is being updated; finish the pending operation and reload the job")
            generation = request.headers.get("X-Hub-Generation")
            # Native API clients can opt into optimistic concurrency; the browser always sends its loaded generation.
            if request.method not in {"GET", "HEAD", "OPTIONS"} and generation is not None and generation != str(state.generation):
                raise WorkspaceConflict("Dataset working data changed after this editor was opened. Reload the job before saving labels")
            from cvat.apps.dataset_hub.workforce_review import team_for_task
            team = team_for_task(task_id)
            administrator = request.user.is_superuser or is_hub_admin(request.user.pk)
            if team is not None and not administrator and request.user.pk not in team.annotators:
                former_jobs = models.Job.objects.filter(segment__task_id=task_id, type="annotation",
                    stage="annotation", assignee_id=request.user.pk)
                if isinstance(resource, models.Job):
                    former_jobs = former_jobs.filter(pk=resource.pk)
                if former_jobs.exists():
                    raise PermissionDenied("This annotator has been removed from the dataset team. Transfer the job before opening or saving annotations.")
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                if models.HubDatasetEngagement.objects.filter(dataset_id=dataset_id, closed_at=None, released_version__isnull=False).exists():
                    raise WorkspaceConflict("This engagement has been published. Close it and create a new engagement before editing accepted labels")
                if team is not None:
                    checked = models.Job.objects.filter(segment__task_id=task_id, type="annotation")
                    if isinstance(resource, models.Job):
                        checked = checked.filter(pk=resource.pk)
                    for job in checked:
                        if not labels_editable(request.user, job, administrator):
                            raise PermissionDenied("Labels are locked for this review stage. Return the job for corrections before editing.")
            from cvat.apps.dataset_hub.workforce_progress import initialize_progress, saved_frame_hashes, record_changes
            tracked = models.Job.objects.filter(segment__task_id=task_id, type="annotation", assignee_id__isnull=False).select_related("segment")
            if isinstance(resource, models.Job):
                tracked = tracked.filter(pk=resource.pk)
            if request.method in {"GET", "HEAD", "OPTIONS"}:
                tracked = tracked.filter(assignee_id=request.user.pk)
            tracked_jobs = list(tracked)
            for job in tracked_jobs:
                initialize_progress(job)
            before = {job.pk: saved_frame_hashes(job) for job in tracked_jobs} if request.method in {"PUT", "PATCH", "DELETE"} else {}
            response = handler(view, request, pk)
            if response.status_code < 300:
                for job in tracked_jobs:
                    if job.pk in before:
                        record_changes(job, before[job.pk], request.user.pk)
                if request.method == "POST":
                    # Background imports are not synchronous human Save operations.
                    models.HubJobProgress.objects.filter(job_id__in=[job.pk for job in tracked_jobs]).update(complete=False)
                owned = models.Job.objects.filter(segment__task_id=task_id,
                    assignee_id=request.user.pk, hub_started_at=None)
                if isinstance(resource, models.Job):
                    owned = owned.filter(pk=resource.pk)
                owned.update(hub_started_at=timezone.now())
            response["X-Hub-Generation"] = str(state.generation)
            if isinstance(resource, models.Job):
                response["X-Hub-Assignment"] = str(resource.hub_assignment_revision)
            return response
    return guarded


def account_type(user_id: int) -> str | None:
    storage: StorageContext = hub_application.state.storage
    user = storage.database.resolve_cvat_user(user_id)
    if user is None:
        return None
    if storage.database.is_annotator(user.user_id):
        return "annotator"
    return "admin_hub" if user.is_admin else "user_hub"


def is_annotator(user_id: int) -> bool:
    return account_type(user_id) == "annotator"


def is_hub_admin(user_id: int) -> bool:
    return account_type(user_id) == "admin_hub"


def annotator_scope(permission_name: str, scope: str, user_id: int, object_id: int | None) -> bool:
    """Fail closed for features outside the assigned-job workspace."""
    if permission_name == "ServerPermission":
        return scope == "view"
    if permission_name == "UserPermission":
        return scope == "list" or (object_id in {None, user_id} and scope in {"view", "update:personal_data", "update:email"})
    if permission_name in {"TaskPermission", "JobPermission", "LabelPermission"}:
        return scope == "list"
    if permission_name == "EventsPermission":
        return scope == "send:events"
    return False


def can_review_job(user_id: int, job: "Job") -> bool:
    """Use dataset ownership for managed jobs and native ownership for other jobs."""
    return job_review_access(user_id, [job])[job.pk].can_review


def job_review_access(user_id: int, jobs: list["Job"]) -> dict[int, JobReviewAccess]:
    """Read current grants once per serialization, never cache across requests."""
    from cvat.apps.dataset_hub.workforce_review import acceptance_member, teams_for_jobs, review_stage_allowed
    from django.contrib.auth import get_user_model

    if not jobs:
        return {}
    teams = teams_for_jobs(jobs)
    kind = account_type(user_id)
    native_admin = get_user_model().objects.filter(pk=user_id, is_superuser=True).exists()
    administrator = kind == "admin_hub" or native_admin
    roles = task_roles(user_id) if kind != "annotator" and any(teams.get(job.pk) is None for job in jobs) else {}
    result: dict[int, JobReviewAccess] = {}
    members: dict[object, bool] = {}
    for job in jobs:
        task = job.segment.task
        team = teams.get(job.pk)
        if team is not None:
            if job.stage == "acceptance" and team.dataset_id not in members:
                members[team.dataset_id] = acceptance_member(team, job, user_id, administrator)
            allowed = review_stage_allowed(team, job, user_id, administrator,
                job.stage == "acceptance" and members[team.dataset_id])
        elif kind == "annotator":
            allowed = False
        elif task.pk in roles:
            allowed = roles[task.pk] == "admin"
        else:
            allowed = native_admin or task.owner_id == user_id or (
                task.project_id is not None and task.project.owner_id == user_id)
        result[job.pk] = JobReviewAccess(two_level_review=team is not None, can_review=allowed)
    return result
