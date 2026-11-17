"""Dataset-scoped previews, active capacity and serialized native job allocation."""

from uuid import UUID

from django.contrib.auth import get_user_model
from django.db.models import Count
from fastapi import APIRouter, HTTPException, Request
from storage_api.native_database import NativeDatabaseRoute
from rest_framework.exceptions import APIException

from cvat.apps.dataset_hub.workforce_capacity import active_annotation_jobs, capacity_transaction, image_capacities

from storage_api.db import workforce_planning as store
from storage_api.deps import context, current_user
from storage_api.errors import ConflictError
from storage_api.routers.workforce import access, candidates, dataset_jobs, require_hub_admin
from storage_api.workforce_planning import (
    AllocationJob, AllocationPreview, PlanningSettings, QuotaDraft, TeamDraft,
    WorkerLoad, plan_eligible_assignments, CapacityActivation, AllocationApply, AllocationResult,
)

router = APIRouter(route_class=NativeDatabaseRoute, prefix="/v1/datasets/{dataset_id}/workforce/planning")


def require_manager(dataset_id: UUID, request: Request) -> None:
    from cvat.apps.engine.models import HubDatasetEngagement
    if HubDatasetEngagement.objects.filter(dataset_id=dataset_id, closed_at=None).exists():
        raise HTTPException(409, "Dataset is managed by a partner engagement. Configure its team and quota in the reviewer workspace.")
    manager, _ = access(dataset_id, request)
    if not manager:
        raise HTTPException(403, "Only the dataset owner or a Hub admin can configure workforce")


@router.get("", response_model=PlanningSettings)
def settings(dataset_id: UUID, request: Request) -> PlanningSettings:
    from cvat.apps.engine.models import HubAllocation, HubWorkforceLimit

    require_manager(dataset_id, request)
    limit = HubWorkforceLimit.objects.filter(pk=1).first()
    allocation = HubAllocation.objects.filter(pk=dataset_id).first()
    with context(request).database.comparison_connection() as connection:
        return PlanningSettings(team=store.team(connection, dataset_id), quota=store.quota(connection),
            people=store.people(connection), can_edit_quota=current_user(request).is_admin, activation="draft",
            active_max_jobs=limit.max_active_jobs if limit else None, capacity_revision=limit.revision if limit else 0,
            auto_allocation=allocation is not None, allocation_error=allocation.error if allocation else None,
            allocated_team_revision=allocation.team_revision if allocation else None,
            active_rejection_limit=limit.max_rejections_per_unit if limit else None)


@router.put("/team", response_model=TeamDraft)
def save_team(dataset_id: UUID, body: TeamDraft, request: Request) -> TeamDraft:
    from cvat.apps.engine.models import HubAllocation, HubWorkforceLimit

    require_manager(dataset_id, request)
    try:
        with capacity_transaction(), context(request).database.comparison_connection() as connection:
            previous = store.team(connection, dataset_id)
            removed = set(previous.annotator_ids) - set(body.annotator_ids) if previous else set()
            if removed:
                rows = connection.execute(
                    "SELECT cvat_user_id FROM users WHERE user_id=ANY(%s) AND cvat_user_id IS NOT NULL",
                    (list(removed),),
                ).fetchall()
                removed_cvat_ids = [row[0] for row in rows]
                assigned = dataset_jobs(dataset_id, request).filter(assignee_id__in=removed_cvat_ids)
                active = assigned.exclude(stage="acceptance", state="completed")
                started = active.exclude(stage="annotation", state="new", hub_started_at=None)
                job_ids = list(started.order_by("id").values_list("id", flat=True)[:21])
                if job_ids:
                    shown = ", ".join(f"#{job_id}" for job_id in job_ids[:20])
                    suffix = ", ..." if len(job_ids) > 20 else ""
                    raise HTTPException(409, f"Chuyển giao job đã bắt đầu ({shown}{suffix}) trong tab Công việc trước khi bỏ annotator khỏi đội. Nếu cần người nhận mới, thêm người đó vào đội và lưu trước.")
                if active.exists() and not HubWorkforceLimit.objects.exists():
                    raise HTTPException(409, "Áp dụng quota và phân công tự động trước khi bỏ annotator đang giữ job chưa bắt đầu.")
            saved = store.save_team(connection, dataset_id, body, current_user(request).user_id)
            if previous is not None and set(saved.annotator_ids) != set(previous.annotator_ids) and HubWorkforceLimit.objects.exists():
                people = {person.id: person.cvat_id for person in store.people(connection)}
                HubAllocation.objects.get_or_create(dataset_id=dataset_id, defaults={
                    "team_revision": previous.revision,
                    "annotator_ids": [people[person] for person in previous.annotator_ids if person in people], "error": ""})
            return saved
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@router.put("/quota", response_model=QuotaDraft)
def save_quota(dataset_id: UUID, body: QuotaDraft, request: Request) -> QuotaDraft:
    require_manager(dataset_id, request)
    require_hub_admin(request)
    try:
        with capacity_transaction(), context(request).database.comparison_connection() as connection:
            return store.save_quota(connection, body, current_user(request).user_id)
    except ConflictError as error:
        raise HTTPException(409, str(error)) from error


