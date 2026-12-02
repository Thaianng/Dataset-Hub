"""Record saved frame changes under the same lock as assignment and native Save."""

import json
from hashlib import sha256

from django.utils import timezone
from pydantic import BaseModel, ConfigDict, JsonValue

from cvat.apps.engine.models import HubFrameProgress, HubFrameReviewEvent, HubJobProgress, Job


class FrameAnnotation(BaseModel):
    model_config = ConfigDict(extra="allow")
    frame: int


class SavedAnnotations(BaseModel):
    model_config = ConfigDict(extra="ignore")
    shapes: list[FrameAnnotation]
    tags: list[FrameAnnotation]
    tracks: list[JsonValue]


def canonical(value: JsonValue) -> JsonValue:
    """Ignore transport identity, but retain geometry, HTML and all attributes."""
    if isinstance(value, dict):
        return {key: sorted((canonical(entry) for entry in item), key=encoded)
            if key in {"attributes", "elements"} and isinstance(item, list) else canonical(item)
            for key, item in value.items() if key not in {"id", "source"}}
    if isinstance(value, list):
        return [canonical(item) for item in value]
    return value


def encoded(value: JsonValue) -> str:
    return json.dumps(canonical(value), sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def saved_frame_hashes(job: Job) -> dict[int, str]:
    from cvat.apps.dataset_manager.task import get_job_data

    annotations = SavedAnnotations.model_validate(get_job_data(job.pk))
    rows: dict[int, list[str]] = {}
    for kind, entries in (("shape", annotations.shapes), ("tag", annotations.tags)):
        for entry in entries:
            rows.setdefault(entry.frame, []).append(kind + encoded(entry.model_dump(mode="json")))
    # Interpolated tracks can affect every frame; conservatively protect the whole job.
    if annotations.tracks:
        tracks = encoded(annotations.tracks)
        for frame in range(job.segment.start_frame, job.segment.stop_frame + 1):
            rows.setdefault(frame, []).append(tracks)
    return {frame: sha256(encoded(sorted(items)).encode()).hexdigest() for frame, items in rows.items()}


def initialize_progress(job: Job) -> HubJobProgress:
    progress, _ = HubJobProgress.objects.get_or_create(job=job, defaults={
        "complete": job.hub_started_at is None and job.stage == "annotation" and job.state == "new",
    })
    return progress


def record_changes(job: Job, before: dict[int, str], actor_id: int) -> None:
    after = saved_frame_hashes(job)
    changed = {frame for frame in before.keys() | after.keys() if before.get(frame) != after.get(frame)}
    from cvat.apps.dataset_hub.frame_review import invalidate_reviews
    invalidate_reviews(job, changed, actor_id, "Saved annotations changed")
    now = timezone.now()
    corrected = job.stage == "validation" and job.assignee_id is not None and actor_id != job.assignee_id
    if corrected:
        # A reviewer fixed the submitted work: the image still counts as the annotator's, and the fix is audited.
        HubFrameReviewEvent.objects.bulk_create([HubFrameReviewEvent(job=job, frame=frame, fingerprint=after.get(frame, ""),
            decision="corrected", reason="Reviewer corrected the labels", actor_id=actor_id,
            annotator_id=job.assignee_id) for frame in sorted(changed)])
    editor = job.assignee_id if corrected else actor_id
    HubFrameProgress.objects.bulk_create([
        HubFrameProgress(job=job, frame=frame, edited_at=now, edited_by=editor,
            confirmed_at=None, confirmed_by=None) for frame in changed
    ], update_conflicts=True, unique_fields=["job", "frame"], update_fields=["edited_at", "edited_by"])


def frame_status(job: Job, frame: int) -> str:
    evidence = HubFrameProgress.objects.filter(job=job, frame=frame).first()
    if evidence is not None and evidence.edited_at is not None:
        return "edited"
    if evidence is not None and evidence.confirmed_at is not None:
        return "confirmed"
    coverage = HubJobProgress.objects.filter(job=job).first()
    if coverage is not None:
        return "untouched" if coverage.complete else "unknown"
    return "untouched" if job.hub_started_at is None and job.stage == "annotation" and job.state == "new" else "unknown"
