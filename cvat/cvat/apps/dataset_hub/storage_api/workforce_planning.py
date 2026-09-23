"""Draft workforce configuration and deterministic, non-mutating allocation previews.

Configuration does not grant permissions or move native jobs. Activation belongs
to the transactional workflow service; previews must never be used as reservations.
"""

from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TeamDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    revision: int = Field(ge=0)
    manager_id: UUID
    reviewer_ids: list[UUID] = Field(min_length=1, max_length=200)
    annotator_ids: list[UUID] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def distinct_roles(self) -> Self:
        reviewers = set(self.reviewer_ids)
        annotators = set(self.annotator_ids)
        if len(reviewers) != len(self.reviewer_ids) or len(annotators) != len(self.annotator_ids):
            raise ValueError("Mỗi người chỉ được chọn một lần trong cùng vai trò")
        if reviewers & annotators or self.manager_id in annotators:
            raise ValueError("Annotator không được đồng thời là reviewer hoặc người phụ trách dataset")
        return self


class QuotaDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    revision: int = Field(ge=0)
    max_active_jobs: int = Field(ge=1, le=1000)
    max_rejections_per_unit: int = Field(ge=1, le=100)


class TeamPerson(BaseModel):
    id: UUID
    name: str
    cvat_id: int
    annotator_only: bool
    is_admin: bool


class PlanningSettings(BaseModel):
    team: TeamDraft | None
    quota: QuotaDraft | None
    people: list[TeamPerson]
    can_edit_quota: bool
    activation: Literal["draft"]
    active_max_jobs: int | None
    capacity_revision: int
    auto_allocation: bool
    allocation_error: str | None
    allocated_team_revision: int | None
    active_rejection_limit: int | None


class CapacityActivation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    quota_revision: int = Field(ge=1)
    capacity_revision: int = Field(ge=0)


class AllocationApply(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    team_revision: int = Field(ge=1)
    quota_revision: int = Field(ge=1)


class AllocationResult(BaseModel):
    assigned: int
    waiting: int


class WorkerLoad(BaseModel):
    user_id: UUID
    active_jobs: int = Field(ge=0)
    active_images: int = Field(ge=0)


class AllocationJob(BaseModel):
    id: int
    images: int = Field(ge=1)


class PlannedAssignment(BaseModel):
    job_id: int
    images: int
    assignee_id: UUID | None
    reason: Literal["balanced", "quota_full"]


class AllocationPreview(BaseModel):
    team_revision: int
    quota_revision: int
    items: list[PlannedAssignment]
    waiting: int
    activation: Literal["draft"]


def plan_assignments(
    jobs: list[AllocationJob], workers: list[WorkerLoad], max_active_jobs: int,
) -> list[PlannedAssignment]:
    return plan_eligible_assignments(jobs, workers, max_active_jobs, {}, {})


def plan_eligible_assignments(
    jobs: list[AllocationJob], workers: list[WorkerLoad], max_active_jobs: int,
    excluded_workers: dict[int, set[UUID]], image_limits: dict[UUID, int],
) -> list[PlannedAssignment]:
    """Balance whole jobs among workers below capacity and eligible for their files."""
    if max_active_jobs < 1:
        raise ValueError("max_active_jobs must be positive")
    if any(limit < 0 for limit in image_limits.values()):
        raise ValueError("Image quotas cannot be negative")
    if len({job.id for job in jobs}) != len(jobs):
        raise ValueError("Duplicate job IDs in allocation input")
    if len({worker.user_id for worker in workers}) != len(workers):
        raise ValueError("Duplicate worker IDs in allocation input")
    loads = {worker.user_id: (worker.active_jobs, worker.active_images) for worker in workers}
    result: list[PlannedAssignment] = []
    for job in sorted(jobs, key=lambda item: (-item.images, item.id)):
        eligible = [person for person, (count, images) in loads.items()
            if count < max_active_jobs and person not in excluded_workers.get(job.id, set())
            and (person not in image_limits or images + job.images <= image_limits[person])]
        person = min(eligible, key=lambda key: (loads[key][1], loads[key][0], str(key))) if eligible else None
        result.append(PlannedAssignment(job_id=job.id, images=job.images, assignee_id=person,
            reason="balanced" if person is not None else "quota_full"))
        if person is not None:
            count, images = loads[person]
            loads[person] = (count + 1, images + job.images)
    return result