@router.get("/preview", response_model=AllocationPreview)
def preview(dataset_id: UUID, request: Request) -> AllocationPreview:
    from cvat.apps.engine.models import Job

    require_manager(dataset_id, request)
    storage = context(request)
    with storage.database.comparison_connection() as connection:
        team = store.team(connection, dataset_id)
        quota = store.quota(connection)
        people = {person.id: person for person in store.people(connection)}
    if team is None or quota is None:
        raise HTTPException(409, "Save the dataset team and global quota before previewing allocation")
    members = {team.manager_id, *team.reviewer_ids, *team.annotator_ids}
    if any(person not in people for person in members):
        raise HTTPException(409, "A configured member is no longer active. Update the team before allocating.")
    native_ids = {people[person].cvat_id for person in members}
    if get_user_model().objects.filter(pk__in=native_ids, is_active=True).count() != len(native_ids):
        raise HTTPException(409, "A configured CVAT account is inactive. Update the team before allocating.")
    eligible = {person.id for person in candidates(dataset_id, request)}
    if any(people[person].cvat_id not in eligible for person in team.annotator_ids):
        raise HTTPException(409, "A selected annotator is not eligible for this dataset. Choose an Annotator account or grant the Hub user editor access first.")
    ready_ids = [row.task_id for row in storage.database.cvat_tasks(dataset_id) if row.ready]
    pending = list(dataset_jobs(dataset_id, request).filter(active_annotation_jobs(), stage="annotation",
        assignee_id=None, segment__task_id__in=ready_ids)
        .select_related("segment__task__data").order_by("id")[:1001])
    if len(pending) > 1000:
        raise HTTPException(422, "Allocation is limited to 1000 unassigned jobs per dataset operation")
    jobs = [AllocationJob(id=job.pk, images=job.segment.frame_count) for job in pending]
    active = Job.objects.filter(active_annotation_jobs(), segment__task_id__in=storage.database.all_cvat_task_ids(),
        type="annotation", assignee_id__in=[people[person].cvat_id for person in team.annotator_ids]
        ).select_related("segment__task__data")
    loads = {person: (0, 0) for person in team.annotator_ids}
    owners = {people[person].cvat_id: person for person in team.annotator_ids}
    for job in active.iterator(chunk_size=500):
        person = owners[job.assignee_id]
        count, images = loads[person]
        loads[person] = (count + 1, images + job.segment.frame_count)
    from cvat.apps.dataset_hub.workforce_review import rejection_exclusions
    exclusions = rejection_exclusions(pending)
    image_limits = image_capacities(list(owners))
    planned = plan_eligible_assignments(jobs, [WorkerLoad(user_id=person, active_jobs=count, active_images=images)
        for person, (count, images) in loads.items()], quota.max_active_jobs,
        {job: {owners[person] for person in excluded if person in owners} for job, excluded in exclusions.items()},
        {owners[person]: value for person, value in image_limits.items()})
    return AllocationPreview(team_revision=team.revision, quota_revision=quota.revision, items=planned,
        waiting=sum(item.assignee_id is None for item in planned), activation="draft")


