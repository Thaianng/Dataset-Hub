"""Partner-wide groups and job-scoped reviewer grants."""

from django.db.models import Q, QuerySet
from rest_framework.exceptions import PermissionDenied

from cvat.apps.engine.models import HubPartnerGroup, HubPartnerGroupMember, HubPartnerMember, Job


def reviewer_group_filter(actor: int) -> Q:
    return Q(hub_group__reviewers__user_id=actor, hub_group__reviewers__user__is_active=True, hub_group__reviewers__reviewer=True) | Q(
        hub_group__partner__hubpartnermember__user_id=actor,
        hub_group__partner__hubpartnermember__administrator=True)


def scoped_review_jobs(jobs: QuerySet[Job], actor: int) -> QuerySet[Job]:
    """Legacy ungrouped work stays available until its group is explicitly selected."""
    return jobs.filter(Q(hub_group=None) | reviewer_group_filter(actor)).distinct()


def group_reviewer_map(group_ids: set[int]) -> dict[int, list[int]]:
    """Resolve page-sized group grants in two queries, independent of job count."""
    groups = dict(HubPartnerGroup.objects.filter(pk__in=group_ids).values_list("pk", "partner_id"))
    people = list(HubPartnerMember.objects.filter(partner_id__in=set(groups.values()), user__is_active=True,
        reviewer=True).values_list("user_id", "partner_id", "administrator", "review_groups__id"))
    return {group_id: sorted({user_id for user_id, owner_id, admin, review_group in people
        if owner_id == partner_id and (admin or review_group == group_id)}) for group_id, partner_id in groups.items()}


def annotator_group(partner_id: int, user_id: int) -> int | None:
    return HubPartnerGroupMember.objects.filter(member__partner_id=partner_id, member__user_id=user_id
        ).values_list("group_id", flat=True).first()


def require_group_manager(group: HubPartnerGroup, actor: int) -> None:
    from cvat.apps.iam.dataset_hub_permissions import is_hub_admin
    from django.contrib.auth import get_user_model
    if is_hub_admin(actor) or get_user_model().objects.filter(pk=actor, is_superuser=True).exists():
        return
    if not HubPartnerMember.objects.filter(partner_id=group.partner_id, user_id=actor,
            user__is_active=True, reviewer=True).filter(Q(administrator=True) | Q(review_groups=group)).exists():
        raise PermissionDenied(f"You are not a reviewer assigned to group #{group.pk}")


def require_job_manager(job: Job, actor: int) -> None:
    if job.hub_group_id is not None:
        require_group_manager(job.hub_group, actor)


def require_target_manager(partner_id: int, user_id: int, actor: int) -> None:
    group_id = annotator_group(partner_id, user_id)
    if group_id is not None:
        require_group_manager(HubPartnerGroup.objects.get(pk=group_id), actor)
