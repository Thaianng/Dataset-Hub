"""Authenticated image review API; all mutations serialize with native annotation Save."""

from hashlib import sha256
from django.shortcuts import get_object_or_404
from django.contrib.auth import get_user_model
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from storage_api.app import app as hub_application
from cvat.apps.engine.models import HubFrameReview, HubFrameReviewEvent, Job, Task
from cvat.apps.dataset_hub.frame_review import (
    JOB_RETURN_PREFIX, annotation_fingerprints, record_decision, require_resolved_issues,
)
from cvat.apps.dataset_hub.acceptance_desk import holds_open_acceptance_job, is_acceptance_member
from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict, annotation_transaction
from cvat.apps.dataset_hub.workforce_review import team_for_job
from cvat.apps.iam.dataset_hub_permissions import is_hub_admin


class Decision(serializers.Serializer):
    action = serializers.ChoiceField(choices=["accepted", "rejected", "approve_all", "reject_all"])
    revision = serializers.CharField(max_length=64)
    # Only reject_all reads it: one note for the whole job instead of an issue on every image.
    reason = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def frame_review(request: Request, job_id: int, frame: int) -> Response:
    with annotation_transaction():
        job = get_object_or_404(Job.objects.select_related("segment__task__data"), pk=job_id, type="annotation")
        from cvat.apps.dataset_hub.partner_scope import require_partner_task
        require_partner_task(request.user.pk, job.segment.task_id)
        if request.method == "POST":
            from cvat.apps.dataset_hub.sprint_lock import require_job_unlocked
            require_job_unlocked(request.user.pk, job)
        Task.objects.select_for_update().get(pk=job.segment.task_id)
        job.refresh_from_db()
        if job.hub_retired:
            raise CapacityConflict("This job was redistributed; open its replacement job")
        team = team_for_job(job)
        if team is None:
            if request.method == "POST":
                raise ValidationError("Configure the dataset review team before reviewing images")
            return Response(None)
        administrator = request.user.is_superuser or is_hub_admin(request.user.pk)
        reviewer = request.user.pk in team.reviewers
        if not (administrator or reviewer or request.user.pk == job.assignee_id
                or is_acceptance_member(team.dataset_id, request.user.pk)):
            raise PermissionDenied("This job is outside your assigned review team")
        storage = hub_application.state.storage
        state = storage.database.working_state(team.dataset_id)
        if state.reverting_to is not None or storage.database.cvat_assignment_deletion(team.dataset_id) is not None:
            raise CapacityConflict("Dataset update is pending; finish the update before reviewing images")
        fingerprints = annotation_fingerprints(job)
        if frame not in fingerprints:
            raise ValidationError(f"Frame {frame} does not belong to job #{job_id}")
        last_event = HubFrameReviewEvent.objects.filter(job=job).order_by("-id").values_list("id", flat=True).first()
        issues_revision = list(job.issues.order_by("id").values_list("id", "resolved", "updated_date"))
        revision = sha256(f"{job.updated_date.isoformat()}:{job.hub_assignment_revision}:{state.generation}:{job.stage}:{job.state}:{last_event}:{issues_revision}".encode()).hexdigest()
        can_review = job.stage == "validation" and (reviewer or administrator)
        if request.method == "POST":
            if not can_review:
                raise PermissionDenied("Image decisions require a submitted job and a reviewer assigned to its dataset")
            body = Decision(data=request.data)
            body.is_valid(raise_exception=True)
            values = body.validated_data
            if values["revision"] != revision:
                raise CapacityConflict("Job or labels changed after loading; refresh before reviewing")
            action = values["action"]
            reason = ""
            if action == "rejected":
                issue_ids = list(job.issues.filter(frame=frame, resolved=False).values_list("id", flat=True))
                if not issue_ids:
                    raise ValidationError("Report an open issue on this image before rejecting it. Describe the correction in the Issues tab")
                reason = "Open issues: " + ", ".join(f"#{identifier}" for identifier in issue_ids)
            if action == "reject_all":
                note = values["reason"].strip()
                if not note:
                    raise ValidationError("Describe what the annotator must fix before returning the whole job")
                reason = JOB_RETURN_PREFIX + note
            if action == "approve_all" and not administrator:
                raise PermissionDenied("Only Hub administrators may approve every image at once")
            targets = list(fingerprints) if action in {"approve_all", "reject_all"} else [frame]
            if action in {"accepted", "approve_all"}:
                require_resolved_issues(job, set(targets))
            for target in targets:
                outcome = {"approve_all": "accepted", "reject_all": "rejected"}.get(action, action)
                record_decision(job, target, fingerprints[target], outcome, reason, request.user.pk, state.generation)
            if action == "rejected" and job.assignee_id is not None:
                from cvat.apps.dataset_hub.work_notifications import notify_people
                from cvat.apps.engine.models import HubWorkNotification
                notify_people(job, request.user.pk, {job.assignee_id}, HubWorkNotification.Kind.FRAME_REJECTED,
                    frame, None, reason)
        last_event = HubFrameReviewEvent.objects.filter(job=job).order_by("-id").values_list("id", flat=True).first()
        revision = sha256(f"{job.updated_date.isoformat()}:{job.hub_assignment_revision}:{state.generation}:{job.stage}:{job.state}:{last_event}:{issues_revision}".encode()).hexdigest()
        open_issues = list(job.issues.filter(resolved=False, frame__in=fingerprints).values("id", "frame"))
        blocked_frames = {issue["frame"] for issue in open_issues}
        decisions = {row.frame: row for row in HubFrameReview.objects.filter(job=job)
            if fingerprints.get(row.frame) == row.fingerprint and
                (row.decision != "accepted" or row.frame not in blocked_frames)}
        accepted = sum(row.decision == "accepted" for row in decisions.values())
        rejected = sorted(number for number, row in decisions.items() if row.decision == "rejected")
        pending = sorted(set(fingerprints) - set(decisions))
        decision = decisions.get(frame)
        from cvat.apps.engine.models import HubFrameTransfer
        history_jobs = {job.pk}
        frontier = {job.pk}
        while frontier:
            parents = set(HubFrameTransfer.objects.filter(destination_id__in=frontier, frame=frame).values_list("source_id", flat=True))
            frontier = parents-history_jobs
            history_jobs.update(frontier)
        events = list(HubFrameReviewEvent.objects.filter(job_id__in=history_jobs, frame=frame).order_by("-id")[:30])
        names = dict(get_user_model().objects.filter(pk__in=[event.actor_id for event in events]).values_list("pk", "username"))
        return Response({"history": [{"id": event.pk, "actor": names.get(event.actor_id, str(event.actor_id)),
            "decision": event.decision, "reason": event.reason, "at": event.created_at.isoformat()} for event in events],
            "revision": revision, "status": decision.decision if decision else "pending",
            "reason": decision.reason if decision else "", "can_review": can_review,
            "can_approve_all": can_review and administrator,
            "can_accept": holds_open_acceptance_job(job, request.user.pk), "partner": team.partner, "accepted": accepted,
            "rejected": rejected, "pending": pending, "total": len(fingerprints),
            "open_issues": open_issues,
            "job_stage": job.stage, "job_state": job.state,
            "actor_id": decision.actor_id if decision else None,
            "reviewed_at": decision.reviewed_at.isoformat() if decision else None})
