"""Preview then commit a frame allocation under dataset, capacity and task locks."""

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from cvat.apps.dataset_hub import audit
from cvat.apps.dataset_hub.partner_views import require_reviewer, engagement_jobs
from cvat.apps.dataset_hub.partner_redistribution import RedistributionDraft, plan_redistribution, apply_redistribution
from cvat.apps.dataset_hub.workforce_capacity import capacity_transaction, CapacityConflict
from cvat.apps.engine.models import HubDatasetEngagement, HubRedistribution, Task
from storage_api.app import app as hub_application
from storage_api.db.dataset_lock import LOCK_WAIT_SECONDS


class Draft(serializers.Serializer):
    job_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False, max_length=200)
    user_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), allow_empty=False, max_length=100)
    images_per_job = serializers.IntegerField(min_value=1, max_value=10000)


class Confirmation(Draft):
    signature = serializers.RegexField(r"^[a-f0-9]{64}$")
    operation_id = serializers.UUIDField()


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def preview(request: Request, engagement_id: int) -> Response:
    body = Draft(data=request.data)
    body.is_valid(raise_exception=True)
    with capacity_transaction():
        engagement = get_object_or_404(HubDatasetEngagement, pk=engagement_id, closed_at=None)
        require_reviewer(request, engagement)
        plan = plan_redistribution(engagement, RedistributionDraft.model_validate(body.validated_data), request.user.pk)
    return Response(plan.model_dump(mode="json"))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def execute(request: Request, engagement_id: int) -> Response:
    body = Confirmation(data=request.data)
    body.is_valid(raise_exception=True)
    values = body.validated_data
    engagement = get_object_or_404(HubDatasetEngagement, pk=engagement_id, closed_at=None)
    require_reviewer(request, engagement)
    from cvat.apps.dataset_hub.sprint_lock import require_engagement_unlocked
    require_engagement_unlocked(request.user.pk, engagement)
    database = hub_application.state.storage.database
    lock = database.acquire_dataset_version_lock(engagement.dataset_id, LOCK_WAIT_SECONDS)
    if lock is None:
        raise CapacityConflict("Dataset is synchronizing or publishing; wait for that operation before redistributing")
    try:
        with capacity_transaction():
            engagement.refresh_from_db()
            require_reviewer(request, engagement)
            previous = HubRedistribution.objects.filter(pk=values["operation_id"]).first()
            if previous is not None:
                if previous.engagement_id != engagement.pk or previous.actor_id != request.user.pk or previous.signature != values["signature"]:
                    raise CapacityConflict("This operation ID already belongs to a different allocation")
                return Response(previous.result)
            task_ids = list(engagement_jobs(engagement).filter(pk__in=values["job_ids"]).values_list("segment__task_id", flat=True))
            list(Task.objects.select_for_update().filter(pk__in=task_ids).order_by("pk"))
            draft = RedistributionDraft.model_validate(values)
            plan = plan_redistribution(engagement, draft, request.user.pk)
            if plan.signature != values["signature"]:
                raise CapacityConflict("Jobs, saved labels, reviews, groups or quotas changed. Preview the allocation again before confirming")
            result = apply_redistribution(engagement, plan, values["operation_id"], request.user.pk)
            audit.record(request, "workflow", "jobs.redistributed", partner_id=engagement.partner_id,
                target=f"engagement #{engagement.pk}", detail={"operation_id": str(values["operation_id"]),
                    "job_ids": list(values["job_ids"]), "result": result})
        return Response(result)
    finally:
        database.release_dataset_version_lock(lock, engagement.dataset_id)
