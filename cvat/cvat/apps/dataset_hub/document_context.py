"""Read shared document KIE using the native job's existing access policy."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from storage_api.app import app as hub_application
from storage_api.cvat_annotations import frame_hash
from storage_api.cvat_revert import ImageCOCO, native_meta
from storage_api.deps import StorageContext
from storage_api.routers.asset_workspace import read_labels, selected_assets
from storage_api.workspace_models import WorkspaceSelection

from cvat.apps.dataset_hub.job_frames import relative_frames
from cvat.apps.dataset_hub.viewing_guard import refusal
from cvat.apps.engine.models import Job
from cvat.apps.engine.permissions import JobPermission
from cvat.apps.iam.permissions import get_iam_context


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def document_context(request: Request, job_id: int, frame: int) -> Response:
    job = get_object_or_404(Job.objects.select_related("segment__task__data"), pk=job_id, type="annotation")
    if not JobPermission(**get_iam_context(request, job), obj=job, scope=JobPermission.Scopes.VIEW_ANNOTATIONS).check_access().allow:
        raise PermissionDenied("You cannot read this annotation job's document labels")
    storage: StorageContext = hub_application.state.storage
    dataset = storage.database.cvat_task_dataset(job.segment.task_id)
    if dataset is None:
        return Response([])
    if not any(row.task_id == job.segment.task_id for row in storage.database.cvat_tasks(dataset)):
        raise PermissionDenied("This dataset task is archived")
    if frame not in relative_frames(job):
        raise ValidationError(f"Frame {frame} does not belong to job {job_id}")
    refused = refusal(request, job, f"job-{job.pk}", "annotations", "", None)
    if refused is not None:
        return Response({"detail": refused}, status=403)
    digest = frame_hash(native_meta(job.segment.task_id).frames[frame].name)
    assets, descriptors = selected_assets(storage, dataset, WorkspaceSelection(hashes=[digest], version=None))
    entries = read_labels(storage, assets, descriptors, None)[digest]
    labels = []
    for entry in entries:
        if entry.annotation_format != "coco":
            continue
        annotations = [annotation.model_dump(mode="json", exclude_none=True)
            for annotation in ImageCOCO.model_validate(entry.label).annotations if annotation.document_scope is not None]
        if annotations:
            labels.append(entry.model_copy(update={"label": {"annotations": annotations}}).model_dump(mode="json"))
    return Response(labels)
