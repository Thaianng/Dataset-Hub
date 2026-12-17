"""Manage reusable teams without silently changing the jobs they supervise."""

from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from cvat.apps.dataset_hub import audit
from cvat.apps.dataset_hub.partner_scope import partner_membership
from cvat.apps.dataset_hub.partner_groups import require_group_manager, require_job_manager
from cvat.apps.dataset_hub.partner_views import engagement_jobs, require_reviewer
from cvat.apps.dataset_hub.workforce_capacity import capacity_transaction, CapacityConflict
from cvat.apps.engine.models import HubPartnerGroup, HubPartnerGroupMember, HubPartnerMember, HubDatasetEngagement, Job


class GroupDraft(serializers.Serializer):
    name = serializers.CharField(max_length=150)
    reviewer_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False, max_length=100)
    annotator_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), max_length=1000)


class GroupJobs(serializers.Serializer):
    group_id = serializers.IntegerField(min_value=1)
    job_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False, max_length=1000)
    auto_assign = serializers.BooleanField(default=False)


def group_rows(partner_id: int) -> list[dict[str, object]]:
    groups = HubPartnerGroup.objects.filter(partner_id=partner_id).annotate(open_jobs=Count("job",
        filter=Q(job__hub_retired=False) & ~Q(job__stage="acceptance", job__state="completed")))
    groups = groups.prefetch_related("reviewers", Prefetch("memberships",
        queryset=HubPartnerGroupMember.objects.select_related("member")))
    return [{"id": group.pk, "name": group.name,
        "reviewer_ids": [member.user_id for member in group.reviewers.all()],
        "annotator_ids": [entry.member.user_id for entry in group.memberships.all()],
        "active_jobs": group.open_jobs} for group in groups.order_by("name")]


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def groups(request: Request) -> Response:
    actor = partner_membership(request.user.pk)
    if actor is None or not actor.reviewer:
        raise PermissionDenied("Only partner reviewers may read their groups")
    if request.method == "POST":
        if not actor.administrator:
            raise PermissionDenied("Only your partner administrator may create groups")
        body = GroupDraft(data=request.data)
        body.is_valid(raise_exception=True)
        with capacity_transaction():
            if HubPartnerGroup.objects.filter(partner_id=actor.partner_id, name=body.validated_data["name"]).exists():
                raise CapacityConflict("A group with this name already exists in your partner")
            group = HubPartnerGroup.objects.create(partner_id=actor.partner_id, name=body.validated_data["name"])
            save_roster(group, body.validated_data)
            audit.record(request, "access", "group.created", partner_id=actor.partner_id, target=group.name,
                detail={"group_id": group.pk, **roster(group)})
    return Response({"items": group_rows(actor.partner_id)})


def roster(group: HubPartnerGroup) -> dict[str, object]:
    return {"name": group.name,
        "reviewer_ids": sorted(group.reviewers.values_list("user_id", flat=True)),
        "annotator_ids": sorted(group.memberships.values_list("member__user_id", flat=True))}


def save_roster(group: HubPartnerGroup, values: dict[str, object]) -> dict[str, dict[str, object]]:
    """Apply a roster; returns `{field: {before, after}}` for the audit trail."""
    before = roster(group)
    reviewers = values["reviewer_ids"]
    annotators = values["annotator_ids"]
    if len(set(reviewers)) != len(reviewers) or len(set(annotators)) != len(annotators):
        raise ValidationError("Choose distinct reviewers and annotators")
    members = HubPartnerMember.objects.filter(partner_id=group.partner_id, user__is_active=True)
    if members.filter(user_id__in=reviewers, reviewer=True).count() != len(reviewers):
        raise ValidationError("Every reviewer must be an active reviewer in this partner")
    if members.filter(user_id__in=annotators).count() != len(annotators):
        raise ValidationError("Every annotator must be active and belong to this partner")
    if HubPartnerGroupMember.objects.filter(member__user_id__in=annotators).exclude(group=group).exists():
        raise CapacityConflict("An annotator already belongs to another group; remove their membership there first")
    removed = group.memberships.exclude(member__user_id__in=annotators).values_list("member__user_id", flat=True)
    if Job.objects.filter(hub_group=group, assignee_id__in=removed, hub_retired=False).exclude(stage="acceptance", state="completed").exists():
        raise CapacityConflict("Reassign this annotator's unfinished group jobs before removing their group membership")
    group.name = values["name"]
    if HubPartnerGroup.objects.filter(partner=group.partner, name=group.name).exclude(pk=group.pk).exists():
        raise CapacityConflict("A group with this name already exists in your partner")
    group.save(update_fields=["name"])
    group.reviewers.set(members.filter(user_id__in=reviewers))
    group.memberships.exclude(member__user_id__in=annotators).delete()
    for member in members.filter(user_id__in=annotators):
        HubPartnerGroupMember.objects.get_or_create(group=group, member=member)
    after = roster(group)
    return audit.changes(before, after)


