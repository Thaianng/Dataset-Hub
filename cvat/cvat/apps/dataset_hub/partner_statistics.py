"""Count reviewed images, preserving the annotator responsible at each decision."""

from django.db.models import Count, Exists, OuterRef, Q
from pydantic import BaseModel, Field

from cvat.apps.dataset_hub.frame_review import empty_annotation_fingerprint
from cvat.apps.engine.models import (
    HubDatasetEngagement, HubFrameProgress, HubFrameReview, HubFrameReviewEvent, Job,
)


class ImageStatistics(BaseModel):
    delivered: int = Field(ge=0)
    assigned: int = Field(ge=0)
    accepted: int = Field(ge=0)
    rejected: int = Field(ge=0)
    unlabeled: int = Field(ge=0)
    unattributed: int = Field(ge=0)


class AnnotatorImageStatistics(BaseModel):
    assigned_images: int = Field(ge=0)
    accepted_images: int = Field(ge=0)
    rejected_images: int = Field(ge=0)
    returned_images: int = Field(ge=0)
    unlabeled_images: int = Field(ge=0)
    # Images without a current decision, split by where their job stands; they belong to its assignee.
    waiting_images: int = Field(default=0, ge=0)
    in_progress_images: int = Field(default=0, ge=0)
    untouched_images: int = Field(default=0, ge=0)


def empty_annotator_statistics() -> AnnotatorImageStatistics:
    return AnnotatorImageStatistics(assigned_images=0, accepted_images=0, rejected_images=0,
        returned_images=0, unlabeled_images=0)


def saved_annotator_statistics(saved: dict[str, int] | None) -> dict[str, int] | None:
    """Closing needs every job completed, so summaries saved before the undecided counts existed have none."""
    return None if saved is None else AnnotatorImageStatistics.model_validate(saved).model_dump()


def engagement_image_statistics(
    engagement: HubDatasetEngagement, jobs: list[Job], generation: int, delivered: int,
) -> tuple[ImageStatistics, dict[int, AnnotatorImageStatistics], dict[int, int]]:
    stats = ImageStatistics(delivered=delivered, assigned=sum(job.segment.frame_count for job in jobs),
        accepted=0, rejected=0, unlabeled=0, unattributed=0)
    members: dict[int, AnnotatorImageStatistics] = {}
    job_empty: dict[int, int] = {}
    decided: dict[int, int] = {}
    for job in jobs:
        if job.assignee_id is not None:
            person = members.setdefault(job.assignee_id, empty_annotator_statistics())
            person.assigned_images += job.segment.frame_count
    # A reviewed empty fingerprint proves that no saved shapes, tags or tracks remain.
    reviewed = HubFrameReview.objects.filter(job__in=jobs, workspace_generation=generation,
        reviewed_at__gte=engagement.created_at)
    decisions = reviewed.values("job_id", "annotator_id", "decision").annotate(
            count=Count("id"), empty=Count("id", filter=Q(fingerprint=empty_annotation_fingerprint(generation))))
    for row in decisions:
        decided[row["job_id"]] = decided.get(row["job_id"], 0) + row["count"]
        accepted = row["decision"] == "accepted"
        if accepted:
            stats.accepted += row["count"]
            stats.unlabeled += row["empty"]
            job_empty[row["job_id"]] = job_empty.get(row["job_id"], 0) + row["empty"]
        else:
            stats.rejected += row["count"]
        if row["annotator_id"] is None:
            continue
        person = members.setdefault(row["annotator_id"], empty_annotator_statistics())
        if accepted:
            person.accepted_images += row["count"]
            person.unlabeled_images += row["empty"]
        else:
            person.rejected_images += row["count"]
    worked = HubFrameProgress.objects.filter(job__in=jobs).filter(
        Q(edited_at__isnull=False) | Q(confirmed_at__isnull=False))
    undecided = dict(worked.filter(~Exists(reviewed.filter(job_id=OuterRef("job_id"), frame=OuterRef("frame"))))
        .values_list("job_id").annotate(count=Count("id")))
    for job in jobs:
        if job.assignee_id is None:
            continue
        person = members[job.assignee_id]
        remaining = job.segment.frame_count - decided.get(job.pk, 0)
        if job.stage == "annotation":
            person.in_progress_images += undecided.get(job.pk, 0)
            person.untouched_images += remaining - undecided.get(job.pk, 0)
        else:
            person.waiting_images += remaining
    # Repeated rejection of the same image is one returned image, even after reassignment.
    returned = HubFrameReviewEvent.objects.filter(job__segment__task_id__in={job.segment.task_id for job in jobs}, decision="rejected",
        created_at__gte=engagement.created_at)
    returns = returned.exclude(annotator_id=None).values(
            "annotator_id", "job__segment__task_id").annotate(count=Count("frame", distinct=True))
    for row in returns:
        person = members.setdefault(row["annotator_id"], empty_annotator_statistics())
        person.returned_images += row["count"]
    stats.unattributed = reviewed.filter(annotator_id=None).values_list("job_id", "frame").union(
        returned.filter(annotator_id=None).values_list("job_id", "frame")).count()
    return stats, members, job_empty
