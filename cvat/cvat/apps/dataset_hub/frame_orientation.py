"""Correct the orientation of a scanned image that was stored rotated or mirrored.

The stored file never changes. Hub records the correction per dataset image; CVAT shows the corrected
pixels (chunks are built through ``MediaCache.read_raw_images``) and keeps every label on the image people
see, so shapes and issues move with the image and the frame takes the new size. Image decisions keep their
verdict: turning a page is not a label change.
"""

import math
from uuid import UUID

from django.db import transaction
from django.db.models import F
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from cvat.apps.engine import models
from storage_api.cvat_annotations import frame_hash
from storage_api.image_orientation import OPERATIONS, OrientationError, between, compose, shape_geometry


def issue_position(position: list[float], move) -> list[float]:
    """Issue regions are boxes [x1, y1, x2, y2] or point lists."""
    if len(position) == 4:
        corners = move.points(position)
        return [min(corners[::2]), min(corners[1::2]), max(corners[::2]), max(corners[1::2])]
    return move.points(position)


def drop_cached_chunks(task_id: int) -> None:
    """Chunks, previews and job chunks of a task are rebuilt from the corrected pixels on the next request."""
    from cvat.apps.engine.cache import MediaCache

    task = models.Task.objects.select_related("data").get(pk=task_id)
    cache = MediaCache()
    size = task.data.chunk_size or 1
    qualities = list(models.FrameQuality)
    keys = [cache._make_chunk_key(task, number, quality=quality)
            for number in range(math.ceil(task.data.size / size) + 1) for quality in qualities]
    for segment in task.segment_set.all():
        count = math.ceil(len(segment.frame_set) / size) + 1
        keys.append(cache._make_preview_key(segment))
        for number in range(count):
            for quality in qualities:
                keys.append(cache._make_chunk_key(segment, number, quality=quality))
                keys.append(cache._make_segment_task_chunk_key(segment, number, quality=quality))
        for job in segment.job_set.all():
            keys.extend(cache._make_chunk_key(job, number, quality=quality) for number in range(count) for quality in qualities)
    cache._bulk_delete_cache_items(keys)


def reorient_task_images(task_id: int, targets: dict[str, int]) -> set[int]:
    """Show each image of one task (content hash -> orientation) with its target orientation.

    Runs inside the caller's transaction with the task row locked. Returns the jobs whose frames changed."""
    task = models.Task.objects.select_related("data").get(pk=task_id)
    if task.data_id is None:
        return set()
    images = [image for image in task.data.images.all()
              if targets.get(frame_hash(image.path), image.hub_orientation) != image.hub_orientation]
    if not images:
        return set()
    if models.LabeledTrack.objects.filter(job__segment__task_id=task_id).exists():
        raise ValidationError(f"Task {task_id} has tracks; image orientation can only change on shape-only tasks")
    frames = {image.frame for image in images}
    jobs = {job.pk for job in models.Job.objects.filter(segment__task_id=task_id).select_related("segment")
            if frames & set(job.segment.frame_set)}
    for image in images:
        move = between(image.hub_orientation, targets[frame_hash(image.path)], image.width, image.height)
        shapes = list(models.LabeledShape.objects.filter(job__segment__task_id=task_id, frame=image.frame))
        for shape in shapes:
            try:
                points, rotation = shape_geometry(shape.type, list(shape.points), shape.rotation, move)
            except OrientationError as error:
                raise ValidationError(f"{error}: shape #{shape.pk}") from error
            shape.points, shape.rotation = points, rotation
        models.LabeledShape.objects.bulk_update(shapes, ["points", "rotation"], batch_size=500)
        issues = list(models.Issue.objects.filter(job__segment__task_id=task_id, frame=image.frame))
        for issue in issues:
            issue.position = issue_position(list(issue.position), move)
        models.Issue.objects.bulk_update(issues, ["position"])
        questions = [entry for entry in models.HubQuestion.objects.filter(
            job__segment__task_id=task_id, frame=image.frame) if entry.position]
        for question in questions:
            question.position = issue_position(list(question.position), move)
        models.HubQuestion.objects.bulk_update(questions, ["position"])
        image.width, image.height = move.output_size
        image.hub_orientation = targets[frame_hash(image.path)]
    models.Image.objects.bulk_update(images, ["width", "height", "hub_orientation"])
    now = timezone.now()
    models.Segment.objects.filter(task_id=task_id).update(chunks_updated_date=now)
    # Open editors reload (their Save is refused) and the next Hub checkpoint sees a changed job.
    models.Job.objects.filter(pk__in=jobs).update(updated_date=now, hub_assignment_revision=F("hub_assignment_revision") + 1)
    models.Task.objects.filter(pk=task_id).update(updated_date=now)
    transaction.on_commit(lambda: drop_cached_chunks(task_id))
    return jobs


def sync_task_orientations(storage, dataset_id: UUID, task_id: int) -> None:
    """Give a task's frames the dataset's recorded orientations, e.g. right after its images were attached."""
    from cvat.apps.dataset_hub.workforce_capacity import annotation_transaction

    paths = list(models.Image.objects.filter(data__task__id=task_id).values_list("path", flat=True))
    recorded = storage.database.image_orientations(dataset_id, [bytes.fromhex(frame_hash(path)) for path in paths])
    targets = {frame_hash(path): recorded.get(frame_hash(path), 1) for path in paths}
    with annotation_transaction():
        models.Task.objects.select_for_update().get(pk=task_id)
        reorient_task_images(task_id, targets)


