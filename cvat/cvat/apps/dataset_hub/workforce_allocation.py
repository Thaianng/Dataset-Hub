"""Drain enabled queues and rebalance untouched jobs when the team gains people.

A persisted native cursor makes team changes replayable after either database or
web process restarts. The global capacity lock is shared with native job PATCH
and opening annotation workspaces. Whole documents remain indivisible.
"""

from typing import TYPE_CHECKING
from uuid import UUID

from django.contrib.auth import get_user_model
from pydantic import TypeAdapter

from cvat.apps.dataset_hub.workforce_capacity import active_annotation_jobs, capacity_transaction, image_capacities
from storage_api.db import workforce_planning as store
from storage_api.errors import ConflictError
from storage_api.workforce_planning import AllocationJob, AllocationResult, WorkerLoad, plan_eligible_assignments

if TYPE_CHECKING:
    from storage_api.database import DatabaseConnector


def allocate_pending(database: "DatabaseConnector", dataset_id: UUID) -> AllocationResult:
    from cvat.apps.engine.models import HubAllocation, HubWorkforceLimit, Job
    from cvat.apps.engine.serializers import JobWriteSerializer

    lock = database.try_acquire_dataset_version_lock(dataset_id)
    if lock is None:
        raise ConflictError("Allocation waits for the dataset update or version operation to finish")
    try:
        if database.cvat_assignment_deletion(dataset_id) is not None:
            raise ConflictError("Assignment deletion is pending; finish it before allocating jobs")
        if database.working_state(dataset_id).reverting_to is not None:
            raise ConflictError("Allocation waits for the pending dataset update or revert to finish")
        with capacity_transaction():
            cursor = HubAllocation.objects.get(pk=dataset_id)
            limit = HubWorkforceLimit.objects.filter(pk=1).first()
            if limit is None:
                raise ConflictError("A Hub admin must activate the global job capacity")
            with database.comparison_connection() as connection:
                team = store.team(connection, dataset_id)
                people = {person.id: person for person in store.people(connection)}
            if team is None:
                raise ConflictError("Save a dataset team before enabling automatic allocation")
            if any(person not in people for person in team.annotator_ids):
                raise ConflictError("An annotator is inactive; update the dataset team")
            members = database.list_dataset_members(dataset_id)
            owner = database.dataset_access(dataset_id)["owner_id"]
            editors = {owner, *(member["user_id"] for member in members if member["role"] == "editor")}
            if any(not people[person].annotator_only and not people[person].is_admin
                   and person not in editors for person in team.annotator_ids):
                raise ConflictError("Selected Hub annotators need editor access to this dataset")
            native = {person: people[person].cvat_id for person in team.annotator_ids}
            if get_user_model().objects.filter(pk__in=native.values(), is_active=True).count() != len(native):
                raise ConflictError("A CVAT annotator account is inactive; update the dataset team")
            previous = TypeAdapter(list[int]).validate_python(cursor.annotator_ids)
            added = set(native.values()) - set(previous)
            removed = set(previous) - set(native.values())
            if removed:
                all_task_ids = [row.task_id for row in database.cvat_tasks(dataset_id)]
                former_jobs = Job.objects.filter(type="annotation", segment__task_id__in=all_task_ids,
                    assignee_id__in=removed).exclude(stage="acceptance", state="completed")
                started = former_jobs.exclude(stage="annotation", state="new", hub_started_at=None)
                if started.exists():
                    ids = list(started.order_by("id").values_list("id", flat=True)[:20])
                    raise ConflictError(f"Transfer started jobs {ids} before removing their annotator from the dataset team")
                for job in former_jobs.filter(stage="annotation", state="new", hub_started_at=None).order_by("id")[:1000]:
                    serializer = JobWriteSerializer(job, data={"assignee": None}, partial=True)
                    serializer.is_valid(raise_exception=True)
                    serializer.save()
                more_former_jobs = former_jobs.exists()
            else:
                more_former_jobs = False
            task_ids = [row.task_id for row in database.cvat_tasks(dataset_id) if row.ready]
            dataset_jobs = Job.objects.filter(type="annotation", segment__task_id__in=task_ids)
            from cvat.apps.dataset_hub.workforce_review import team_for_task, replacement, rejection_exclusions
            repaired = 0
            for job in dataset_jobs.filter(stage="annotation", state="rejected", assignee_id=None).select_related("segment__task__data")[:1000]:
                review_team = team_for_task(job.segment.task_id)
                if review_team is None:
                    continue
                person = replacement(job, review_team)
                if person is not None:
                    serializer = JobWriteSerializer(job, data={"assignee": person}, partial=True)
                    serializer.is_valid(raise_exception=True)
                    serializer.save()
                    repaired += 1
            pending = dataset_jobs.filter(stage="annotation", state="new", assignee_id=None)
            if added:
                pending = pending | dataset_jobs.filter(stage="annotation", state="new", hub_started_at=None,
                    assignee_id__in=[*previous, *native.values()])
            jobs = list(pending.select_related("segment__task__data").order_by("id")[:1000])
            from cvat.apps.dataset_hub.workforce_transfer import balance_new_people
            if not jobs:
                repaired += balance_new_people(database, dataset_id, added, task_ids)
                if not more_former_jobs:
                    cursor.annotator_ids = list(native.values())
                    cursor.team_revision = team.revision
                cursor.error = ""
                cursor.save(update_fields=["annotator_ids", "team_revision", "error"] if not more_former_jobs else ["error"])
                return AllocationResult(assigned=repaired, waiting=dataset_jobs.filter(assignee_id=None, state="rejected").count())
            selected = [job.pk for job in jobs]
            active = Job.objects.filter(active_annotation_jobs(), type="annotation",
                segment__task_id__in=database.all_cvat_task_ids(), assignee_id__in=native.values()
                ).exclude(pk__in=selected).select_related("segment__task__data")
            loads = {person: (0, 0) for person in native}
            owners = {native_id: person for person, native_id in native.items()}
            for job in active.iterator(chunk_size=500):
                person = owners[job.assignee_id]
                count, images = loads[person]
                loads[person] = (count + 1, images + job.segment.frame_count)
            exclusions = rejection_exclusions(jobs)
            image_limits = image_capacities(list(native.values()))
            plan = plan_eligible_assignments([AllocationJob(id=job.pk, images=job.segment.frame_count) for job in jobs],
                [WorkerLoad(user_id=person, active_jobs=count, active_images=images)
                    for person, (count, images) in loads.items()], limit.max_active_jobs,
                {job: {owners[person] for person in excluded if person in owners} for job, excluded in exclusions.items()},
                {owners[person]: value for person, value in image_limits.items()})
            assignments = {item.job_id: native[item.assignee_id] if item.assignee_id else None for item in plan}
            changed = [job for job in jobs if job.assignee_id != assignments[job.pk]]
            # Release only movable reservations before assigning, avoiding transient quota overflow.
            for job in changed:
                if job.assignee_id is not None:
                    serializer = JobWriteSerializer(job, data={"assignee": None}, partial=True)
                    serializer.is_valid(raise_exception=True)
                    serializer.save()
            for job in changed:
                if assignments[job.pk] is not None:
                    serializer = JobWriteSerializer(job, data={"assignee": assignments[job.pk]}, partial=True)
                    serializer.is_valid(raise_exception=True)
                    serializer.save()
            repaired += balance_new_people(database, dataset_id, added, task_ids)
            if not more_former_jobs:
                cursor.annotator_ids = list(native.values())
                cursor.team_revision = team.revision
            cursor.error = ""
            cursor.save(update_fields=["annotator_ids", "team_revision", "error"] if not more_former_jobs else ["error"])
            return AllocationResult(assigned=repaired + sum(assignments[job.pk] is not None for job in changed),
                waiting=sum(item.assignee_id is None for item in plan) + dataset_jobs.filter(assignee_id=None, state="rejected").count())
    finally:
        database.release_dataset_version_lock(lock, dataset_id)
