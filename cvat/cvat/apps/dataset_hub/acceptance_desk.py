"""Acceptance desk: split an engagement's acceptance jobs among administrators and accept them on a passed sample.

The job's assignee stays its annotator; the administrator who accepts a job is recorded separately in
HubAcceptanceAssignment. Every stage change still goes through JobWriteSerializer, so the capacity lock,
the review gates of workforce_review.transition, notifications and the release worker behave exactly as
for a job accepted from CVAT.
"""

import hashlib
import json
import math
import random
import smtplib
from collections import Counter

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from storage_api.app import app as hub_application
from storage_api.mcp_audit import accepted_views
from cvat.apps.dataset_hub import audit
from cvat.apps.dataset_hub.acceptance_returns import returned_jobs
from cvat.apps.dataset_hub.job_frames import image_count, image_count_fields, relative_frames
from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict, capacity_transaction
from cvat.apps.engine.models import (
    HubAcceptanceAssignment, HubAcceptanceReviewer, HubAcceptanceSample, HubAuditEvent, HubDatasetEngagement,
    HubJobReview, HubWorkNotification, Image, Job,
)

OPEN_STATES = ("new", "in progress")
MAX_SAMPLE_IMAGES = 2000
MAX_JOBS_PER_CALL = 50
RETURN_PREFIX = "Nghiệm thu: "


class Pool(serializers.Serializer):
    reviewers = serializers.ListField(child=serializers.IntegerField(min_value=1), max_length=100)
    auto_assign = serializers.BooleanField()
    # Members who take jobs only by transfer; omitted keeps each member's current setting.
    manual_only = serializers.ListField(child=serializers.IntegerField(min_value=1), max_length=100, required=False)


class Share(serializers.Serializer):
    user_id = serializers.IntegerField(min_value=1)
    jobs = serializers.IntegerField(min_value=0, max_value=100000)


class Distribution(serializers.Serializer):
    mode = serializers.ChoiceField(choices=["equal", "counts"])
    counts = Share(many=True, required=False, default=list)


class Transfer(serializers.Serializer):
    job_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=5000)
    user_id = serializers.IntegerField(min_value=1)


class SampleDraft(serializers.Serializer):
    job_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=5000,
        required=False, allow_null=True, default=None)
    percent = serializers.FloatField(min_value=0.1, max_value=100)
    minimum = serializers.IntegerField(min_value=1, max_value=MAX_SAMPLE_IMAGES, required=False, default=1)


class Verdict(serializers.Serializer):
    item = serializers.IntegerField(min_value=0)
    verdict = serializers.ChoiceField(choices=["passed", "failed"], allow_null=True)
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


class JobBatch(serializers.Serializer):
    job_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=MAX_JOBS_PER_CALL)


class ReturnedJob(serializers.Serializer):
    job_id = serializers.IntegerField(min_value=1)


class GuideMail(serializers.Serializer):
    recipient_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=100)
    preview = serializers.BooleanField(required=False, default=False)


def is_superuser(user_id: int) -> bool:
    return get_user_model().objects.filter(pk=user_id, is_superuser=True).exists()


def require_administrator(request: Request) -> None:
    from cvat.apps.dataset_hub.partner_views import administrator
    if not administrator(request):
        raise PermissionDenied("Only Hub administrators may use the acceptance desk")


def active_engagement(engagement_id: int) -> HubDatasetEngagement:
    return get_object_or_404(HubDatasetEngagement, pk=engagement_id, closed_at=None)


def acceptance_jobs(engagement: HubDatasetEngagement):
    from cvat.apps.dataset_hub.partner_views import engagement_jobs
    return engagement_jobs(engagement).filter(stage="acceptance")


def stored_pool(engagement: HubDatasetEngagement) -> list[int]:
    return list(HubAcceptanceReviewer.objects.filter(engagement=engagement).order_by("added_at", "pk")
        .values_list("user_id", flat=True))


def pool(engagement: HubDatasetEngagement) -> list[int]:
    """Pool members who may still accept: an editor whose dataset grant was withdrawn drops out on the spot."""
    eligible = {row["id"] for row in candidates(engagement)}
    return [user for user in stored_pool(engagement) if user in eligible]


def auto_pool(engagement: HubDatasetEngagement) -> list[int]:
    """Pool members who receive jobs from automatic routing and equal distribution."""
    manual = set(HubAcceptanceReviewer.objects.filter(engagement=engagement, auto_assign=False).values_list("user_id", flat=True))
    return [user for user in pool(engagement) if user not in manual]


def require_desk_access(request: Request, engagement: HubDatasetEngagement) -> None:
    """Administrators run every desk; an eligible pool member works the desk of their engagement only."""
    from cvat.apps.dataset_hub.partner_views import administrator
    if administrator(request) or request.user.pk in pool(engagement):
        return
    raise PermissionDenied("Only Hub administrators or members of this acceptance pool may use this acceptance desk")


def is_acceptance_member(dataset_id, user_id: int) -> bool:
    engagement = HubDatasetEngagement.objects.filter(dataset_id=dataset_id, closed_at=None).first()
    return engagement is not None and user_id in pool(engagement)


def held_by(engagement: HubDatasetEngagement, reviewers: list[int]) -> Q:
    return Q(hub_acceptance__engagement=engagement, hub_acceptance__reviewer_id__in=reviewers)


def unassigned_jobs(engagement: HubDatasetEngagement, reviewers: list[int]):
    """Open acceptance jobs nobody in the current pool holds."""
    return acceptance_jobs(engagement).filter(state__in=OPEN_STATES).exclude(held_by(engagement, reviewers))


