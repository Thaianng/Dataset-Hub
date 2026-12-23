"""Audit trail for screen-capture attempts the annotation page notices (PrintScreen, Win/Cmd+Shift, print, tampering).

A browser cannot stop a screenshot. The page hides the image and reports what it saw; the report lands in the
Hub audit log under the account that made it, so a fabricated report can only ever name its own sender.
"""

from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from cvat.apps.dataset_hub import audit, viewing_guard
from cvat.apps.engine.models import HubAuditEvent, Job

ACTION = "screen.capture_attempt"
KINDS = ("print_screen", "capture_shortcut", "print", "tamper", "automation")
QUIET = timedelta(seconds=30)


class CaptureAttempt(serializers.Serializer):
    kind = serializers.ChoiceField(choices=KINDS)
    frame = serializers.IntegerField(min_value=0, required=False, allow_null=True, default=None)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def capture_attempt(request: Request, job_id: int) -> Response:
    """Record one attempt; repeats of the same kind on the same job within 30 seconds are folded away."""
    draft = CaptureAttempt(data=request.data)
    draft.is_valid(raise_exception=True)
    values = draft.validated_data
    job = Job.objects.filter(pk=job_id).select_related("segment").first()
    if job is None:
        raise NotFound("Job not found")
    if values["kind"] == "automation":
        # A browser driven by software: pause viewing for partner accounts, ignore it for the Hub's own staff.
        paused = viewing_guard.restricted_account(request.user.pk)
        if paused:
            viewing_guard.pause(request, "automation", job, {})
        return Response({"recorded": paused, "paused": paused})
    recent = HubAuditEvent.objects.filter(action=ACTION, actor_id=request.user.pk, job_id=job_id,
        detail__kind=values["kind"], at__gte=timezone.now() - QUIET).exists()
    if not recent:
        audit.record(request, "access", ACTION, job_id=job_id, target=f"job #{job_id}",
            detail={"kind": values["kind"], "frame": values["frame"], "task_id": job.segment.task_id})
    return Response({"recorded": not recent})
