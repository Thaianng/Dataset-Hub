"""External partner access is bounded by active dataset engagements, not hostnames."""

from django.contrib.auth import get_user_model
from rest_framework.exceptions import PermissionDenied
from cvat.apps.engine.models import HubPartnerMember, HubDatasetEngagement
from storage_api.app import app as hub_application


def partner_membership(user_id: int) -> HubPartnerMember | None:
    from cvat.apps.iam.dataset_hub_permissions import is_hub_admin
    if is_hub_admin(user_id) or get_user_model().objects.filter(pk=user_id, is_superuser=True).exists():
        return None
    members = list(HubPartnerMember.objects.filter(user_id=user_id, user__is_active=True).select_related("partner"))
    if len(members) > 1:
        raise PermissionDenied("This external account belongs to multiple partners. Ask a Hub administrator to resolve its membership.")
    if not members:
        return None
    if hub_application.state.storage.database.resolve_cvat_user(user_id) is None:
        raise PermissionDenied("An active linked Hub account is required")
    return members[0]


def partner_task_ids(user_id: int) -> list[int] | None:
    member = partner_membership(user_id)
    if member is None:
        return None
    datasets = list(HubDatasetEngagement.objects.filter(partner_id=member.partner_id, closed_at=None).values_list("dataset_id", flat=True))
    with hub_application.state.storage.database.comparison_connection() as db:
        return [row[0] for row in db.execute(
            "SELECT task_id FROM cvat_tasks WHERE dataset_id=ANY(%s) AND NOT archived AND ready", (datasets,)).fetchall()]


def require_partner_task(user_id: int, task_id: int) -> None:
    tasks = partner_task_ids(user_id)
    if tasks is not None and task_id not in tasks:
        raise PermissionDenied("This task is not part of an active dataset engagement assigned to your partner")
