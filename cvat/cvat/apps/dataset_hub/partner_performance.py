"""Group partner work by reviewer-managed group for a period such as a sprint.

An image counts in the period when its current review decision was made there,
so each image is counted once across consecutive sprints. Returned images come
from the append-only review log: one image per task per annotator, like the
all-time partner statistics.
"""

from collections.abc import Iterable
from typing import Literal

from django.contrib.auth import get_user_model
from django.db.models import Count, Q
from pydantic import BaseModel, Field

from cvat.apps.dataset_hub.frame_review import empty_annotation_fingerprint
from cvat.apps.dataset_hub.partner_activity import ActivityWindow
from cvat.apps.engine.models import HubFrameReview, HubFrameReviewEvent, HubPartnerGroup, HubPartnerMember


class ImageCounts(BaseModel):
    accepted: int = Field(default=0, ge=0)
    rejected: int = Field(default=0, ge=0)
    returned: int = Field(default=0, ge=0)
    unlabeled: int = Field(default=0, ge=0)


class PersonPerformance(ImageCounts):
    user_id: int = Field(gt=0)
    name: str
    role: Literal["administrator", "reviewer", "annotator", "former"]
    group_id: int | None
    working_ms: int = Field(ge=0)


class GroupReference(BaseModel):
    id: int
    name: str


class PerformanceReport(BaseModel):
    groups: list[GroupReference]
    people: list[PersonPerformance]


def in_windows(windows: list[ActivityWindow], field: str) -> Q:
    condition = Q()
    for index, window in enumerate(windows):
        part = Q(job_id__in=list(window.job_tasks), **{f"{field}__gte": window.started, f"{field}__lt": window.ended})
        condition = part if index == 0 else condition | part
    return condition


def empty_frames(generations: Iterable[int]) -> Q:
    """A decision on an empty fingerprint of its own workspace generation means no labels remained."""
    condition = Q()
    for index, generation in enumerate(sorted(generations)):
        part = Q(workspace_generation=generation, fingerprint=empty_annotation_fingerprint(generation))
        condition = part if index == 0 else condition | part
    return condition


def image_counts(windows: list[ActivityWindow], actor: int | None) -> dict[int, ImageCounts]:
    """Review outcomes per annotator for decisions made inside the windows."""
    counts: dict[int, ImageCounts] = {}
    if not windows:
        return counts
    reviews = HubFrameReview.objects.filter(in_windows(windows, "reviewed_at")).exclude(annotator_id=None)
    returned = HubFrameReviewEvent.objects.filter(in_windows(windows, "created_at"), decision="rejected").exclude(annotator_id=None)
    if actor is not None:
        reviews = reviews.filter(annotator_id=actor)
        returned = returned.filter(annotator_id=actor)
    generations = set(reviews.values_list("workspace_generation", flat=True).distinct())
    if generations:
        for row in reviews.values("annotator_id", "decision").annotate(
                count=Count("id"), empty=Count("id", filter=empty_frames(generations))):
            person = counts.setdefault(row["annotator_id"], ImageCounts())
            if row["decision"] == "accepted":
                person.accepted += row["count"]
                person.unlabeled += row["empty"]
            else:
                person.rejected += row["count"]
    for row in returned.values("annotator_id", "job__segment__task_id").annotate(count=Count("frame", distinct=True)):
        counts.setdefault(row["annotator_id"], ImageCounts()).returned += row["count"]
    return counts


def member_role(member: HubPartnerMember) -> Literal["administrator", "reviewer", "annotator"]:
    return "administrator" if member.administrator else "reviewer" if member.reviewer else "annotator"


def visible_scope(partner_id: int, viewer: HubPartnerMember | None) -> tuple[list[HubPartnerGroup], set[int] | None]:
    """Groups and people a viewer may compare; `None` people means everyone with recorded work."""
    groups = HubPartnerGroup.objects.filter(partner_id=partner_id).order_by("name", "id")
    if viewer is None or viewer.administrator:
        return list(groups), None
    own = HubPartnerMember.objects.filter(partner_id=partner_id, user_id=viewer.user_id, annotation_group__isnull=False
        ).values_list("annotation_group__group_id", flat=True).first()
    if not viewer.reviewer:
        return [group for group in groups if group.pk == own], {viewer.user_id}
    if not groups.exists():
        return [], set(HubPartnerMember.objects.filter(partner_id=partner_id).values_list("user_id", flat=True))
    # Mirrors the engagement roster: managed groups, ungrouped people and the reviewer.
    managed = list(groups.filter(reviewers=viewer))
    people = set(HubPartnerMember.objects.filter(partner_id=partner_id).filter(
        Q(annotation_group__group__in=managed) | Q(annotation_group__isnull=True)).values_list("user_id", flat=True))
    return managed, people | {viewer.user_id}


def sprint_report(partner_id: int, viewer: HubPartnerMember | None, images: dict[int, ImageCounts],
                  working: dict[int, int]) -> PerformanceReport:
    groups, visible = visible_scope(partner_id, viewer)
    members = {member.user_id: member for member in HubPartnerMember.objects.filter(
        partner_id=partner_id, user__is_active=True).select_related("user", "annotation_group")}
    people = set(members) | set(images) | set(working)
    if visible is not None:
        people &= visible
    group_ids = {group.pk for group in groups}
    former = dict(get_user_model().objects.filter(pk__in=people - set(members)).values_list("pk", "username"))
    rows: list[PersonPerformance] = []
    for user_id in people:
        member = members.get(user_id)
        if member is None and user_id not in former:
            continue
        membership = getattr(member, "annotation_group", None) if member is not None else None
        group_id = membership.group_id if membership is not None else None
        rows.append(PersonPerformance(user_id=user_id, name=member.user.username if member else former[user_id],
            role=member_role(member) if member else "former",
            group_id=group_id if group_id in group_ids else None, working_ms=working.get(user_id, 0),
            **images.get(user_id, ImageCounts()).model_dump()))
    rows.sort(key=lambda row: (row.name.casefold(), row.user_id))
    return PerformanceReport(groups=[GroupReference(id=group.pk, name=group.name) for group in groups], people=rows)
