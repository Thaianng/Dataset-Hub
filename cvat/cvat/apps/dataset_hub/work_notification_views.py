"""Personal inbox scoped to current job access, including after reassignment or partner changes."""

from django.db.models import Max, Q, QuerySet
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from cvat.apps.dataset_hub.acceptance_desk import pool
from cvat.apps.dataset_hub.partner_scope import partner_task_ids
from cvat.apps.dataset_hub.workforce_review import review_job_ids
from cvat.apps.engine.models import HubDatasetEngagement, HubWorkNotification, Job
from cvat.apps.iam.dataset_hub_permissions import is_hub_admin
from storage_api.app import app as hub_application


class InboxQuery(serializers.Serializer):
    offset = serializers.IntegerField(min_value=0, required=False)
    unread = serializers.BooleanField(required=False)


class ReadThrough(serializers.Serializer):
    through_id = serializers.IntegerField(min_value=1)


class NotificationEntry(serializers.Serializer):
    id = serializers.IntegerField()
    kind = serializers.ChoiceField(choices=HubWorkNotification.Kind.choices)
    task_id = serializers.IntegerField()
    task_name = serializers.CharField()
    dataset_name = serializers.CharField()
    partner = serializers.BooleanField()
    job_id = serializers.IntegerField()
    frame = serializers.IntegerField(allow_null=True)
    issue_id = serializers.IntegerField(allow_null=True)
    issue_resolved = serializers.BooleanField(allow_null=True)
    stage = serializers.ChoiceField(choices=["annotation", "validation", "acceptance"])
    state = serializers.ChoiceField(choices=["new", "in progress", "completed", "rejected"])
    actor = serializers.CharField(allow_null=True)
    message = serializers.CharField(allow_blank=True)
    created_at = serializers.DateTimeField()
    read_at = serializers.DateTimeField(allow_null=True)


class InboxPage(serializers.Serializer):
    items = NotificationEntry(many=True)
    total = serializers.IntegerField()
    unread = serializers.IntegerField()
    latest_id = serializers.IntegerField(allow_null=True)


class ReadReceipt(serializers.Serializer):
    read = serializers.BooleanField()


def inbox_for(actor: int) -> QuerySet[HubWorkNotification]:
    database = hub_application.state.storage.database
    if database.resolve_cvat_user(actor) is None:
        return HubWorkNotification.objects.none()
    with database.comparison_connection() as db:
        tasks = dict(db.execute("SELECT task_id, dataset_id FROM cvat_tasks WHERE NOT archived AND ready").fetchall())
    jobs = Job.objects.filter(segment__task_id__in=tasks, hub_retired=False)
    partner_tasks = partner_task_ids(actor)
    if partner_tasks is not None:
        jobs = jobs.filter(segment__task_id__in=partner_tasks)
    if not (is_hub_admin(actor) or get_user_model().objects.filter(pk=actor, is_superuser=True).exists()):
        # Members of an acceptance pool answer questions on jobs of any stage.
        engagements = HubDatasetEngagement.objects.filter(closed_at=None, acceptance_reviewers__user_id=actor)
        desks = {entry.dataset_id for entry in engagements if actor in pool(entry)}
        answered = [task for task, dataset_id in tasks.items() if dataset_id in desks]
        jobs = jobs.filter(Q(assignee_id=actor) | Q(pk__in=review_job_ids(actor)) | Q(segment__task_id__in=answered))
    return HubWorkNotification.objects.filter(recipient_id=actor, job_id__in=jobs.values("pk"))


@extend_schema(operation_id="work_notifications_list", parameters=[InboxQuery], responses=InboxPage)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def inbox(request: Request) -> Response:
    query = InboxQuery(data=request.query_params)
    query.is_valid(raise_exception=True)
    entries = inbox_for(request.user.pk)
    unread = entries.filter(read_at=None).count()
    latest = entries.aggregate(value=Max("id"))["value"]
    if query.validated_data.get("unread", False):
        entries = entries.filter(read_at=None)
    total = entries.count()
    offset = query.validated_data.get("offset", 0)
    page = list(entries.select_related("job__segment__task", "issue", "actor").order_by("-id")[offset:offset + 20])
    with hub_application.state.storage.database.comparison_connection() as db:
        datasets = {task_id: (name or slug, dataset_id) for task_id, name, slug, dataset_id in db.execute(
            """SELECT t.task_id,d.pretty_name,d.slug,d.dataset_id FROM cvat_tasks t JOIN datasets d USING(dataset_id)
               WHERE t.task_id=ANY(%s)""", ([entry.job.segment.task_id for entry in page],)).fetchall()}
    partners = set(HubDatasetEngagement.objects.filter(
        dataset_id__in={dataset_id for _, dataset_id in datasets.values()}, closed_at=None).values_list("dataset_id", flat=True))
    return Response({"total": total, "unread": unread, "latest_id": latest, "items": [{
        "id": entry.pk, "kind": entry.kind, "job_id": entry.job_id,
        "task_id": entry.job.segment.task_id, "task_name": entry.job.segment.task.name,
        "dataset_name": datasets[entry.job.segment.task_id][0],
        "partner": datasets[entry.job.segment.task_id][1] in partners,
        "frame": entry.frame, "issue_id": entry.issue_id,
        "issue_resolved": entry.issue.resolved if entry.issue is not None else None,
        "stage": entry.job.stage, "state": entry.job.state, "message": entry.message,
        "actor": entry.actor.username if entry.actor is not None else None,
        "created_at": entry.created_at.isoformat(), "read_at": entry.read_at.isoformat() if entry.read_at else None,
    } for entry in page]})


@extend_schema(operation_id="work_notification_read", request=None, responses=ReadReceipt)
@api_view(["PUT"])
@permission_classes([IsAuthenticated])
def read_notification(request: Request, notification_id: int) -> Response:
    entry = get_object_or_404(inbox_for(request.user.pk), pk=notification_id)
    HubWorkNotification.objects.filter(pk=entry.pk, read_at=None).update(read_at=timezone.now())
    return Response({"read": True})


@extend_schema(operation_id="work_notifications_read_through", request=ReadThrough, responses=ReadReceipt)
@api_view(["PUT"])
@permission_classes([IsAuthenticated])
def read_inbox(request: Request) -> Response:
    body = ReadThrough(data=request.data)
    body.is_valid(raise_exception=True)
    inbox_for(request.user.pk).filter(id__lte=body.validated_data["through_id"],
        read_at=None).update(read_at=timezone.now())
    return Response({"read": True})