def open_loads(engagement: HubDatasetEngagement, reviewers: list[int]) -> Counter:
    """Open images each reviewer holds; acceptance work is balanced by images, not by jobs."""
    loads = Counter({reviewer: 0 for reviewer in reviewers})
    for reviewer, *segment in HubAcceptanceAssignment.objects.filter(engagement=engagement, reviewer_id__in=reviewers,
            job__stage="acceptance", job__state__in=OPEN_STATES, job__hub_retired=False).values_list(
            "reviewer_id", *image_count_fields("job__")):
        loads[reviewer] += image_count(*segment)
    return loads


def least_loaded(loads: Counter, reviewers: list[int]) -> int:
    lowest = min(loads[reviewer] for reviewer in reviewers)
    return random.choice([reviewer for reviewer in reviewers if loads[reviewer] == lowest])


def route_to_reviewer(job: Job, dataset_id, actor: int) -> None:
    """Give a job entering acceptance to the pool member with the fewest open images.

    Called by workforce_review.transition under the capacity lock. A job returning to acceptance goes back
    to the administrator who held it, if they are still in the pool.
    """
    engagement = HubDatasetEngagement.objects.filter(dataset_id=dataset_id, closed_at=None).first()
    if engagement is None or not engagement.acceptance_auto_assign:
        return
    current = HubAcceptanceAssignment.objects.filter(job=job).first()
    if current is not None and current.engagement_id == engagement.pk and current.reviewer_id in pool(engagement):
        return
    reviewers = auto_pool(engagement)
    if not reviewers:
        return
    reviewer = least_loaded(open_loads(engagement, reviewers), reviewers)
    HubAcceptanceAssignment.objects.update_or_create(job=job, defaults={"engagement": engagement,
        "reviewer_id": reviewer, "assigned_by": None, "assigned_at": timezone.now()})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def my_desks(request: Request) -> Response:
    """Open engagements whose acceptance desk the caller may work: all for administrators, else their pools."""
    from cvat.apps.dataset_hub.partner_views import administrator
    engagements = HubDatasetEngagement.objects.filter(closed_at=None).select_related("partner").order_by("-created_at")
    if not administrator(request):
        engagements = [item for item in engagements.filter(acceptance_reviewers__user_id=request.user.pk).distinct()
            if request.user.pk in pool(item)]
    engagements = list(engagements)
    with hub_application.state.storage.database.comparison_connection() as db:
        names = dict(db.execute("SELECT dataset_id, pretty_name FROM datasets WHERE dataset_id = ANY(%s)",
            ([item.dataset_id for item in engagements],)).fetchall())
    return Response({"items": [{"id": item.pk, "dataset_id": str(item.dataset_id),
        "dataset_name": names.get(item.dataset_id, str(item.dataset_id)), "partner_name": item.partner.name, "closed": False}
        for item in engagements]})


def require_acceptance_holder(job: Job, actor: int) -> None:
    """Only the administrator holding an acceptance job (or a superuser) may move it on."""
    holder = HubAcceptanceAssignment.objects.filter(job=job, engagement__closed_at=None).values_list("reviewer_id", flat=True).first()
    if holder is None or holder == actor or is_superuser(actor):
        return
    raise PermissionDenied("This acceptance job belongs to another administrator; ask them to transfer it to you first")


