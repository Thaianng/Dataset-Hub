"""Questions about one image, asked and answered on the annotation page instead of in a chat with screenshots.

The people labeling a job ask; Hub administrators and the acceptance pool of the dataset answer. An answer that
applies everywhere can be shared with everyone labeling the dataset: they read the text, never the image of a job
they cannot open. Questions are not issues: they leave review decisions and acceptance alone.
"""

import math
from dataclasses import dataclass
from uuid import UUID

from django.db import transaction
from django.db.models import Count, Q, QuerySet
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from storage_api.app import app as hub_application
from cvat.apps.dataset_hub.acceptance_desk import is_acceptance_member, people, pool
from cvat.apps.dataset_hub.job_frames import relative_frames
from cvat.apps.dataset_hub.partner_scope import require_partner_task
from cvat.apps.dataset_hub.partner_views import administrator
from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict
from cvat.apps.dataset_hub.workforce_review import ReviewTeam, team_for_job
from cvat.apps.engine.models import (
    HubDatasetEngagement, HubQuestion, HubQuestionMessage, HubWorkNotification, Job,
)

PAGE = 10
SHARED_LIMIT = 100


class Body(serializers.CharField):
    def __init__(self, **kwargs: object) -> None:
        super().__init__(max_length=2000, trim_whitespace=True, **kwargs)


class QuestionDraft(serializers.Serializer):
    frame = serializers.IntegerField(min_value=0)
    position = serializers.ListField(child=serializers.FloatField(), max_length=200, required=False, default=list)
    label = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    body = Body()

    def validate_position(self, value: list[float]) -> list[float]:
        if len(value) % 2 or not all(math.isfinite(number) for number in value):
            raise serializers.ValidationError("Give a point, a box [x1, y1, x2, y2], a list of points, or nothing for the whole image")
        return value


class MessageDraft(serializers.Serializer):
    body = Body()


class QuestionChange(serializers.Serializer):
    shared = serializers.BooleanField(required=False)
    answered = serializers.BooleanField(required=False)


class QuestionQuery(serializers.Serializer):
    state = serializers.ChoiceField(choices=["waiting", "answered", "shared"], default="waiting")
    dataset_id = serializers.UUIDField(required=False)
    offset = serializers.IntegerField(min_value=0, default=0)


class QuestionMessage(serializers.Serializer):
    id = serializers.IntegerField()
    author = serializers.CharField(allow_null=True)
    staff = serializers.BooleanField()
    body = serializers.CharField()
    created_at = serializers.DateTimeField()


class Question(serializers.Serializer):
    id = serializers.IntegerField()
    dataset_id = serializers.UUIDField()
    dataset_name = serializers.CharField(allow_null=True)
    task_id = serializers.IntegerField()
    job_id = serializers.IntegerField()
    frame = serializers.IntegerField()
    position = serializers.ListField(child=serializers.FloatField())
    label = serializers.CharField(allow_blank=True)
    answered = serializers.BooleanField()
    shared = serializers.BooleanField()
    messages = QuestionMessage(many=True)


class JobQuestions(serializers.Serializer):
    items = Question(many=True)
    shared = Question(many=True)
    can_answer = serializers.BooleanField()