@api_view(["PUT", "DELETE"])
@permission_classes([IsAuthenticated])
def manage_group(request: Request, group_id: int) -> Response:
    actor = partner_membership(request.user.pk)
    if actor is None or not actor.administrator:
        raise PermissionDenied("Only your partner administrator may change group membership")
    with capacity_transaction():
        group = get_object_or_404(HubPartnerGroup, pk=group_id, partner_id=actor.partner_id)
        if request.method == "DELETE":
            if Job.objects.filter(hub_group=group).exists():
                raise CapacityConflict("This group has job history and cannot be deleted")
            audit.record(request, "access", "group.deleted", partner_id=actor.partner_id, target=group.name,
                detail={"group_id": group.pk, **roster(group)})
            group.delete()
        else:
            body = GroupDraft(data=request.data)
            body.is_valid(raise_exception=True)
            changed = save_roster(group, body.validated_data)
            if changed:
                audit.record(request, "access", "group.updated", partner_id=actor.partner_id, target=group.name,
                    detail={"group_id": group.pk, **changed})
    return Response({"items": group_rows(actor.partner_id)})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def bind_jobs(request: Request, engagement_id: int) -> Response:
    body = GroupJobs(data=request.data)
    body.is_valid(raise_exception=True)
    values = body.validated_data
    with capacity_transaction():
        engagement = get_object_or_404(HubDatasetEngagement, pk=engagement_id, closed_at=None, released_version=None)
        require_reviewer(request, engagement)
        from cvat.apps.dataset_hub.sprint_lock import require_engagement_unlocked
        require_engagement_unlocked(request.user.pk, engagement)
        group = get_object_or_404(HubPartnerGroup, pk=values["group_id"], partner_id=engagement.partner_id)
        require_group_manager(group, request.user.pk)
        jobs = list(engagement_jobs(engagement).filter(pk__in=values["job_ids"]))
        if len(jobs) != len(set(values["job_ids"])):
            raise ValidationError("Every selected job must belong to this active engagement")
        members = set(group.memberships.values_list("member__user_id", flat=True))
        for job in jobs:
            require_job_manager(job, request.user.pk)
            if job.stage != "annotation":
                raise CapacityConflict(f"Job #{job.pk} is under review; return it for corrections before changing its group")
            if job.assignee_id is not None and job.assignee_id not in members:
                raise CapacityConflict(f"Annotator of job #{job.pk} is outside the selected group")
        from django.db.models import F
        Job.objects.filter(pk__in=[job.pk for job in jobs]).update(hub_group=group, hub_assignment_revision=F("hub_assignment_revision")+1)
        audit.record(request, "workflow", "group.jobs_bound", partner_id=engagement.partner_id, target=group.name,
            detail={"group_id": group.pk, "engagement_id": engagement.pk,
                "jobs": [{"job_id": job.pk, "before": job.hub_group_id} for job in jobs]})
        # Reload: the bulk update above changed the group, and an assignment saves the whole job row.
        assigned = auto_assign(request, engagement, group, list(engagement_jobs(engagement)
            .filter(pk__in=[job.pk for job in jobs], assignee=None).order_by("pk"))) if values["auto_assign"] else 0
    return Response({"ok": True, "assigned": assigned})


def auto_assign(request: Request, engagement: HubDatasetEngagement, group: HubPartnerGroup, jobs: list[Job]) -> int:
    """Hand unassigned jobs to the group's annotators, least busy first, without exceeding anyone's quota.

    Each assignment goes through the manual path, so partner membership, quota and audit rules still apply;
    an annotator who is refused is skipped and jobs nobody can take stay unassigned.
    """
    from cvat.apps.dataset_hub.partner_views import assign_job
    from cvat.apps.dataset_hub.workforce_capacity import active_annotation_jobs
    from cvat.apps.engine.models import HubEngagementQuota
    people = sorted(group.memberships.filter(member__user__is_active=True).values_list("member__user_id", flat=True))
    active = dict.fromkeys(people, 0)
    for user_id, count in engagement_jobs(engagement).filter(active_annotation_jobs(), assignee_id__in=people) \
            .order_by().values_list("assignee_id").annotate(count=Count("pk")):
        active[user_id] = count
    limits = dict(HubEngagementQuota.objects.filter(engagement=engagement, user_id__in=people)
        .values_list("user_id", "max_active_jobs"))
    assigned = 0
    for job in jobs:
        for user_id in sorted((user for user in active if active[user] < limits.get(user, engagement.max_active_jobs)),
                key=lambda user: (active[user], user)):
            try:
                assign_job(request, engagement, job, user_id)
            except (PermissionDenied, ValidationError, CapacityConflict):
                del active[user_id]
                continue
            active[user_id] += 1
            assigned += 1
            break
    return assigned
