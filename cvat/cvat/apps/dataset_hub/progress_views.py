"""Assigned annotators confirm checked frames without gaining access to Hub pages."""

from hashlib import sha256
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from storage_api.app import app as hub_application
from storage_api.deps import StorageContext

from cvat.apps.dataset_hub.acceptance_desk import is_acceptance_member
from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict, annotation_transaction
from cvat.apps.dataset_hub.workforce_progress import frame_status, initialize_progress
from cvat.apps.dataset_hub.workforce_review import team_for_job
from cvat.apps.engine.models import HubFrameProgress, Job, Task
from cvat.apps.iam.dataset_hub_permissions import is_hub_admin, task_roles


class Confirmation(serializers.Serializer):
    fingerprint = serializers.CharField(allow_blank=True, max_length=64)
    generation = serializers.IntegerField(min_value=0)


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def progress(request: Request, job_id: int, frame: int) -> Response:
    with annotation_transaction():
        job = get_object_or_404(Job.objects.select_related("segment__task__data"), pk=job_id, type="annotation")
        from cvat.apps.dataset_hub.partner_scope import require_partner_task
        require_partner_task(request.user.pk, job.segment.task_id)
        if request.method == "POST":
            from cvat.apps.dataset_hub.sprint_lock import require_task_unlocked
            require_task_unlocked(request.user.pk, job.segment.task_id)
        storage: StorageContext = hub_application.state.storage
        dataset = storage.database.cvat_task_dataset(job.segment.task_id)
        if dataset is None:
            if request.method == "POST":
                raise ValidationError("Frame progress requires a Dataset Hub managed job")
            return Response(None)
        Task.objects.select_for_update().get(pk=job.segment.task_id)
        job.refresh_from_db()
        if job.hub_retired:
            raise CapacityConflict("This job was redistributed; open its replacement job")
        role = task_roles(request.user.pk).get(job.segment.task_id)
        if not any(row.task_id == job.segment.task_id for row in storage.database.cvat_tasks(dataset)):
            raise PermissionDenied("This dataset task is archived")
        team = team_for_job(job)
        administrator = request.user.is_superuser or is_hub_admin(request.user.pk)
        assigned = job.assignee_id == request.user.pk and (team is None or request.user.pk in team.annotators)
        reviewer = team is not None and request.user.pk in team.reviewers
        if not (assigned or administrator or reviewer or role == "admin"
                or is_acceptance_member(dataset, request.user.pk)):
            raise PermissionDenied("Only the assigned annotator, dataset reviewers or acceptance reviewers can inspect frame progress")
        data = job.segment.task.data
        absolute_frame = data.start_frame + frame * data.get_frame_step()
        if absolute_frame not in job.segment.frame_set:
            raise ValidationError(f"Frame {frame} does not belong to job {job_id}")
        state = storage.database.working_state(dataset)
        if state.reverting_to is not None or storage.database.cvat_assignment_deletion(dataset) is not None:
            raise CapacityConflict("Dataset is being restored or assignments deleted; finish that operation first")
        fingerprint = sha256(job.updated_date.isoformat().encode()).hexdigest()
        can_confirm = assigned and job.stage == "annotation" and job.state != "completed"
        if request.method == "POST":
            if not can_confirm:
                raise PermissionDenied("Only the active assigned annotator can confirm this frame")
            body = Confirmation(data=request.data)
            body.is_valid(raise_exception=True)
            if body.validated_data != {"fingerprint": fingerprint, "generation": state.generation}:
                raise CapacityConflict("Labels changed after loading progress; reload the frame before confirming")
            initialize_progress(job)
            now = timezone.now()
            HubFrameProgress.objects.get_or_create(job=job, frame=frame, defaults={
                "edited_at": None, "edited_by": None, "confirmed_at": None, "confirmed_by": None,
            })
            HubFrameProgress.objects.filter(job=job, frame=frame).update(confirmed_at=now, confirmed_by=request.user.pk)
            Job.objects.filter(pk=job.pk, hub_started_at=None).update(hub_started_at=now)
        return Response({"status": frame_status(job, frame), "fingerprint": fingerprint,
            "generation": state.generation, "can_confirm": can_confirm})
