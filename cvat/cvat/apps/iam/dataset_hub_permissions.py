"""Apply current Hub membership to managed tasks, including native CVAT jobs."""

from collections.abc import Callable

from django.db.models import QuerySet
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet
from rest_framework.exceptions import PermissionDenied
from storage_api.app import app as hub_application
from storage_api.deps import StorageContext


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


def guard_workspace_annotations(handler: Callable[[GenericViewSet, Request, int], Response]) -> Callable[[GenericViewSet, Request, int], Response]:
    """Reject saves from editors opened before a revert, under the native task lock."""
    from functools import wraps
    from django.db import transaction
    from rest_framework.exceptions import APIException
    from cvat.apps.engine import models

    class WorkspaceConflict(APIException):
        status_code = 409
        default_code = "workspace_reverted"

    @wraps(handler)
    def guarded(view: GenericViewSet, request: Request, pk: int) -> Response:
        with transaction.atomic():
            resource = view.get_object()
            task_id = resource.segment.task_id if isinstance(resource, models.Job) else resource.id
            storage: StorageContext = hub_application.state.storage
            dataset_id = storage.database.cvat_task_dataset(task_id)
            if dataset_id is None:
                return handler(view, request, pk)
            models.Task.objects.select_for_update().get(pk=task_id)
            state = storage.database.working_state(dataset_id)
            if state.reverting_to is not None:
                raise WorkspaceConflict("Dataset working data is being updated; finish the pending operation and reload the job")
            generation = request.headers.get("X-Hub-Generation")
            # Native API clients can opt into optimistic concurrency; the browser always sends its loaded generation.
            if request.method not in {"GET", "HEAD", "OPTIONS"} and generation is not None and generation != str(state.generation):
                raise WorkspaceConflict("Dataset working data changed after this editor was opened. Reload the job before saving labels")
            response = handler(view, request, pk)
            response["X-Hub-Generation"] = str(state.generation)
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


def can_review_job(user_id: int, job) -> bool:
    """Use dataset ownership for managed jobs and native ownership for other jobs."""
    if is_annotator(user_id):
        return False
    roles = task_roles(user_id)
    task = job.segment.task
    if task.id in roles:
        return roles[task.id] == "admin"
    from django.contrib.auth import get_user_model
    user = get_user_model().objects.get(pk=user_id)
    return user.is_superuser or task.owner_id == user_id or (
        task.project_id is not None and task.project.owner_id == user_id
    )
