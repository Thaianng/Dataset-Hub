"""Partner engagements expose only assigned work to external reviewers."""

from uuid import UUID
from pydantic import JsonValue
from django.contrib.auth import get_user_model
from django.db.models import QuerySet, Q, Sum, Count, Exists, OuterRef
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from storage_api.app import app as hub_application
from cvat.apps.dataset_hub import audit
from cvat.apps.dataset_hub.dataset_jobs import dataset_annotation_jobs
from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict, capacity_transaction, active_annotation_jobs
from cvat.apps.engine.models import HubAcceptanceAssignment, HubAnnotationPartner, HubPartnerMember, HubDatasetEngagement, HubFrameReview, HubEngagementQuota, HubAllocation, HubFrameProgress, HubRejectionCount, HubPartnerGroup, Job
from cvat.apps.engine.serializers import JobWriteSerializer
from cvat.apps.iam.dataset_hub_permissions import is_hub_admin
from cvat.apps.dataset_hub.partner_statistics import (
    empty_annotator_statistics, engagement_image_statistics, saved_annotator_statistics,
)


class Member(serializers.Serializer):
    user_id = serializers.IntegerField(min_value=1)
    reviewer = serializers.BooleanField()
    administrator = serializers.BooleanField(required=False, default=False)


class PartnerDraft(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    members = Member(many=True, allow_empty=False)


class EngagementDraft(serializers.Serializer):
    dataset_id = serializers.UUIDField()
    partner_id = serializers.IntegerField(min_value=1)
    max_active_jobs = serializers.IntegerField(min_value=1, max_value=1000)
    max_rejections = serializers.IntegerField(min_value=1, max_value=100)


class Quota(serializers.Serializer):
    max_active_jobs = serializers.IntegerField(min_value=1, max_value=1000)
    max_rejections = serializers.IntegerField(min_value=1, max_value=100)


class PersonQuota(Quota):
    user_id = serializers.IntegerField(min_value=1)


class Assignment(serializers.Serializer):
    job_id = serializers.IntegerField(min_value=1)
    user_id = serializers.IntegerField(min_value=1)


def administrator(request: Request) -> bool:
    return request.user.is_superuser or is_hub_admin(request.user.pk)


def engagement_jobs(engagement: HubDatasetEngagement) -> QuerySet[Job]:
    return dataset_annotation_jobs(hub_application.state.storage.database, engagement.dataset_id).select_related(
        "segment__task__data", "assignee")


def enforce_partner_capacity(dataset_id: UUID, job: Job, user_id: int) -> None:
    engagement = HubDatasetEngagement.objects.filter(dataset_id=dataset_id, closed_at=None).first()
    if engagement is None:
        return
    if not HubPartnerMember.objects.filter(partner=engagement.partner, user_id=user_id, user__is_active=True).exists():
        raise PermissionDenied("The selected annotator does not belong to this partner")
    quota = HubEngagementQuota.objects.filter(engagement=engagement, user_id=user_id).first()
    maximum = quota.max_active_jobs if quota else engagement.max_active_jobs
    if engagement_jobs(engagement).filter(active_annotation_jobs(), assignee_id=user_id).exclude(pk=job.pk).count() >= maximum:
        raise CapacityConflict("Selected annotator has reached the active job quota for this engagement")


def require_reviewer(request: Request, engagement: HubDatasetEngagement) -> None:
    if not administrator(request) and hub_application.state.storage.database.resolve_cvat_user(request.user.pk) is None:
        raise PermissionDenied("An active linked Hub account is required")
    if not administrator(request) and not HubPartnerMember.objects.filter(partner=engagement.partner,
            user_id=request.user.pk, reviewer=True, user__is_active=True).exists():
        raise PermissionDenied("Only reviewers of this partner may manage its assignments")


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def partners(request: Request) -> Response:
    if not administrator(request):
        raise PermissionDenied("Only Hub administrators may manage partners and grant reviewer roles")
    if request.method == "POST":
        draft = PartnerDraft(data=request.data)
        draft.is_valid(raise_exception=True)
        values = draft.validated_data
        ids = [member["user_id"] for member in values["members"]]
        if len(set(ids)) != len(ids) or not any(member["reviewer"] for member in values["members"]):
            raise ValidationError("Choose distinct members and at least one reviewer")
        if get_user_model().objects.filter(pk__in=ids, is_active=True).count() != len(ids):
            raise ValidationError("Every member must be an active CVAT account")
        if any(hub_application.state.storage.database.resolve_cvat_user(user_id) is None for user_id in ids):
            raise ValidationError("Every member must have an active linked Hub account")
        from cvat.apps.iam.dataset_hub_permissions import is_annotator
        for member in values["members"]:
            if member["administrator"] and (not member["reviewer"] or not is_annotator(member["user_id"])):
                raise ValidationError("Partner administrators must be restricted annotator accounts with reviewer access")
            if is_annotator(member["user_id"]) and HubPartnerMember.objects.filter(user_id=member["user_id"]).exists():
                raise ValidationError("An external account can belong to only one partner")
        with capacity_transaction():
            if HubAnnotationPartner.objects.filter(name=values["name"]).exists():
                raise CapacityConflict("Partner name already exists")
            partner = HubAnnotationPartner.objects.create(name=values["name"])
            HubPartnerMember.objects.bulk_create([HubPartnerMember(partner=partner, **member) for member in values["members"]])
            audit.record(request, "access", "partner.created", partner_id=partner.pk, target=partner.name,
                detail={"members": [dict(member) for member in values["members"]]})
    from cvat.apps.dataset_hub.partner_group_views import group_rows  # partner_group_views imports this module
    return Response([{ "id": partner.pk, "name": partner.name, "groups": group_rows(partner.pk),
        "members": [{"id": member.user_id, "name": member.user.username, "reviewer": member.reviewer, "administrator": member.administrator}
            for member in partner.hubpartnermember_set.select_related("user").all()]}
        for partner in HubAnnotationPartner.objects.order_by("name")])


def engagement_summary(engagement: HubDatasetEngagement) -> dict[str, JsonValue]:
    """Freeze completed engagement metrics before another partner can take ownership."""
    database = hub_application.state.storage.database
    if engagement.closed_at is not None:
        if engagement.summary is None:
            raise ValidationError("Closed engagement is missing its saved summary")
        return {**engagement.summary, "partner_id": engagement.partner_id,
            "image_stats": engagement.summary.get("image_stats"),
            "members": [{**member, "image_stats": saved_annotator_statistics(member.get("image_stats"))}
                for member in engagement.summary["members"]],
            "groups": engagement.summary.get("groups", []),
            "jobs": [{**job, "group_id": job.get("group_id"), "unlabeled": job.get("unlabeled"),
                "accepting": job.get("accepting", False)} for job in engagement.summary["jobs"]],
            "released_version": engagement.released_version, "release_error": engagement.release_error}
    from cvat.apps.dataset_hub.partner_group_views import group_rows
    jobs = list(engagement_jobs(engagement))
    generation = database.working_state(engagement.dataset_id).generation
    job_ids = [job.pk for job in jobs]
    reviews = {row["job_id"]: row for row in HubFrameReview.objects.filter(job_id__in=job_ids,
        workspace_generation=generation, reviewed_at__gte=engagement.created_at).values("job_id").annotate(
            accepted=Count("id", filter=Q(decision="accepted")), rejected=Count("id", filter=Q(decision="rejected")))}
    progress = {row["job_id"]: row["count"] for row in HubFrameProgress.objects.filter(job_id__in=job_ids).filter(
        Q(edited_at__isnull=False) | Q(confirmed_at__isnull=False)).values("job_id").annotate(count=Count("id"))}
    accepted_frame = HubFrameReview.objects.filter(job_id=OuterRef("job_id"), frame=OuterRef("frame"),
        decision="accepted", workspace_generation=generation)
    contributions = {row["contributor"]: row for row in HubFrameProgress.objects.filter(job_id__in=job_ids)
        .annotate(contributor=Coalesce("edited_by", "confirmed_by"), accepted_frame=Exists(accepted_frame))
        .exclude(contributor=None).values("contributor").annotate(worked=Count("id"),
            accepted=Count("id", filter=Q(accepted_frame=True)))}
    accepting = set(HubAcceptanceAssignment.objects.filter(engagement=engagement, job__stage="acceptance")
        .values_list("job_id", flat=True))
    returns = {row["annotator_id"]: row["count"] for row in HubRejectionCount.objects.filter(
        dataset_id=engagement.dataset_id).values("annotator_id").annotate(count=Sum("count"))}
    with database.comparison_connection() as db:
        provision = db.execute("SELECT state,error,configuration FROM cvat_provision_runs WHERE dataset_id=%s", (engagement.dataset_id,)).fetchone()
        name = db.execute("""SELECT d.pretty_name,r.n_assets FROM datasets d
            JOIN dataset_readiness r USING(dataset_id) WHERE d.dataset_id=%s""", (engagement.dataset_id,)).fetchone()
    if name is None:
        raise ValidationError(f"Dataset {engagement.dataset_id} is unavailable; cannot count delivered images")
    image_stats, member_stats, job_empty = engagement_image_statistics(engagement, jobs, generation, name[1])
    return {"id": engagement.pk, "dataset_id": str(engagement.dataset_id),
        "dataset_name": name[0], "partner_id": engagement.partner_id, "partner_name": engagement.partner.name,
        "image_stats": image_stats.model_dump(),
        "provision": {"state": provision[0], "error": provision[1], "configuration": provision[2]} if provision else None,
        "closed": engagement.closed_at is not None, "released_version": engagement.released_version,
        "release_error": engagement.release_error, "groups": group_rows(engagement.partner_id), "max_active_jobs": engagement.max_active_jobs,
        "max_rejections": engagement.max_rejections,
        "members": [{"id": member.user_id, "name": member.user.username, "reviewer": member.reviewer, "administrator": member.administrator,
            "returned": returns.get(member.user_id, 0),
            "image_stats": member_stats.get(member.user_id, empty_annotator_statistics()).model_dump(),
            "worked": contributions.get(member.user_id, {}).get("worked", 0),
            "accepted": contributions.get(member.user_id, {}).get("accepted", 0)}
            for member in engagement.partner.hubpartnermember_set.select_related("user").filter(user__is_active=True)],
        "history_jobs": [{"id": row[0], "task_id": row[1]} for row in Job.objects.filter(type="annotation",
            segment__task_id__in={job.segment.task_id for job in jobs}).values_list("pk", "segment__task_id")],
        "quotas": [{"user_id": quota.user_id, "max_active_jobs": quota.max_active_jobs, "max_rejections": quota.max_rejections}
            for quota in HubEngagementQuota.objects.filter(engagement=engagement)],
        "jobs": [{"id": job.pk, "task_id": job.segment.task_id, "stage": job.stage, "state": job.state,
            "group_id": job.hub_group_id, "assignee_id": job.assignee_id, "images": job.segment.frame_count,
            "accepting": job.pk in accepting,
            "worked": progress.get(job.pk, 0),
            "unlabeled": job_empty.get(job.pk, 0),
            "accepted": reviews[job.pk]["accepted"] if job.pk in reviews else 0,
            "rejected": reviews[job.pk]["rejected"] if job.pk in reviews else 0} for job in jobs]}


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def engagements(request: Request) -> Response:
    admin = administrator(request)
    database = hub_application.state.storage.database
    if not admin and database.resolve_cvat_user(request.user.pk) is None:
        raise PermissionDenied("An active linked Hub account is required")
    if request.method == "POST":
        if not admin:
            raise PermissionDenied("Only Hub administrators may assign datasets to a partner")
        draft = EngagementDraft(data=request.data)
        draft.is_valid(raise_exception=True)
        values = draft.validated_data
        get_object_or_404(HubAnnotationPartner, pk=values["partner_id"])
        with capacity_transaction(), database.comparison_connection() as db:
            if not db.execute("SELECT 1 FROM datasets WHERE dataset_id=%s", (values["dataset_id"],)).fetchone():
                raise ValidationError("Dataset does not exist")
            if HubDatasetEngagement.objects.filter(dataset_id=values["dataset_id"], closed_at=None).exists():
                raise CapacityConflict("Close the current engagement before assigning another partner")
            task_ids = [task.task_id for task in database.cvat_tasks(values["dataset_id"])]
            members = HubPartnerMember.objects.filter(partner_id=values["partner_id"]).values_list("user_id", flat=True)
            if Job.objects.filter(segment__task_id__in=task_ids, assignee_id__isnull=False, hub_retired=False).exclude(
                    stage="acceptance", state="completed").exclude(assignee_id__in=members).exists():
                raise CapacityConflict("Transfer or unassign existing jobs outside the selected partner before creating this engagement")
            from django.db.models import F
            Job.objects.filter(segment__task_id__in=task_ids).exclude(hub_group=None).exclude(
                hub_group__partner_id=values["partner_id"]).update(hub_group=None, hub_assignment_revision=F("hub_assignment_revision")+1)
            created = HubDatasetEngagement.objects.create(**values, created_by=request.user.pk, closed_at=None)
            HubAllocation.objects.filter(dataset_id=values["dataset_id"]).delete()
            audit.record(request, "workflow", "engagement.created", partner_id=created.partner_id,
                target=f"engagement #{created.pk}", detail={"engagement_id": created.pk, "dataset_id": str(created.dataset_id),
                    "max_active_jobs": created.max_active_jobs, "max_rejections": created.max_rejections})
    rows = HubDatasetEngagement.objects.select_related("partner").order_by("-created_at")
    from cvat.apps.dataset_hub.partner_scope import partner_membership
    member = partner_membership(request.user.pk)
    if not admin:
        rows = rows.filter(partner__hubpartnermember__user_id=request.user.pk)
        if member is None or not member.reviewer:
            rows = rows.filter(closed_at=None)
    result = [engagement_summary(engagement) for engagement in rows]
    if member is not None and member.reviewer and not member.administrator and \
            HubPartnerGroup.objects.filter(partner_id=member.partner_id).exists():
        from cvat.apps.dataset_hub.partner_groups import scoped_review_jobs
        visible = set(scoped_review_jobs(Job.objects.filter(hub_retired=False, pk__in={job["id"] for item in result for job in item["jobs"]}), request.user.pk).values_list("pk", flat=True))
        from cvat.apps.engine.models import HubPartnerGroupMember
        managed = set(HubPartnerGroupMember.objects.filter(group__reviewers=member).values_list("member__user_id", flat=True))
        ungrouped = HubPartnerMember.objects.filter(partner_id=member.partner_id, annotation_group__isnull=True).values_list("user_id", flat=True)
        people_ids = managed | set(ungrouped) | {request.user.pk}
        result = [{**item, "jobs": [job for job in item["jobs"] if job["id"] in visible or job["assignee_id"] == request.user.pk],
            "members": [person for person in item["members"] if person["id"] in people_ids],
            "quotas": [quota for quota in item["quotas"] if quota["user_id"] in people_ids], "image_stats": None} for item in result]
    if member is not None and not member.reviewer:
        result = [{**item, "jobs": [job for job in item["jobs"] if job["assignee_id"] == request.user.pk],
            "members": [person for person in item["members"] if person["id"] == request.user.pk],
            "image_stats": None, "quotas": []} for item in result]
    people = []
    datasets = []
    if admin:
        with database.comparison_connection() as db:
            people = [{"id": row[0], "name": row[1]} for row in db.execute(
                "SELECT cvat_user_id,display_name FROM users WHERE disabled_at IS NULL AND cvat_user_id IS NOT NULL ORDER BY display_name").fetchall()]
            datasets = [{"id": str(row[0]), "name": row[1]} for row in db.execute(
                "SELECT dataset_id,pretty_name FROM datasets ORDER BY pretty_name").fetchall()]
    result = [{key: value for key, value in item.items() if key != "history_jobs"} for item in result]
    result = [{**item, "can_manage_quota": admin or (member is not None and member.administrator) or not item.get("groups")} for item in result]
    return Response({"admin": admin, "items": result, "people": people, "datasets": datasets})


@api_view(["PUT", "POST", "DELETE"])
@permission_classes([IsAuthenticated])
def manage_engagement(request: Request, engagement_id: int) -> Response:
    with capacity_transaction():
        engagement = get_object_or_404(HubDatasetEngagement, pk=engagement_id, closed_at=None)
        require_reviewer(request, engagement)
        from cvat.apps.dataset_hub.sprint_lock import require_engagement_unlocked, require_job_unlocked
        if request.method == "PUT":
            require_engagement_unlocked(request.user.pk, engagement)
            from cvat.apps.dataset_hub.partner_scope import partner_membership
            member = partner_membership(request.user.pk)
            if member is not None and not member.administrator and HubPartnerGroup.objects.filter(partner_id=member.partner_id).exists():
                raise PermissionDenied("Only the partner administrator may change engagement-wide quotas; use individual quotas for your groups")
            draft = Quota(data=request.data)
            draft.is_valid(raise_exception=True)
            before = {key: getattr(engagement, key) for key in draft.validated_data}
            for key, value in draft.validated_data.items():
                setattr(engagement, key, value)
            engagement.save(update_fields=["max_active_jobs", "max_rejections"])
            audit.record(request, "workflow", "engagement.quota_changed", partner_id=engagement.partner_id,
                target=f"engagement #{engagement.pk}", detail=audit.changes(before, dict(draft.validated_data)))
        elif request.method == "DELETE":
            if not administrator(request):
                raise PermissionDenied("Only Hub administrators may close an engagement")
            if engagement_jobs(engagement).exclude(stage="acceptance", state="completed").exists():
                raise CapacityConflict("Complete or resolve active jobs before closing this engagement")
            if engagement.released_version is None:
                raise CapacityConflict("Wait for the accepted dataset version to be published before closing this engagement")
            engagement.summary = {**engagement_summary(engagement), "closed": True}
            engagement.closed_at = timezone.now()
            engagement.save(update_fields=["closed_at", "summary"])
            audit.record(request, "workflow", "engagement.closed", partner_id=engagement.partner_id,
                target=f"engagement #{engagement.pk}", detail={"dataset_id": str(engagement.dataset_id),
                    "released_version": str(engagement.released_version)})
        else:
            draft = Assignment(data=request.data)
            draft.is_valid(raise_exception=True)
            values = draft.validated_data
            job = get_object_or_404(engagement_jobs(engagement), pk=values["job_id"])
            from cvat.apps.dataset_hub.partner_groups import require_job_manager
            require_job_unlocked(request.user.pk, job)
            require_job_manager(job, request.user.pk)
            assign_job(request, engagement, job, values["user_id"])
        return Response({"ok": True})


def assign_job(request: Request, engagement: HubDatasetEngagement, job: Job, user_id: int) -> None:
    """Give one job to an annotator with every partner, quota and audit rule of a manual assignment."""
    from cvat.apps.dataset_hub.partner_groups import require_target_manager
    require_target_manager(engagement.partner_id, user_id, request.user.pk)
    enforce_partner_capacity(engagement.dataset_id, job, user_id)
    previous = job.assignee_id
    serializer = JobWriteSerializer(job, data={"assignee": user_id}, partial=True,
        context={"hub_actor_id": request.user.pk})
    serializer.is_valid(raise_exception=True)
    serializer.save()
    audit.record(request, "workflow", "job.assigned", partner_id=engagement.partner_id, job_id=job.pk,
        subject_id=user_id, target=f"job #{job.pk}",
        detail={"assignee": {"before": previous, "after": user_id}})


@api_view(["PUT"])
@permission_classes([IsAuthenticated])
def person_quota(request: Request, engagement_id: int) -> Response:
    with capacity_transaction():
        engagement = get_object_or_404(HubDatasetEngagement, pk=engagement_id, closed_at=None)
        require_reviewer(request, engagement)
        body = PersonQuota(data=request.data)
        body.is_valid(raise_exception=True)
        values = body.validated_data
        if not HubPartnerMember.objects.filter(partner=engagement.partner, user_id=values["user_id"]).exists():
            raise ValidationError("Selected annotator is outside this partner")
        from cvat.apps.dataset_hub.partner_groups import require_target_manager
        require_target_manager(engagement.partner_id, values["user_id"], request.user.pk)
        current = HubEngagementQuota.objects.filter(engagement=engagement, user_id=values["user_id"]).values(
            "max_active_jobs", "max_rejections").first() or {}
        after = {"max_active_jobs": values["max_active_jobs"], "max_rejections": values["max_rejections"]}
        HubEngagementQuota.objects.update_or_create(engagement=engagement, user_id=values["user_id"], defaults=after)
        audit.record(request, "workflow", "quota.person_changed", partner_id=engagement.partner_id,
            subject_id=values["user_id"], target=f"engagement #{engagement.pk}", detail=audit.changes(current, after))
        return Response({"ok": True})