def people(ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    names = {row[0]: row[1] or row[0] for row in get_user_model().objects.filter(pk__in=ids).values_list("pk", "username")}
    with hub_application.state.storage.database.comparison_connection() as db:
        names.update({int(row[0]): row[1] for row in db.execute(
            "SELECT cvat_user_id,display_name FROM users WHERE cvat_user_id = ANY(%s)", (list(ids),)).fetchall()})
    return {key: str(value) for key, value in names.items()}


def candidates(engagement: HubDatasetEngagement) -> list[dict[str, object]]:
    """Who may join the pool: Hub administrators, superusers, and the dataset's owner and editors."""
    with hub_application.state.storage.database.comparison_connection() as db:
        rows = db.execute("""SELECT u.cvat_user_id, u.display_name, u.is_admin FROM users u
            WHERE u.disabled_at IS NULL AND u.cvat_user_id IS NOT NULL AND NOT u.is_annotator AND (u.is_admin
                OR u.user_id = (SELECT owner_id FROM datasets WHERE dataset_id = %s)
                OR EXISTS (SELECT 1 FROM dataset_members m
                    WHERE m.dataset_id = %s AND m.user_id = u.user_id AND m.role = 'editor'))""",
            (engagement.dataset_id, engagement.dataset_id)).fetchall()
    people = {int(row[0]): {"id": int(row[0]), "name": row[1], "role": "admin" if row[2] else "editor"} for row in rows}
    active = set(get_user_model().objects.filter(pk__in=people, is_active=True).values_list("pk", flat=True))
    people = {pk: row for pk, row in people.items() if pk in active}
    for pk, username in get_user_model().objects.filter(is_superuser=True, is_active=True).values_list("pk", "username"):
        people[pk] = {"id": pk, "name": people.get(pk, {}).get("name", username), "role": "admin"}
    return sorted(people.values(), key=lambda row: str(row["name"]).lower())


def frame_hashes(job: Job, frames: set[int]) -> dict[int, str | None]:
    from storage_api.cvat_annotations import CVATAnnotationError, frame_hash
    result: dict[int, str | None] = {}
    for frame, path in Image.objects.filter(data_id=job.segment.task.data_id, frame__in=frames).values_list("frame", "path"):
        try:
            result[frame] = frame_hash(path)
        except CVATAnnotationError:
            result[frame] = None
    return result


def sample_view(sample: HubAcceptanceSample) -> dict[str, object]:
    items = sample.items
    jobs = Job.objects.filter(pk__in=sample.jobs).select_related("segment")
    tasks = {job.pk: job.segment.task_id for job in jobs}
    states = {job.pk: (job.stage, job.state) for job in jobs}
    open_jobs = [job for job in sample.jobs if states.get(job, ("", ""))[0] == "acceptance" and states[job][1] in OPEN_STATES]
    return {"id": sample.pk, "created_at": sample.created_at.isoformat(), "jobs": sample.jobs, "open_jobs": open_jobs,
        "items": [{**item, "index": index, "task_id": tasks.get(item["job"])} for index, item in enumerate(items)],
        "passed": sum(item["verdict"] == "passed" for item in items),
        "failed": sum(item["verdict"] == "failed" for item in items),
        "pending": sum(item["verdict"] is None for item in items)}


def desk(request: Request, engagement: HubDatasetEngagement) -> dict[str, object]:
    from cvat.apps.dataset_hub.daily_report import mail_configured
    offered = candidates(engagement)
    roles = {row["id"]: row["role"] for row in offered}
    reviewers = [user for user in stored_pool(engagement) if user in roles]
    emails = set(get_user_model().objects.filter(pk__in=reviewers).exclude(email="").values_list("pk", flat=True))
    manual = set(HubAcceptanceReviewer.objects.filter(engagement=engagement, auto_assign=False).values_list("user_id", flat=True))
    jobs = list(acceptance_jobs(engagement).filter(state__in=OPEN_STATES).select_related("segment__task__data", "hub_acceptance")
        .order_by("updated_date", "pk"))
    validators = dict(HubJobReview.objects.filter(job__in=jobs).values_list("job_id", "reviewed_by"))
    completed = Counter(HubAcceptanceAssignment.objects.filter(engagement=engagement, job__stage="acceptance",
        job__state="completed").values_list("reviewer_id", flat=True))
    rows = []
    loads: Counter = Counter()
    images: Counter = Counter()
    for job in jobs:
        assignment = getattr(job, "hub_acceptance", None)
        holder = assignment.reviewer_id if assignment is not None and assignment.engagement_id == engagement.pk \
            and assignment.reviewer_id in reviewers else None
        count = len(relative_frames(job))
        if holder is not None:
            loads[holder] += 1
            images[holder] += count
        rows.append({"id": job.pk, "task_id": job.segment.task_id, "images": count, "state": job.state,
            "annotator": job.assignee_id, "validator": validators.get(job.pk), "reviewer": holder,
            "updated": job.updated_date.isoformat()})
    names = people(set(reviewers) | {row["annotator"] for row in rows if row["annotator"]} |
        {row["validator"] for row in rows if row["validator"]} | {request.user.pk})
    sample = HubAcceptanceSample.objects.filter(engagement=engagement, reviewer_id=request.user.pk, closed_at=None).order_by("-pk").first()
    from cvat.apps.dataset_hub.partner_views import administrator
    return {"engagement_id": engagement.pk, "dataset_id": str(engagement.dataset_id), "me": request.user.pk,
        "superuser": request.user.is_superuser, "can_manage": administrator(request),
        "auto_assign": engagement.acceptance_auto_assign, "mail_ready": mail_configured(),
        "reviewers": [{"id": reviewer, "name": names.get(reviewer, str(reviewer)), "role": roles[reviewer],
            "has_email": reviewer in emails, "auto_assign": reviewer not in manual,
            "open_jobs": loads[reviewer], "open_images": images[reviewer],
            "completed_jobs": completed[reviewer]} for reviewer in reviewers],
        "candidates": offered, "people": names,
        "unassigned_jobs": sum(row["reviewer"] is None for row in rows),
        "completed_jobs": acceptance_jobs(engagement).filter(state="completed").count(),
        "returned_jobs": returned_jobs(engagement).count(),
        "jobs": rows, "sample": sample_view(sample) if sample is not None else None}


@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def acceptance(request: Request, engagement_id: int) -> Response:
    engagement = active_engagement(engagement_id)
    require_desk_access(request, engagement)
    if request.method == "PUT":
        require_administrator(request)
        draft = Pool(data=request.data)
        draft.is_valid(raise_exception=True)
        wanted = list(dict.fromkeys(draft.validated_data["reviewers"]))
        allowed = {row["id"] for row in candidates(engagement)}
        if set(wanted) - allowed:
            raise ValidationError("Acceptance reviewers must be active Hub administrators or editors of this dataset")
        with capacity_transaction():
            engagement = HubDatasetEngagement.objects.select_for_update().get(pk=engagement.pk, closed_at=None)
            before = stored_pool(engagement)
            removed = set(before) - set(wanted)
            HubAcceptanceReviewer.objects.filter(engagement=engagement, user_id__in=removed).delete()
            HubAcceptanceReviewer.objects.bulk_create([HubAcceptanceReviewer(engagement=engagement, user_id=user,
                added_by=request.user.pk) for user in wanted if user not in before])
            # A removed administrator's open jobs return to the unassigned queue; accepted history stays.
            released = HubAcceptanceAssignment.objects.filter(engagement=engagement, reviewer_id__in=removed,
                job__stage="acceptance", job__state__in=OPEN_STATES).delete()[0]
            HubAcceptanceSample.objects.filter(engagement=engagement, reviewer_id__in=removed, closed_at=None).update(closed_at=timezone.now())
            manual_only = draft.validated_data.get("manual_only")
            if manual_only is not None:
                if set(manual_only) - set(wanted):
                    raise ValidationError("Only acceptance pool members can be limited to transferred jobs")
                HubAcceptanceReviewer.objects.filter(engagement=engagement).update(auto_assign=True)
                HubAcceptanceReviewer.objects.filter(engagement=engagement, user_id__in=manual_only).update(auto_assign=False)
            auto = draft.validated_data["auto_assign"]
            if engagement.acceptance_auto_assign != auto:
                engagement.acceptance_auto_assign = auto
                engagement.save(update_fields=["acceptance_auto_assign"])
            audit.record(request, "workflow", "acceptance.pool_changed", partner_id=engagement.partner_id,
                target=f"engagement #{engagement.pk}", detail={"reviewers": {"before": before, "after": wanted},
                    "released_jobs": released, "auto_assign": auto, "manual_only": manual_only})
    return Response(desk(request, engagement))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def distribute(request: Request, engagement_id: int) -> Response:
    require_administrator(request)
    draft = Distribution(data=request.data)
    draft.is_valid(raise_exception=True)
    values = draft.validated_data
    with capacity_transaction():
        engagement = active_engagement(engagement_id)
        reviewers = pool(engagement)
        if not reviewers:
            raise CapacityConflict("Add acceptance administrators before distributing jobs")
        waiting = [(job, image_count(*segment)) for job, *segment in
            unassigned_jobs(engagement, reviewers).values_list("pk", *image_count_fields())]
        random.shuffle(waiting)
        jobs = [job for job, _ in waiting]
        plan: list[tuple[int, int]] = []
        if values["mode"] == "equal":
            sharing = auto_pool(engagement)
            if not sharing:
                raise CapacityConflict("Every pool member takes transferred jobs only; transfer jobs or enter shares instead")
            loads = open_loads(engagement, sharing)
            # Largest jobs first keeps the image totals close.
            for job, images in sorted(waiting, key=lambda row: -row[1]):
                reviewer = least_loaded(loads, sharing)
                loads[reviewer] += images
                plan.append((job, reviewer))
        else:
            shares = {row["user_id"]: row["jobs"] for row in values["counts"] if row["jobs"]}
            if set(shares) - set(reviewers):
                raise ValidationError("Every share must name an administrator in the acceptance pool")
            if sum(shares.values()) > len(jobs):
                raise CapacityConflict(f"Only {len(jobs)} jobs are waiting; lower the requested shares")
            queue = iter(jobs)
            for reviewer, count in shares.items():
                plan.extend((next(queue), reviewer) for _ in range(count))
        now = timezone.now()
        HubAcceptanceAssignment.objects.filter(job_id__in=[job for job, _ in plan]).delete()
        HubAcceptanceAssignment.objects.bulk_create([HubAcceptanceAssignment(job_id=job, engagement=engagement,
            reviewer_id=reviewer, assigned_by=request.user.pk, assigned_at=now) for job, reviewer in plan])
        given = Counter(reviewer for _, reviewer in plan)
        audit.record(request, "workflow", "acceptance.distributed", partner_id=engagement.partner_id,
            target=f"engagement #{engagement.pk}", detail={"mode": values["mode"], "jobs": len(plan),
                "per_reviewer": {str(key): value for key, value in given.items()}})
    return Response(desk(request, engagement))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def transfer(request: Request, engagement_id: int) -> Response:
    require_desk_access(request, active_engagement(engagement_id))
    draft = Transfer(data=request.data)
    draft.is_valid(raise_exception=True)
    values = draft.validated_data
    job_ids = list(dict.fromkeys(values["job_ids"]))
    with capacity_transaction():
        engagement = active_engagement(engagement_id)
        reviewers = pool(engagement)
        target = values["user_id"]
        if target not in reviewers:
            raise ValidationError("Transfer jobs only to a member of the acceptance pool")
        assignments = {row.job_id: row for row in HubAcceptanceAssignment.objects.select_for_update().filter(
            engagement=engagement, job_id__in=job_ids, job__stage="acceptance", job__state__in=OPEN_STATES)}
        missing = [job for job in job_ids if job not in assignments]
        if missing:
            raise CapacityConflict(f"Jobs are no longer waiting for acceptance or are unassigned: {missing[:20]}")
        foreign = [job for job, row in assignments.items() if row.reviewer_id != request.user.pk]
        if foreign and not request.user.is_superuser:
            raise PermissionDenied(f"You may only transfer your own acceptance jobs: {foreign[:20]}")
        previous = Counter(row.reviewer_id for row in assignments.values())
        HubAcceptanceAssignment.objects.filter(job_id__in=job_ids).update(reviewer_id=target,
            assigned_by=request.user.pk, assigned_at=timezone.now())
        moved = set(job_ids)
        for sample in HubAcceptanceSample.objects.select_for_update().filter(engagement=engagement, closed_at=None).exclude(reviewer_id=target):
            if moved & set(sample.jobs):
                sample.jobs = [job for job in sample.jobs if job not in moved]
                sample.items = [item for item in sample.items if item["job"] not in moved]
                sample.closed_at = None if sample.jobs else timezone.now()
                sample.save(update_fields=["jobs", "items", "closed_at"])
        audit.record(request, "workflow", "acceptance.transferred", partner_id=engagement.partner_id,
            subject_id=target, target=f"engagement #{engagement.pk}", detail={"jobs": job_ids[:200], "count": len(job_ids),
                "from": {str(key): value for key, value in previous.items()}, "to": target})
    return Response(desk(request, engagement))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def create_sample(request: Request, engagement_id: int) -> Response:
    require_desk_access(request, active_engagement(engagement_id))
    draft = SampleDraft(data=request.data)
    draft.is_valid(raise_exception=True)
    values = draft.validated_data
    engagement = active_engagement(engagement_id)
    mine = acceptance_jobs(engagement).filter(state__in=OPEN_STATES, hub_acceptance__engagement=engagement,
        hub_acceptance__reviewer_id=request.user.pk).select_related("segment__task__data").order_by("pk")
    jobs = list(mine if values["job_ids"] is None else mine.filter(pk__in=values["job_ids"]))
    if values["job_ids"] is not None and len(jobs) != len(set(values["job_ids"])):
        outside = sorted(set(values["job_ids"]) - {job.pk for job in jobs})
        raise CapacityConflict(f"Sample only open acceptance jobs you hold: {outside[:20]}")
    if not jobs:
        raise CapacityConflict("You hold no open acceptance jobs to sample")
    frames = [(job, frame) for job in jobs for frame in sorted(relative_frames(job))]
    if not frames:
        raise CapacityConflict("The selected jobs contain no images")
    size = min(len(frames), MAX_SAMPLE_IMAGES, max(values["minimum"], math.ceil(len(frames) * values["percent"] / 100)))
    chosen = sorted(random.sample(frames, size), key=lambda pair: (pair[0].pk, pair[1]))
    by_job: dict[int, list[int]] = {}
    owners = {job.pk: job for job in jobs}
    for job, frame in chosen:
        by_job.setdefault(job.pk, []).append(frame)
    items = []
    for job_id, sampled in by_job.items():
        job = owners[job_id]
        hashes = frame_hashes(job, set(sampled))
        # The label fingerprint is taken when the image is judged, so drawing a large sample reads no labels.
        items.extend({"job": job_id, "frame": frame, "fingerprint": None, "content_sha256": hashes.get(frame),
            "annotator": job.assignee_id, "verdict": None, "note": ""} for frame in sampled)
    with capacity_transaction():
        HubAcceptanceSample.objects.filter(engagement=engagement, reviewer_id=request.user.pk, closed_at=None).update(closed_at=timezone.now())
        sample = HubAcceptanceSample.objects.create(engagement=engagement, reviewer_id=request.user.pk,
            jobs=[job.pk for job in jobs], items=items)
        audit.record(request, "workflow", "acceptance.sampled", partner_id=engagement.partner_id,
            target=f"engagement #{engagement.pk}", detail={"sample": sample.pk, "jobs": len(jobs),
                "images": len(frames), "sampled": len(items), "percent": values["percent"]})
    return Response(desk(request, engagement))


def own_sample(request: Request, engagement_id: int, sample_id: int) -> tuple[HubDatasetEngagement, HubAcceptanceSample]:
    engagement = active_engagement(engagement_id)
    sample = get_object_or_404(HubAcceptanceSample.objects.select_for_update(), pk=sample_id, engagement=engagement,
        closed_at=None)
    if sample.reviewer_id != request.user.pk:
        raise PermissionDenied("This sample belongs to another administrator")
    return engagement, sample


@api_view(["PATCH", "DELETE"])
@permission_classes([IsAuthenticated])
def sample(request: Request, engagement_id: int, sample_id: int) -> Response:
    from cvat.apps.dataset_hub.frame_review import annotation_fingerprints
    require_desk_access(request, active_engagement(engagement_id))
    if request.method == "DELETE":
        with capacity_transaction():
            engagement, current = own_sample(request, engagement_id, sample_id)
            current.closed_at = timezone.now()
            current.save(update_fields=["closed_at"])
        return Response(desk(request, engagement))
    draft = Verdict(data=request.data)
    draft.is_valid(raise_exception=True)
    values = draft.validated_data
    note = values["note"].strip()
    if values["verdict"] == "failed" and not note:
        raise ValidationError("Describe what is wrong with this image before failing it")
    with capacity_transaction():
        _, current = own_sample(request, engagement_id, sample_id)
    if values["item"] >= len(current.items):
        raise ValidationError("Sample item does not exist")
    item = current.items[values["item"]]
    fingerprint = None
    if values["verdict"] is not None:
        # Read the labels outside the shared capacity lock: this is the version the administrator judged.
        job = get_object_or_404(Job.objects.select_related("segment__task__data"), pk=item["job"])
        fingerprint = annotation_fingerprints(job).get(item["frame"])
    with capacity_transaction():
        _, current = own_sample(request, engagement_id, sample_id)
        if values["item"] >= len(current.items) or current.items[values["item"]]["job"] != item["job"]:
            raise CapacityConflict("The sample changed; refresh it")
        current.items[values["item"]] = {**current.items[values["item"]], "verdict": values["verdict"],
            "fingerprint": fingerprint, "note": note if values["verdict"] == "failed" else ""}
        current.save(update_fields=["items"])
    return Response(sample_view(current))


def close_if_finished(current: HubAcceptanceSample) -> None:
    if not Job.objects.filter(pk__in=current.jobs, stage="acceptance", state__in=OPEN_STATES).exists():
        current.closed_at = timezone.now()
        current.save(update_fields=["closed_at"])


def error_text(error: Exception) -> str:
    detail = getattr(error, "detail", None)
    if isinstance(detail, list):
        return "; ".join(str(part) for part in detail)
    if isinstance(detail, dict):
        return "; ".join(f"{key}: {value}" for key, value in detail.items())
    return str(detail if detail is not None else error)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def accept_sample(request: Request, engagement_id: int, sample_id: int) -> Response:
    """Accept a chunk of the sample's jobs. Each job is its own transaction, like an accept from CVAT."""
    from cvat.apps.dataset_hub.frame_review import annotation_fingerprints
    from cvat.apps.engine.serializers import JobWriteSerializer
    require_desk_access(request, active_engagement(engagement_id))
    draft = JobBatch(data=request.data)
    draft.is_valid(raise_exception=True)
    with capacity_transaction():
        engagement, current = own_sample(request, engagement_id, sample_id)
    items = current.items
    if any(item["verdict"] is None for item in items):
        raise CapacityConflict("Mark every sampled image as passed or failed before accepting")
    failed = {item["job"] for item in items if item["verdict"] == "failed"}
    results = []
    for job_id in dict.fromkeys(draft.validated_data["job_ids"]):
        try:
            if job_id not in current.jobs:
                raise ValidationError("This job is not part of the sample")
            if job_id in failed:
                raise CapacityConflict("A sampled image failed; return this job for review instead")
            job = Job.objects.select_related("segment__task__data").get(pk=job_id)
            sampled = [item for item in items if item["job"] == job_id]
            if sampled:
                fingerprints = annotation_fingerprints(job)
                if any(fingerprints.get(item["frame"]) != item["fingerprint"] for item in sampled):
                    raise CapacityConflict("Labels changed after sampling; draw a new sample")
            serializer = JobWriteSerializer(job, data={"state": "completed"}, partial=True,
                context={"hub_actor_id": request.user.pk})
            serializer.is_valid(raise_exception=True)
            serializer.save()
            audit.record(request, "workflow", "job.accepted", partner_id=engagement.partner_id, job_id=job_id,
                target=f"job #{job_id}", detail={"sample": current.pk, "sampled_images": len(sampled)})
            results.append({"job": job_id, "ok": True, "error": None})
        except (APIException, Job.DoesNotExist) as error:
            results.append({"job": job_id, "ok": False, "error": error_text(error)})
    with capacity_transaction():
        current.refresh_from_db()
        if current.closed_at is None:
            close_if_finished(current)
    return Response({"results": results})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def return_job(request: Request, engagement_id: int, sample_id: int) -> Response:
    """Send a job with failed sample images back to validation, marking those images rejected with the notes."""
    from cvat.apps.dataset_hub.frame_review import annotation_fingerprints, record_decision
    from cvat.apps.dataset_hub.work_notifications import notify_people
    from cvat.apps.engine.serializers import JobWriteSerializer
    require_desk_access(request, active_engagement(engagement_id))
    draft = ReturnedJob(data=request.data)
    draft.is_valid(raise_exception=True)
    job_id = draft.validated_data["job_id"]
    with capacity_transaction():
        engagement, current = own_sample(request, engagement_id, sample_id)
        failures = [item for item in current.items if item["job"] == job_id and item["verdict"] == "failed"]
        if not failures:
            raise CapacityConflict("Only jobs with a failed sample image are returned from the sample")
        job = get_object_or_404(Job.objects.select_related("segment__task__data"), pk=job_id)
        validator = HubJobReview.objects.filter(job=job).values_list("reviewed_by", flat=True).first()
        serializer = JobWriteSerializer(job, data={"stage": "validation", "state": "new"}, partial=True,
            context={"hub_actor_id": request.user.pk})
        serializer.is_valid(raise_exception=True)
        job = serializer.save()
        storage = hub_application.state.storage
        generation = storage.database.working_state(engagement.dataset_id).generation
        fingerprints = annotation_fingerprints(job)
        for item in failures:
            if item["frame"] in fingerprints:
                record_decision(job, item["frame"], fingerprints[item["frame"]], "rejected",
                    RETURN_PREFIX + item["note"], request.user.pk, generation)
        if validator is not None:
            notify_people(job, request.user.pk, {validator}, HubWorkNotification.Kind.FRAME_REJECTED,
                failures[0]["frame"], None, RETURN_PREFIX + "; ".join(item["note"] for item in failures))
        audit.record(request, "workflow", "acceptance.returned", partner_id=engagement.partner_id, job_id=job_id,
            target=f"job #{job_id}", detail={"sample": current.pk, "frames": [item["frame"] for item in failures],
                "notes": [item["note"] for item in failures]})
        close_if_finished(current)
    return Response(sample_view(current))


# ── Single-job decisions for API clients (the Hub MCP endpoint) ────────────────────────────────────────────


def labels_version(job: Job) -> str:
    """One digest of every frame's saved labels, so a decision can prove it judged the current labels."""
    from cvat.apps.dataset_hub.frame_review import annotation_fingerprints
    fingerprints = annotation_fingerprints(job)
    return hashlib.sha256(json.dumps(sorted(fingerprints.items())).encode()).hexdigest()[:32]


def awaits_acceptance(job: Job) -> bool:
    return job.stage == "acceptance" and job.state in OPEN_STATES


def holds_open_acceptance_job(job: Job, user_id: int) -> bool:
    """The user is in the job's acceptance pool and holds the job while it still waits for acceptance."""
    return awaits_acceptance(job) and holds_acceptance_job(job, user_id)


def reports_acceptance_issues(job: Job, user_id: int) -> bool:
    """The acceptance holder may describe errors on the job, and keeps doing so after returning it to validation;
    once the partner relabels the job, its issues are the partner's again."""
    return (job.stage == "validation" or awaits_acceptance(job)) and holds_acceptance_job(job, user_id)


def holds_acceptance_job(job: Job, user_id: int) -> bool:
    assignment = HubAcceptanceAssignment.objects.select_related("engagement").filter(
        job=job, reviewer_id=user_id, engagement__closed_at=None).first()
    return assignment is not None and user_id in pool(assignment.engagement)


def held_acceptance_job(job_id: int, actor: int) -> Job:
    """An open acceptance job the actor may decide: administrator or pool member, and holder of the job."""
    from cvat.apps.iam.dataset_hub_permissions import is_hub_admin
    job = Job.objects.select_related("segment__task__data").filter(pk=job_id, type="annotation").first()
    if job is None:
        raise ValidationError(f"Job {job_id} does not exist")
    dataset_id = hub_application.state.storage.database.cvat_task_dataset(job.segment.task_id)
    if not (is_superuser(actor) or is_hub_admin(actor) or is_acceptance_member(dataset_id, actor)):
        raise PermissionDenied("Only Hub administrators or members of this dataset's acceptance pool may accept or return jobs")
    if job.stage != "acceptance" or job.state not in OPEN_STATES:
        raise CapacityConflict(f"Job {job_id} is not waiting for acceptance (stage={job.stage}, state={job.state})")
    require_acceptance_holder(job, actor)
    return job


def accept_held_job(job_id: int, actor: int, reviewed_version: str, note: str) -> None:
    """Accept one job whose labels are still the ones the caller reviewed; same path as an accept from CVAT."""
    from cvat.apps.engine.serializers import JobWriteSerializer
    job = held_acceptance_job(job_id, actor)
    if labels_version(job) != reviewed_version:
        raise CapacityConflict("Labels changed since they were reviewed; review the job again before accepting")
    serializer = JobWriteSerializer(job, data={"state": "completed"}, partial=True, context={"hub_actor_id": actor})
    serializer.is_valid(raise_exception=True)
    serializer.save()
    engagement = HubDatasetEngagement.objects.filter(
        dataset_id=hub_application.state.storage.database.cvat_task_dataset(job.segment.task_id), closed_at=None).first()
    audit.record(None, "workflow", "job.accepted", actor_id=actor, job_id=job_id, target=f"job #{job_id}",
        partner_id=engagement.partner_id if engagement else None, detail={"via": "mcp", "note": note[:2000]})


def return_held_job(job_id: int, actor: int, problems: list[dict[str, object]]) -> None:
    """Send one job back to validation, rejecting the given frames with their notes, as the desk does."""
    from cvat.apps.dataset_hub.frame_review import annotation_fingerprints, record_decision
    from cvat.apps.dataset_hub.work_notifications import notify_people
    from cvat.apps.engine.serializers import JobWriteSerializer
    with capacity_transaction():
        job = held_acceptance_job(job_id, actor)
        frames = relative_frames(job)
        outside = sorted({int(item["frame"]) for item in problems} - frames)
        if outside:
            raise ValidationError(f"Frames {outside[:20]} are not in job {job_id}")
        dataset_id = hub_application.state.storage.database.cvat_task_dataset(job.segment.task_id)
        validator = HubJobReview.objects.filter(job=job).values_list("reviewed_by", flat=True).first()
        serializer = JobWriteSerializer(job, data={"stage": "validation", "state": "new"}, partial=True,
            context={"hub_actor_id": actor})
        serializer.is_valid(raise_exception=True)
        job = serializer.save()
        generation = hub_application.state.storage.database.working_state(dataset_id).generation
        fingerprints = annotation_fingerprints(job)
        notes: dict[int, list[str]] = {}
        for item in problems:
            notes.setdefault(int(item["frame"]), []).append(str(item["note"]))
        for frame, texts in sorted(notes.items()):
            if frame in fingerprints:
                record_decision(job, frame, fingerprints[frame], "rejected", RETURN_PREFIX + "; ".join(texts)[:1900],
                    actor, generation)
        if validator is not None:
            first = min(notes)
            notify_people(job, actor, {validator}, HubWorkNotification.Kind.FRAME_REJECTED, first, None,
                RETURN_PREFIX + "; ".join(f"frame {frame}: {'; '.join(texts)}" for frame, texts in sorted(notes.items()))[:1900])
        engagement = HubDatasetEngagement.objects.filter(dataset_id=dataset_id, closed_at=None).first()
        audit.record(None, "workflow", "acceptance.returned", actor_id=actor, job_id=job_id, target=f"job #{job_id}",
            partner_id=engagement.partner_id if engagement else None,
            detail={"via": "mcp", "frames": sorted(notes), "notes": [text for texts in notes.values() for text in texts]})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def accepted(request: Request, engagement_id: int) -> Response:
    """Jobs of the engagement already accepted: who accepted each, when, how and with what note.

    The latest job.accepted audit row says who and how (a sample on the desk, MCP); a job accepted in CVAT
    without one falls back to its holder and its last update time. `viewed` counts the job's images its acceptor
    opened through MCP; it is null for other ways of accepting and for calls made before they were logged.
    """
    engagement = active_engagement(engagement_id)
    require_desk_access(request, engagement)
    rows = list(acceptance_jobs(engagement).filter(state="completed").order_by("pk").values_list(
        "pk", "segment__task_id", "assignee_id", "updated_date", *image_count_fields()))
    ids = [row[0] for row in rows]
    events: dict[int, tuple[int | None, object, dict]] = {}
    for job_id, actor, at, detail in HubAuditEvent.objects.filter(action="job.accepted", job_id__in=ids).order_by(
            "at", "pk").values_list("job_id", "actor_id", "at", "detail"):
        events[job_id] = (actor, at, detail or {})
    holders = dict(HubAcceptanceAssignment.objects.filter(job_id__in=ids).values_list("job_id", "reviewer_id"))
    validators = dict(HubJobReview.objects.filter(job_id__in=ids).values_list("job_id", "reviewed_by"))
    viewed = accepted_views(hub_application.state.storage, {job_id: (actor, at) for job_id, (actor, at, detail)
        in events.items() if detail.get("via") == "mcp" and actor is not None})
    jobs = []
    for job_id, task_id, annotator, updated, *segment in rows:
        actor, at, detail = events.get(job_id, (None, None, {}))
        via = "mcp" if detail.get("via") == "mcp" else "sample" if "sample" in detail else "cvat"
        jobs.append({"id": job_id, "task_id": task_id, "images": image_count(*segment), "annotator": annotator,
            "viewed": viewed.get(job_id), "validator": validators.get(job_id), "accepted_by": actor or holders.get(job_id),
            "accepted_at": (at or updated).isoformat(), "via": via, "note": str(detail.get("note") or "")})
    names = people({person for job in jobs for person in (job["annotator"], job["validator"], job["accepted_by"])
        if person is not None})
    return Response({"jobs": jobs, "people": names})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def send_guide(request: Request, engagement_id: int) -> Response:
    """Email pool members how to work the desk and review with Claude; preview=true returns the first message unsent."""
    from django.core.mail import EmailMultiAlternatives

    from cvat.apps.dataset_hub.acceptance_guide import GuideFacts, guide_html, guide_subject, guide_text
    from cvat.apps.dataset_hub.daily_report import MailNotConfigured, mail_connection, mail_setting
    engagement = active_engagement(engagement_id)
    require_administrator(request)
    draft = GuideMail(data=request.data)
    draft.is_valid(raise_exception=True)
    wanted = list(dict.fromkeys(draft.validated_data["recipient_ids"]))
    state = desk(request, engagement)
    members = {row["id"]: row for row in state["reviewers"]}
    outside = [user for user in wanted if user not in members]
    if outside:
        raise ValidationError(f"Chỉ gửi được cho thành viên nhóm nghiệm thu: {outside}")
    addresses = dict(get_user_model().objects.filter(pk__in=wanted, is_active=True).exclude(email="")
        .values_list("pk", "email"))
    missing = [members[user]["name"] for user in wanted if user not in addresses]
    if missing and not draft.validated_data["preview"]:
        raise ValidationError(f"Chưa có email: {', '.join(missing)}. Thêm email ở trang Tài khoản rồi gửi lại.")
    with hub_application.state.storage.database.comparison_connection() as db:
        row = db.execute("SELECT pretty_name FROM datasets WHERE dataset_id = %s", (engagement.dataset_id,)).fetchone()
    first_job = {}
    for job in state["jobs"]:
        first_job.setdefault(job["reviewer"], job["id"])
    sender = state["people"].get(request.user.pk, request.user.username)

    def facts(user: int) -> GuideFacts:
        return GuideFacts(name=members[user]["name"], dataset_name=row[0] if row else str(engagement.dataset_id),
            partner_name=engagement.partner.name, open_jobs=members[user]["open_jobs"],
            open_images=members[user]["open_images"], example_job=first_job.get(user),
            desk_url=request.build_absolute_uri(f"/acceptance?engagement={engagement.pk}"),
            mcp_url=request.build_absolute_uri("/v1/mcp"), sender=sender)
    if draft.validated_data["preview"]:
        sample = facts(wanted[0])
        return Response({"subject": guide_subject(sample), "html": guide_html(sample), "missing_email": missing})
    sent, failed = [], []
    try:
        with mail_connection() as connection:
            for user in wanted:
                message = facts(user)
                mail = EmailMultiAlternatives(guide_subject(message), guide_text(message), mail_setting("MAIL_FROM"),
                    [addresses[user]], connection=connection)
                mail.attach_alternative(guide_html(message), "text/html")
                try:
                    mail.send()
                    sent.append({"id": user, "name": members[user]["name"], "email": addresses[user]})
                except (smtplib.SMTPException, OSError) as error:
                    failed.append({"id": user, "name": members[user]["name"], "error": f"{type(error).__name__}: {error}"})
    except MailNotConfigured as error:
        raise ValidationError(str(error)) from error
    except (smtplib.SMTPException, OSError) as error:
        return Response({"detail": f"Máy chủ mail không gửi được: {type(error).__name__}: {error}"}, status=502)
    if sent:
        audit.record(request, "workflow", "acceptance.guide_sent", partner_id=engagement.partner_id,
            target=f"engagement #{engagement.pk}", detail={"recipients": [item["id"] for item in sent], "failed": len(failed)})
    if failed and not sent:
        return Response({"detail": "Máy chủ mail không gửi được: " + "; ".join(item["error"] for item in failed[:3])}, status=502)
    return Response({"sent": sent, "failed": failed})
