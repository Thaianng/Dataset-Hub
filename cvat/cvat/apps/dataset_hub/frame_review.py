"""Frame decisions share native Save's lock and never infer approval from job state."""

from hashlib import sha256

from django.utils import timezone
from cvat.apps.engine.models import HubFrameReview, HubFrameReviewEvent, HubJobReview, Job
from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict
from cvat.apps.dataset_hub.workforce_progress import saved_frame_hashes
from cvat.apps.dataset_hub.job_frames import relative_frames

# Reason prefix of the decisions written when a reviewer returns a whole job at once.
JOB_RETURN_PREFIX = "Trả cả job: "
ANOTHER_REVIEW = "Administrator requested another review"


def empty_annotation_fingerprint(generation: int) -> str:
    return sha256(f"{generation}:{sha256(b'[]').hexdigest()}".encode()).hexdigest()


def annotation_fingerprints(job: Job) -> dict[int, str]:
    hashes = saved_frame_hashes(job)
    from storage_api.app import app as hub_application
    database = hub_application.state.storage.database
    dataset_id = database.cvat_task_dataset(job.segment.task_id)
    generation = database.working_state(dataset_id).generation if dataset_id is not None else 0
    empty = empty_annotation_fingerprint(generation)
    return {frame: sha256(f"{generation}:{hashes[frame]}".encode()).hexdigest() if frame in hashes else empty
        for frame in relative_frames(job)}


def record_decision(job: Job, frame: int, fingerprint: str, decision: str, reason: str, actor: int, generation: int) -> None:
    HubFrameReview.objects.update_or_create(job=job, frame=frame, defaults={
        "fingerprint": fingerprint, "decision": decision, "reason": reason, "workspace_generation": generation,
        "actor_id": actor, "annotator_id": job.assignee_id, "reviewed_at": timezone.now(),
    })
    HubFrameReviewEvent.objects.create(job=job, frame=frame, fingerprint=fingerprint,
        decision=decision, reason=reason, actor_id=actor, annotator_id=job.assignee_id)


def require_complete_review(job: Job) -> None:
    fingerprints = annotation_fingerprints(job)
    require_resolved_issues(job, set(fingerprints))
    accepted = {row.frame for row in HubFrameReview.objects.filter(job=job, decision="accepted")
        if fingerprints.get(row.frame) == row.fingerprint}
    missing = set(fingerprints) - accepted
    if missing:
        raise CapacityConflict(f"Job #{job.pk}: {len(missing)}/{len(fingerprints)} images still require approval; review every image before acceptance")


def require_acceptable_review(job: Job) -> None:
    """Acceptance needs every image approved by the partner, except jobs handed over when their sprint ended:
    those the acceptance pool fixes itself, so only open issues still block them."""
    from cvat.apps.dataset_hub.sprint_lock import handed_over
    if handed_over(job):
        require_resolved_issues(job, set(annotation_fingerprints(job)))
    else:
        require_complete_review(job)


def require_resolved_issues(job: Job, frames: set[int]) -> None:
    issues = list(job.issues.filter(frame__in=frames, resolved=False).values_list("id", "frame"))
    if issues:
        raise CapacityConflict(f"Job #{job.pk}: resolve open issues before approving images: " +
            ", ".join(f"issue #{identifier} (frame {frame})" for identifier, frame in issues))


def drop_decisions(job: Job, frames: set[int], actor: int, reason: str) -> None:
    decisions = HubFrameReview.objects.filter(job=job, frame__in=frames)
    HubFrameReviewEvent.objects.bulk_create([
        HubFrameReviewEvent(job=job, frame=row.frame, fingerprint=row.fingerprint,
            decision="invalidated", reason=reason, actor_id=actor, annotator_id=row.annotator_id) for row in decisions
    ])
    decisions.delete()
    if frames:
        HubJobReview.objects.filter(job=job).delete()


def invalidate_reviews(job: Job, frames: set[int], actor: int, reason: str) -> bool:
    """Drop the frames' decisions; True when that sent the job from acceptance back to validation."""
    drop_decisions(job, frames, actor, reason)
    if frames:
        # A job handed over at sprint end is fixed in acceptance; it has no partner review to go back to.
        from cvat.apps.engine.models import HubJobHandover
        if not HubJobHandover.objects.filter(job=job).exists():
            return bool(Job.objects.filter(pk=job.pk, stage="acceptance").update(stage="validation", state="new"))
    return False


def reopen_job_return(job: Job, actor: int) -> None:
    """On resubmission, images rejected by a whole-job return go back to pending.

    The reviewer judged the job as a whole, not each image, so an image the
    annotator left unchanged is not known to be wrong: review it again instead
    of keeping it rejected and bouncing the job back.
    """
    frames = set(HubFrameReview.objects.filter(job=job, decision="rejected",
        reason__startswith=JOB_RETURN_PREFIX).values_list("frame", flat=True))
    if frames:
        invalidate_reviews(job, frames, actor, "Resubmitted after the whole job was returned")