class OrientationChange(serializers.Serializer):
    # Relative to the image as it is shown now. Labels move on the server; the editor reloads afterwards.
    operation = serializers.ChoiceField(choices=sorted(OPERATIONS))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def frame_orientation(request: Request, job_id: int, frame: int) -> Response:
    from storage_api.app import app as hub_application
    from cvat.apps.dataset_hub import audit
    from cvat.apps.dataset_hub.frame_review import annotation_fingerprints
    from cvat.apps.dataset_hub.partner_scope import require_partner_task
    from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict, annotation_transaction
    from cvat.apps.iam.dataset_hub_permissions import is_hub_admin, labels_editable

    body = OrientationChange(data=request.data)
    body.is_valid(raise_exception=True)
    storage = hub_application.state.storage
    with annotation_transaction():
        job = get_object_or_404(models.Job.objects.select_related("segment__task__data"), pk=job_id, type="annotation")
        task_id = job.segment.task_id
        require_partner_task(request.user.pk, task_id)
        from cvat.apps.dataset_hub.sprint_lock import require_job_unlocked
        require_job_unlocked(request.user.pk, job)
        dataset_id = storage.database.cvat_task_dataset(task_id)
        if dataset_id is None:
            raise ValidationError("Image orientation is corrected on Dataset Hub tasks only")
        # Every task of the dataset may show this image; lock them in one order so two corrections cannot deadlock.
        task_ids = sorted({row.task_id for row in storage.database.cvat_tasks(dataset_id)} | {task_id})
        list(models.Task.objects.select_for_update().filter(pk__in=task_ids).order_by("pk").values_list("pk", flat=True))
        job.refresh_from_db()
        if job.hub_retired:
            raise CapacityConflict("This job was redistributed; open its replacement job")
        state = storage.database.working_state(dataset_id)
        if state.reverting_to is not None or storage.database.cvat_assignment_deletion(dataset_id) is not None:
            raise CapacityConflict("Dataset update is pending; finish the update before turning images")
        if models.HubDatasetEngagement.objects.filter(dataset_id=dataset_id, closed_at=None, released_version__isnull=False).exists():
            raise CapacityConflict("This engagement has been published. Close it and create a new engagement before editing accepted labels")
        administrator = request.user.is_superuser or is_hub_admin(request.user.pk)
        from cvat.apps.dataset_hub.workforce_review import team_for_job
        if team_for_job(job) is None and not (administrator or job.assignee_id == request.user.pk):
            raise PermissionDenied("Only the job's annotator or a Hub administrator can turn its images")
        if not labels_editable(request.user, job, administrator):
            raise PermissionDenied("Labels are locked for this review stage. Return the job for corrections before turning images.")
        if frame not in set(job.segment.frame_set):
            raise ValidationError(f"Frame {frame} does not belong to job #{job_id}")
        image = get_object_or_404(models.Image, data_id=job.segment.task.data_id, frame=frame)
        digest = frame_hash(image.path)
        target = compose(image.hub_orientation, OPERATIONS[body.validated_data["operation"]])
        shown = models.Image.objects.filter(data__task__id__in=task_ids, path=image.path).values_list("data__task__id", "frame")
        affected = [job for job in models.Job.objects.filter(segment__task_id__in={task for task, _ in shown}, type="annotation")
                    .select_related("segment") if any(task == job.segment.task_id and number in set(job.segment.frame_set)
                                                      for task, number in shown)]
        before = {job.pk: annotation_fingerprints(job) for job in affected}
        previous = storage.database.image_orientations(dataset_id, [bytes.fromhex(digest)]).get(digest, 1)
        actor = request.user.username
        storage.database.set_image_orientation(dataset_id, bytes.fromhex(digest), target, actor)
        try:
            for task in sorted({task for task, _ in shown}):
                reorient_task_images(task, {digest: target})
            kept = 0
            for job in affected:
                job.refresh_from_db()
                after = annotation_fingerprints(job)
                for decision in models.HubFrameReview.objects.filter(job=job, frame__in=[number for task, number in shown
                                                                                     if task == job.segment.task_id]):
                    if before[job.pk].get(decision.frame) == decision.fingerprint and decision.frame in after:
                        decision.fingerprint = after[decision.frame]
                        decision.save(update_fields=["fingerprint"])
                        kept += 1
            image.refresh_from_db()
            audit.record(request, "labels", "cvat.image_orientation_changed", job_id=job_id, target=digest, detail={
                "dataset_id": str(dataset_id), "frame": frame, "operation": body.validated_data["operation"],
                "before": previous, "after": target, "tasks": sorted({task for task, _ in shown}), "decisions_kept": kept,
            })
        except BaseException:
            storage.database.set_image_orientation(dataset_id, bytes.fromhex(digest), previous, actor)
            raise
    return Response({"orientation": target, "width": image.width, "height": image.height})