class DatasetWaiting(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    waiting = serializers.IntegerField()


class QuestionPage(serializers.Serializer):
    items = Question(many=True)
    total = serializers.IntegerField()
    waiting = serializers.IntegerField()
    datasets = DatasetWaiting(many=True)


@dataclass(frozen=True)
class Access:
    job: Job
    team: ReviewTeam | None
    staff: bool


def job_access(request: Request, job: Job) -> Access:
    """Who may read and write the questions of a job. Without a review team only an administrator gets in."""
    require_partner_task(request.user.pk, job.segment.task_id)
    team = team_for_job(job)
    if team is None:
        if administrator(request):
            return Access(job, None, True)
        raise PermissionDenied("This job has no review team in Dataset Hub")
    user_id = request.user.pk
    staff = administrator(request) or is_acceptance_member(team.dataset_id, user_id) or (
        # Without a partner the dataset's own reviewers are the ones who know the answer.
        not team.partner and user_id in {*team.reviewers, team.manager_id})
    if not (staff or user_id in team.reviewers or user_id == job.assignee_id):
        raise PermissionDenied("This job is outside your assigned review team")
    return Access(job, team, staff)


def _dataset_names(ids: set[UUID]) -> dict[UUID, str]:
    if not ids:
        return {}
    with hub_application.state.storage.database.comparison_connection() as db:
        return {row[0]: row[1] or row[2] for row in db.execute(
            "SELECT dataset_id, pretty_name, slug FROM datasets WHERE dataset_id = ANY(%s)", (list(ids),)).fetchall()}


def _payload(questions: list[HubQuestion], *, named: bool) -> list[dict[str, object]]:
    """`named` is off for threads shared from other jobs: the answer matters there, not who had to ask."""
    names = people({message.author_id for question in questions for message in question.messages.all()
        if message.author_id is not None})
    datasets = _dataset_names({question.dataset_id for question in questions})
    return [{
        "id": question.pk, "dataset_id": str(question.dataset_id), "dataset_name": datasets.get(question.dataset_id),
        "task_id": question.job.segment.task_id, "job_id": question.job_id, "frame": question.frame,
        "position": list(question.position), "label": question.label,
        "answered": question.answered, "shared": question.shared,
        "messages": [{"id": message.pk, "staff": message.staff, "body": message.body,
            "author": names.get(message.author_id) if named or message.staff else None,
            "created_at": message.created_at.isoformat()}
            for message in sorted(question.messages.all(), key=lambda entry: entry.pk)],
    } for question in questions]


def _threads(rows: QuerySet[HubQuestion]) -> QuerySet[HubQuestion]:
    return rows.select_related("job__segment").prefetch_related("messages")


def _notify(question: HubQuestion, actor: int, recipients: set[int], kind: str, body: str) -> None:
    from cvat.apps.dataset_hub.work_notifications import notify_people
    notify_people(question.job, actor, recipients, kind, question.frame, None, body)


def _tell_staff(question: HubQuestion, team: ReviewTeam | None, actor: int, body: str) -> None:
    from cvat.apps.dataset_hub.work_notifications import hub_administrators
    recipients = hub_administrators()
    engagement = HubDatasetEngagement.objects.filter(dataset_id=question.dataset_id, closed_at=None).first()
    if engagement is not None:
        recipients |= set(pool(engagement))
    if team is not None and not team.partner:
        recipients |= set(team.reviewers)
    _notify(question, actor, recipients, HubWorkNotification.Kind.QUESTION_ASKED, body)


def _tell_askers(question: HubQuestion, actor: int, body: str) -> None:
    """Everyone from the asking side of the thread, and whoever holds the job now."""
    recipients = set(question.messages.filter(staff=False, author__isnull=False).values_list("author_id", flat=True))
    if question.job.assignee_id is not None:
        recipients.add(question.job.assignee_id)
    _notify(question, actor, recipients, HubWorkNotification.Kind.QUESTION_ANSWERED, body)


def _job_questions(access: Access, dataset_id: UUID) -> dict[str, object]:
    own = list(_threads(HubQuestion.objects.filter(job=access.job)).order_by("-id"))
    shared = list(_threads(HubQuestion.objects.filter(dataset_id=dataset_id, shared=True)
        .exclude(job=access.job)).order_by("-id")[:SHARED_LIMIT])
    return {"items": _payload(own, named=True), "shared": _payload(shared, named=access.staff), "can_answer": access.staff}


@extend_schema(methods=["GET"], operation_id="job_questions", responses=JobQuestions)
@extend_schema(methods=["POST"], operation_id="job_question_ask", request=QuestionDraft, responses=JobQuestions)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def job_questions(request: Request, job_id: int) -> Response:
    """The questions of one job and the shared answers of its dataset; POST asks a new question."""
    job = get_object_or_404(Job.objects.select_related("segment__task__data"), pk=job_id, type="annotation")
    if team_for_job(job) is None:
        if request.method == "POST":
            raise ValidationError("Configure the dataset review team before asking questions")
        return Response(None)
    access = job_access(request, job)
    dataset_id = access.team.dataset_id
    if request.method == "POST":
        body = QuestionDraft(data=request.data)
        body.is_valid(raise_exception=True)
        values = body.validated_data
        if job.hub_retired:
            raise CapacityConflict("This job was redistributed; open its replacement job")
        if values["frame"] not in relative_frames(job):
            raise ValidationError(f"Frame {values['frame']} does not belong to job #{job_id}")
        with transaction.atomic():
            question = HubQuestion.objects.create(dataset_id=dataset_id, job=job, frame=values["frame"],
                position=values["position"], label=values["label"], author_id=request.user.pk)
            HubQuestionMessage.objects.create(question=question, author_id=request.user.pk, staff=False, body=values["body"])
            _tell_staff(question, access.team, request.user.pk, values["body"])
    return Response(_job_questions(access, dataset_id))


def _question(request: Request, question_id: int) -> tuple[HubQuestion, Access]:
    """Lock the thread: two people answering at once must not undo each other's state."""
    question = get_object_or_404(HubQuestion.objects.select_for_update(), pk=question_id)
    job = Job.objects.select_related("segment__task__data").get(pk=question.job_id)
    access = job_access(request, job)
    question.job = job
    return question, access


@extend_schema(operation_id="question_reply", request=MessageDraft, responses=Question)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def question_messages(request: Request, question_id: int) -> Response:
    """Add to a thread. A reply from the answering side answers it; one from the asking side asks again."""
    body = MessageDraft(data=request.data)
    body.is_valid(raise_exception=True)
    text = body.validated_data["body"]
    with transaction.atomic():
        question, access = _question(request, question_id)
        staff = access.staff and question.author_id != request.user.pk
        HubQuestionMessage.objects.create(question=question, author_id=request.user.pk, staff=staff, body=text)
        question.answered = staff
        question.save(update_fields=["answered"])
        if staff:
            _tell_askers(question, request.user.pk, text)
        else:
            _tell_staff(question, access.team, request.user.pk, text)
    return Response(_payload(list(_threads(HubQuestion.objects.filter(pk=question.pk))), named=True)[0])


@extend_schema(operation_id="question_update", request=QuestionChange, responses=Question)
@api_view(["PUT"])
@permission_classes([IsAuthenticated])
def question(request: Request, question_id: int) -> Response:
    """Share a thread with the whole dataset, or set whether it still waits for an answer."""
    body = QuestionChange(data=request.data)
    body.is_valid(raise_exception=True)
    with transaction.atomic():
        entry, access = _question(request, question_id)
        if not access.staff:
            raise PermissionDenied("Only the people answering questions may share or close them")
        if body.validated_data.get("shared") and not entry.messages.filter(staff=True).exists():
            raise ValidationError("Answer the question before sharing it with the whole dataset")
        for field, value in body.validated_data.items():
            setattr(entry, field, value)
        entry.save(update_fields=["shared", "answered"])
    return Response(_payload(list(_threads(HubQuestion.objects.filter(pk=entry.pk))), named=True)[0])


def _answerable(request: Request) -> QuerySet[HubQuestion]:
    if administrator(request):
        return HubQuestion.objects.all()
    datasets = [entry.dataset_id for entry in HubDatasetEngagement.objects.filter(
        closed_at=None, acceptance_reviewers__user_id=request.user.pk).distinct() if request.user.pk in pool(entry)]
    if not datasets:
        raise PermissionDenied("Only Hub administrators or members of an acceptance pool may answer questions")
    return HubQuestion.objects.filter(dataset_id__in=datasets)


@extend_schema(operation_id="questions", parameters=[QuestionQuery], responses=QuestionPage)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def questions(request: Request) -> Response:
    """Every question the caller may answer, across datasets; the longest waiting comes first."""
    query = QuestionQuery(data=request.query_params)
    query.is_valid(raise_exception=True)
    values = query.validated_data
    rows = _answerable(request)
    counts = list(rows.values("dataset_id").annotate(waiting=Count("id", filter=Q(answered=False))).order_by())
    names = _dataset_names({row["dataset_id"] for row in counts})
    if "dataset_id" in values:
        rows = rows.filter(dataset_id=values["dataset_id"])
    waiting = values["state"] == "waiting"
    rows = rows.filter(shared=True) if values["state"] == "shared" else rows.filter(answered=not waiting)
    page = list(_threads(rows).order_by("id" if waiting else "-id")[values["offset"]:values["offset"] + PAGE])
    return Response({
        "items": _payload(page, named=True), "total": rows.count(), "waiting": sum(row["waiting"] for row in counts),
        "datasets": sorted(({"id": str(row["dataset_id"]), "name": names.get(row["dataset_id"], str(row["dataset_id"])),
            "waiting": row["waiting"]} for row in counts), key=lambda row: row["name"].casefold()),
    })
