"""Sprint planning and work-time reports for existing partner engagements."""

from datetime import date, datetime, time, timedelta
from typing import Literal, TypedDict
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import QuerySet
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from storage_api.app import app as hub_application

from cvat.apps.dataset_hub import audit
from cvat.apps.dataset_hub.partner_activity import ActivityWindow, activity_job_references, work_time_by_person, work_time_page
from cvat.apps.dataset_hub.partner_performance import image_counts, sprint_report
from cvat.apps.dataset_hub.partner_scope import partner_membership
from cvat.apps.dataset_hub.partner_views import administrator
from cvat.apps.engine.models import HubAnnotationPartner, HubDatasetEngagement, HubPartnerMember, HubPartnerSprint


SPRINT_TIMEZONE = ZoneInfo("Asia/Ho_Chi_Minh")


class SprintData(TypedDict):
    partner_id: int
    name: str
    starts_on: date
    ends_on: date
    engagement_ids: list[int]


class SprintDraft(serializers.Serializer):
    partner_id = serializers.IntegerField(min_value=1)
    name = serializers.CharField(max_length=150)
    starts_on = serializers.DateField()
    ends_on = serializers.DateField()
    engagement_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False)

    def validate(self, attrs: SprintData) -> SprintData:
        if attrs["ends_on"] < attrs["starts_on"] or attrs["ends_on"] == date.max:
            raise ValidationError({"ends_on": "Choose an end date on or after the start date, before 9999-12-31."})
        if len(set(attrs["engagement_ids"])) != len(attrs["engagement_ids"]):
            raise ValidationError({"engagement_ids": "Choose each dataset engagement only once."})
        return attrs


class SprintDetail(serializers.ModelSerializer):
    partner_name = serializers.CharField(source="partner.name")
    engagements = serializers.SerializerMethodField()
    state = serializers.SerializerMethodField()
    locked = serializers.SerializerMethodField()
    handover = serializers.SerializerMethodField()

    class Meta:
        model = HubPartnerSprint
        fields = ["id", "partner_id", "partner_name", "name", "starts_on", "ends_on", "engagements", "state",
                  "locked", "handover"]

    def get_locked(self, sprint: HubPartnerSprint) -> bool:
        """Ended with no newer sprint covering its datasets: partner accounts are read-only on them."""
        from cvat.apps.dataset_hub.sprint_lock import engagement_locked
        today = self.context["today"]
        return today > sprint.ends_on and any(engagement_locked(engagement.pk, today) for engagement in sprint.engagements.all())

    def get_handover(self, sprint: HubPartnerSprint) -> dict[str, object] | None:
        rows = list(sprint.handovers.all())
        if not rows:
            return None
        return {"jobs": sum(len(row.job_ids) for row in rows), "at": max(row.created_at for row in rows).isoformat()}

    def get_engagements(self, sprint: HubPartnerSprint) -> list[dict[str, int | str]]:
        names = self.context["names"]
        return [{"id": engagement.pk, "name": names.get(engagement.dataset_id) or
                 (engagement.summary or {}).get("dataset_name") or str(engagement.dataset_id)}
                for engagement in sprint.engagements.all()]

    def get_state(self, sprint: HubPartnerSprint) -> Literal["upcoming", "active", "ended"]:
        today = self.context["today"]
        if today < sprint.starts_on:
            return "upcoming"
        if today > sprint.ends_on:
            return "ended"
        return "active"


def sprint_scope(request: Request) -> tuple[QuerySet[HubPartnerSprint], HubPartnerMember | None]:
    rows = HubPartnerSprint.objects.select_related("partner")
    if administrator(request):
        return rows, None
    member = partner_membership(request.user.pk)
    if member is None:
        raise PermissionDenied("Sprint access is limited to administrators and members of the assigned partner.")
    return rows.filter(partner_id=member.partner_id), member