@router.post("/capacity", response_model=PlanningSettings)
def activate_capacity(dataset_id: UUID, body: CapacityActivation, request: Request) -> PlanningSettings:
    require_manager(dataset_id, request)
    require_hub_admin(request)
    apply_saved_capacity(body, request)
    return settings(dataset_id, request)


def apply_saved_capacity(body: CapacityActivation, request: Request) -> None:
    from cvat.apps.engine.models import HubWorkforceLimit, Job

    with capacity_transaction():
        with context(request).database.comparison_connection() as connection:
            quota = store.quota(connection)
        limit = HubWorkforceLimit.objects.filter(pk=1).first()
        if quota is None or quota.revision != body.quota_revision or (limit.revision if limit else 0) != body.capacity_revision:
            raise HTTPException(409, "Quota changed. Reload its saved configuration before applying capacity.")
        overloaded = list(Job.objects.filter(active_annotation_jobs(), type="annotation", assignee_id__isnull=False,
            segment__task_id__in=context(request).database.all_cvat_task_ids()).values("assignee_id")
            .annotate(active=Count("id")).filter(active__gt=quota.max_active_jobs).order_by("assignee_id")[:20])
        if overloaded:
            raise HTTPException(409, f"Cannot lower capacity below existing assignments: {overloaded}. Reassign these jobs first.")
        HubWorkforceLimit.objects.update_or_create(pk=1, defaults={"max_active_jobs": quota.max_active_jobs,
            "max_rejections_per_unit": quota.max_rejections_per_unit,
            "revision": body.capacity_revision + 1})
        from cvat.apps.dataset_hub.workforce_review import sync_project_managers
        sync_project_managers()
    context(request).database.record_audit(current_user(request).user_id, "workforce.capacity_applied", None,
        {"max_active_jobs": quota.max_active_jobs, "capacity_revision": body.capacity_revision + 1})


@router.post("/assign", response_model=AllocationResult)
def apply_allocation(dataset_id: UUID, body: AllocationApply, request: Request) -> AllocationResult:
    from cvat.apps.engine.models import HubAllocation, HubWorkforceLimit
    from cvat.apps.engine.serializers import JobWriteSerializer

    require_manager(dataset_id, request)
    database = context(request).database
    lock = database.try_acquire_dataset_version_lock(dataset_id)
    if lock is None:
        raise HTTPException(409, "Dataset is being updated or versioned. Retry allocation after that operation finishes.")
    try:
        if database.working_state(dataset_id).reverting_to is not None:
            raise HTTPException(409, "Finish the pending dataset update or revert before allocating jobs.")
        with capacity_transaction():
            plan = preview(dataset_id, request)
            if (plan.team_revision, plan.quota_revision) != (body.team_revision, body.quota_revision):
                raise HTTPException(409, "Team or quota changed. Reload before allocating jobs.")
            with database.comparison_connection() as connection:
                quota = store.quota(connection)
                people = {person.id: person.cvat_id for person in store.people(connection)}
                team = store.team(connection, dataset_id)
            limit = HubWorkforceLimit.objects.filter(pk=1).first()
            if limit is None or quota is None or limit.max_active_jobs != quota.max_active_jobs:
                raise HTTPException(409, "A Hub admin must apply the saved active-job capacity before allocating.")
            jobs = {job.pk: job for job in dataset_jobs(dataset_id, request).select_related("segment__task__data")
                .filter(pk__in=[item.job_id for item in plan.items])}
            for item in plan.items:
                if item.assignee_id is None:
                    continue
                serializer = JobWriteSerializer(jobs[item.job_id], data={"assignee": people[item.assignee_id]}, partial=True)
                serializer.is_valid(raise_exception=True)
                serializer.save()
            result = AllocationResult(assigned=len(plan.items) - plan.waiting, waiting=plan.waiting)
            HubAllocation.objects.get_or_create(dataset_id=dataset_id, defaults={
                "team_revision": team.revision,
                "annotator_ids": [people[person] for person in team.annotator_ids], "error": ""})
        database.record_audit(current_user(request).user_id, "workforce.allocated", dataset_id,
            {"assigned": result.assigned, "waiting": result.waiting, "team_revision": body.team_revision})
        return result
    except APIException as error:
        raise HTTPException(error.status_code, str(error.detail)) from error
    finally:
        database.release_dataset_version_lock(lock, dataset_id)