def accepted_engagement_ids(partner_id: int, identifiers: list[int]) -> list[int]:
    ids = list(HubDatasetEngagement.objects.filter(partner_id=partner_id, pk__in=identifiers)
               .values_list("pk", flat=True))
    if len(ids) != len(identifiers):
        raise ValidationError({"engagement_ids": "Choose only datasets already assigned to the selected partner."})
    return ids


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def sprints(request: Request) -> Response:
    rows, member = sprint_scope(request)
    if request.method == "POST":
        if member is not None:
            raise PermissionDenied("Only Hub administrators may create sprints.")
        draft = SprintDraft(data=request.data)
        draft.is_valid(raise_exception=True)
        values = draft.validated_data
        partner = get_object_or_404(HubAnnotationPartner, pk=values["partner_id"])
        ids = accepted_engagement_ids(partner.pk, values["engagement_ids"])
        with transaction.atomic():
            sprint = HubPartnerSprint.objects.create(partner=partner, name=values["name"],
                starts_on=values["starts_on"], ends_on=values["ends_on"])
            sprint.engagements.set(ids)
            audit.record(request, "workflow", "sprint.created", partner_id=partner.pk, target=sprint.name,
                detail={"sprint_id": sprint.pk, **sprint_fields(sprint)})
        return Response({"id": sprint.pk}, status=status.HTTP_201_CREATED)

    items = list(rows.prefetch_related("engagements", "handovers").order_by("-starts_on", "-id"))
    dataset_ids = {engagement.dataset_id for sprint in items for engagement in sprint.engagements.all()}
    names = {}
    if dataset_ids:
        with hub_application.state.storage.database.comparison_connection() as db:
            names = dict(db.execute("SELECT dataset_id, pretty_name FROM datasets WHERE dataset_id=ANY(%s)",
                                    (list(dataset_ids),)).fetchall())
    return Response(SprintDetail(items, many=True, context={
        "names": names, "today": timezone.localdate(timezone=SPRINT_TIMEZONE),
    }).data)


@api_view(["PUT"])
@permission_classes([IsAuthenticated])
def update_sprint(request: Request, sprint_id: int) -> Response:
    if not administrator(request):
        raise PermissionDenied("Only Hub administrators may edit sprints.")
    draft = SprintDraft(data=request.data)
    draft.is_valid(raise_exception=True)
    values = draft.validated_data
    with transaction.atomic():
        sprint = get_object_or_404(HubPartnerSprint.objects.select_for_update(), pk=sprint_id)
        if values["partner_id"] != sprint.partner_id:
            raise ValidationError({"partner_id": "A sprint must stay with its original partner."})
        ids = accepted_engagement_ids(sprint.partner_id, values["engagement_ids"])
        before = sprint_fields(sprint)
        sprint.name = values["name"]
        sprint.starts_on = values["starts_on"]
        sprint.ends_on = values["ends_on"]
        sprint.save(update_fields=["name", "starts_on", "ends_on"])
        sprint.engagements.set(ids)
        changed = audit.changes(before, sprint_fields(sprint))
        if changed:
            audit.record(request, "workflow", "sprint.updated", partner_id=sprint.partner_id, target=sprint.name,
                detail={"sprint_id": sprint.pk, **changed})
    return Response({"id": sprint.pk})


def sprint_fields(sprint: HubPartnerSprint) -> dict[str, object]:
    return {"name": sprint.name, "starts_on": str(sprint.starts_on), "ends_on": str(sprint.ends_on),
        "engagement_ids": sorted(sprint.engagements.values_list("id", flat=True))}


class SprintActivityQuery(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, max_value=10000)


def sprint_windows(sprint: HubPartnerSprint, member: HubPartnerMember | None) -> list[ActivityWindow]:
    """Sprint days in Vietnam time, clipped to each engagement's lifetime and the caller's visible jobs."""
    now = timezone.now()
    start = datetime.combine(sprint.starts_on, time.min, tzinfo=SPRINT_TIMEZONE)
    end = min(now, datetime.combine(sprint.ends_on + timedelta(days=1), time.min, tzinfo=SPRINT_TIMEZONE))
    windows: list[ActivityWindow] = []
    for engagement in sprint.engagements.select_related("partner").all():
        started = max(start, engagement.created_at)
        ended = min(end, engagement.closed_at or now)
        if started < ended:
            jobs = activity_job_references(engagement, member)
            if jobs:
                windows.append(ActivityWindow(engagement.dataset_id, jobs, started, ended))
    return windows


def own_actor(member: HubPartnerMember | None) -> int | None:
    """Annotators see only their own work; administrators and reviewers see their scope."""
    return member.user_id if member is not None and not member.reviewer and not member.administrator else None


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def sprint_activity(request: Request, sprint_id: int) -> Response:
    rows, member = sprint_scope(request)
    sprint = get_object_or_404(rows, pk=sprint_id)
    query = SprintActivityQuery(data=request.query_params)
    query.is_valid(raise_exception=True)
    return work_time_page(sprint_windows(sprint, member), own_actor(member), query.validated_data["page"])


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def sprint_performance(request: Request, sprint_id: int) -> Response:
    rows, member = sprint_scope(request)
    sprint = get_object_or_404(rows, pk=sprint_id)
    windows = sprint_windows(sprint, member)
    actor = own_actor(member)
    report = sprint_report(sprint.partner_id, member, image_counts(windows, actor), work_time_by_person(windows, actor))
    return Response(report.model_dump())
