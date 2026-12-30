"""Enforce two-level review and per-job rejection quotas under the capacity lock.

Native job assignee always identifies the annotator. Reviewers share the dataset
review queue; reviewer approval is required before the manager completes a job.
"""

from typing import TYPE_CHECKING
from uuid import UUID

import psycopg
from django.contrib.auth import get_user_model
from django.db.models import F
from pydantic import BaseModel
from rest_framework.exceptions import PermissionDenied, ValidationError

from storage_api.db import workforce_planning as store
from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict
from cvat.apps.dataset_hub.workforce_metadata import metadata_connection

if TYPE_CHECKING:
    from cvat.apps.engine.models import Job, HubWorkforceLimit, HubDatasetEngagement


class ReviewTeam(BaseModel):
    dataset_id: UUID
    revision: int
    manager_id: int | None
    reviewers: list[int]
    annotators: list[int]
    rejection_limit: int | None
    partner: bool


def team_for_task(task_id: int) -> ReviewTeam | None:
    """Resolve active role grants without blocking saved-label reads for stale teams."""
    return teams_for_tasks([task_id]).get(task_id)


def teams_for_tasks(task_ids: list[int]) -> dict[int, ReviewTeam | None]:
    """Share a metadata connection and dataset lookup within one job page only."""
    from cvat.apps.engine.models import HubWorkforceLimit, HubDatasetEngagement

    if not task_ids:
        return {}
    limit = HubWorkforceLimit.objects.filter(pk=1).first()
    with metadata_connection() as db:
        rows = db.execute("""SELECT t.task_id, t.dataset_id, d.configuration FROM cvat_tasks t
            LEFT JOIN workforce_team_drafts d USING(dataset_id)
            WHERE t.task_id=ANY(%s) AND NOT t.archived""", (task_ids,)).fetchall()
        dataset_ids = {dataset_id for _, dataset_id, _ in rows}
        engagements = {entry.dataset_id: entry for entry in HubDatasetEngagement.objects.filter(
            dataset_id__in=dataset_ids, closed_at=None).select_related("partner")}
        drafts = {dataset_id: store.TeamDraft.model_validate(configuration)
            if dataset_id not in engagements and configuration is not None else None
            for _, dataset_id, configuration in rows}
        teams = {dataset_id: _team_for_dataset(db, dataset_id, limit, engagements.get(dataset_id), draft)
            for dataset_id, draft in drafts.items()}
    return {task_id: teams[dataset_id] for task_id, dataset_id, _ in rows}


def teams_for_jobs(jobs: list["Job"]) -> dict[int, ReviewTeam | None]:
    from cvat.apps.dataset_hub.partner_groups import group_reviewer_map
    teams = teams_for_tasks(list({job.segment.task_id for job in jobs}))
    groups = group_reviewer_map({job.hub_group_id for job in jobs if job.hub_group_id is not None})
    return {job.pk: teams[job.segment.task_id].model_copy(update={"reviewers": [person for person in groups[job.hub_group_id]
            if person in teams[job.segment.task_id].reviewers]})
        if job.hub_group_id is not None and teams.get(job.segment.task_id) is not None
        else teams.get(job.segment.task_id) for job in jobs}


def team_for_job(job: "Job") -> ReviewTeam | None:
    return teams_for_jobs([job]).get(job.pk)

def _team_for_dataset(db: psycopg.Connection, dataset_id: UUID, limit: "HubWorkforceLimit | None",
    engagement: "HubDatasetEngagement | None", team: store.TeamDraft | None) -> ReviewTeam | None:
    if engagement:
        active = [entry[0] for entry in db.execute("SELECT cvat_user_id FROM users WHERE disabled_at IS NULL AND cvat_user_id IS NOT NULL").fetchall()]
        members = engagement.partner.hubpartnermember_set.filter(user__is_active=True, user_id__in=active)
        return ReviewTeam(dataset_id=dataset_id, revision=engagement.pk, manager_id=engagement.created_by,
            reviewers=list(members.filter(reviewer=True).values_list("user_id", flat=True)),
            annotators=list(members.values_list("user_id", flat=True)), rejection_limit=engagement.max_rejections,
            partner=True)
    if team is None:
        return None
    people = {person.id: person.cvat_id for person in store.people(db)}
    active = set(get_user_model().objects.filter(pk__in=people.values(), is_active=True).values_list("pk", flat=True))
    people = {person: native_id for person, native_id in people.items() if native_id in active}
    return ReviewTeam(dataset_id=dataset_id, revision=team.revision, manager_id=people.get(team.manager_id),
        reviewers=[people[person] for person in team.reviewer_ids if person in people],
        annotators=[people[person] for person in team.annotator_ids if person in people], rejection_limit=limit.max_rejections_per_unit if limit else None,
        partner=False)


def can_review(team: ReviewTeam, job: "Job", actor: int) -> bool:
    from cvat.apps.iam.dataset_hub_permissions import is_hub_admin
    from django.contrib.auth import get_user_model
    administrator = is_hub_admin(actor) or get_user_model().objects.filter(pk=actor, is_superuser=True).exists()
    return review_stage_allowed(team, job, actor, administrator, acceptance_member(team, job, actor, administrator))


def acceptance_member(team: ReviewTeam, job: "Job", actor: int, administrator: bool) -> bool:
    """A dataset editor in the acceptance pool decides acceptance jobs like an administrator."""
    if administrator or job.stage != "acceptance":
        return False
    from cvat.apps.dataset_hub.acceptance_desk import is_acceptance_member
    return is_acceptance_member(team.dataset_id, actor)


def review_stage_allowed(team: ReviewTeam, job: "Job", actor: int, administrator: bool, acceptor: bool = False) -> bool:
    if job.stage == "validation":
        return actor in team.reviewers or administrator
    if job.stage == "acceptance":
        return administrator or acceptor
    return False


def validate_rejected_frames(job: "Job", frames: list[int]) -> None:
    from cvat.apps.dataset_hub.job_frames import relative_frames
    if not frames or len(set(frames)) != len(frames) or not set(frames).issubset(set(relative_frames(job))):
        raise ValidationError("Rejected frames must be distinct frames belonging to this job")


def rejection_key(job: "Job") -> str:
    return f"job:{job.pk}"


def record_rejection(job: "Job", team: ReviewTeam, annotator_id: int) -> int:
    from cvat.apps.engine.models import HubRejectionCount

    counter, created = HubRejectionCount.objects.get_or_create(dataset_id=team.dataset_id,
        annotator_id=annotator_id, unit_key=rejection_key(job), defaults={"count": 1})
    if created:
        return 1
    HubRejectionCount.objects.filter(pk=counter.pk).update(count=F("count") + 1)
    counter.refresh_from_db(fields=["count"])
    return counter.count


def eligible_annotators(job: "Job", team: ReviewTeam) -> list[int]:
    from cvat.apps.engine.models import HubRejectionCount

    if team.rejection_limit is None:
        return list(get_user_model().objects.filter(pk__in=team.annotators, is_active=True).values_list("pk", flat=True))
    from cvat.apps.engine.models import HubEngagementQuota
    overrides = dict(HubEngagementQuota.objects.filter(engagement__dataset_id=team.dataset_id,
        engagement__closed_at=None).values_list("user_id", "max_rejections"))
    blocked = {row.annotator_id for row in HubRejectionCount.objects.filter(dataset_id=team.dataset_id,
        unit_key=rejection_key(job)) if row.count >= overrides.get(row.annotator_id, team.rejection_limit)}
    return list(get_user_model().objects.filter(pk__in=set(team.annotators) - blocked, is_active=True).values_list("pk", flat=True))


def transition(job: "Job", values: dict[str, object], actor: int | None) -> dict[str, object]:
    from cvat.apps.engine.models import HubJobReview

    team = team_for_job(job)
    if job.hub_retired:
        raise CapacityConflict("This job was redistributed. Open its replacement jobs from the partner portal")
    if team is None:
        return values
    updated = dict(values)
    frames = updated.pop("hub_rejected_frames", None)
    stage = str(updated.get("stage", job.stage))
    state = str(updated.get("state", "new" if stage != job.stage else job.state))
    target = (stage, state)
    previous = (job.stage, job.state)
    from cvat.apps.engine.models import HubDatasetEngagement
    if (target != previous or updated.get("assignee", job.assignee_id) != job.assignee_id) and HubDatasetEngagement.objects.filter(
            dataset_id=team.dataset_id, closed_at=None, released_version__isnull=False).exists():
        raise CapacityConflict("This engagement has been published. Close it and create a new engagement before changing accepted jobs")
    if target == previous:
        if frames is not None:
            raise CapacityConflict("This rejection has already been applied; refresh the job")
        if ("assignee" in updated and updated["assignee"] != job.assignee_id
                and job.assignee_id is not None and job.stage != "annotation"):
            raise CapacityConflict("Return the job for correction before changing its annotator")
        if "assignee" in updated and updated["assignee"] is not None:
            if updated["assignee"] not in team.annotators:
                raise ValidationError("Assignee must belong to the dataset annotator team")
            if updated["assignee"] not in eligible_annotators(job, team):
                raise CapacityConflict("This annotator has reached the rejection limit for this job")
        if "assignee" in updated and updated["assignee"] is not None:
            from cvat.apps.dataset_hub.partner_groups import annotator_group, require_job_manager, require_target_manager
            from cvat.apps.engine.models import HubDatasetEngagement
            engagement = HubDatasetEngagement.objects.filter(dataset_id=team.dataset_id, closed_at=None).first()
            if engagement is not None:
                if actor is not None:
                    require_job_manager(job, actor)
                    require_target_manager(engagement.partner_id, updated["assignee"], actor)
                updated["hub_group_id"] = annotator_group(engagement.partner_id, updated["assignee"])
            from cvat.apps.dataset_hub.partner_views import enforce_partner_capacity
            enforce_partner_capacity(team.dataset_id, job, updated["assignee"])
        return updated
    if actor is None:
        raise PermissionDenied("An authenticated actor is required to change the review workflow")
    if "assignee" in updated and updated["assignee"] != job.assignee_id:
        raise ValidationError("Change the assignee separately from a review transition")
    if job.stage == "acceptance":
        from cvat.apps.dataset_hub.acceptance_desk import require_acceptance_holder
        require_acceptance_holder(job, actor)
    if state == "rejected":
        if not can_review(team, job, actor) or job.assignee_id is None:
            raise PermissionDenied("Only the reviewer or acceptance manager for the current stage may reject this job")
        from cvat.apps.dataset_hub.job_frames import relative_frames
        selected = list(relative_frames(job)) if frames is None else frames
        if not isinstance(selected, list) or any(type(frame) is not int for frame in selected):
            raise ValidationError("hub_rejected_frames must be a list of frame numbers")
        validate_rejected_frames(job, selected)
        from cvat.apps.engine.models import HubFrameReview
        from cvat.apps.dataset_hub.frame_review import annotation_fingerprints
        fingerprints = annotation_fingerprints(job)
        decisions = {row.frame: row for row in HubFrameReview.objects.filter(job=job)
            if fingerprints.get(row.frame) == row.fingerprint}
        reviewed = {frame for frame, row in decisions.items() if row.decision == "rejected"}
        if set(fingerprints) != set(decisions):
            raise CapacityConflict("Review every image before finishing this review round")
        if not set(selected).issubset(reviewed):
            raise CapacityConflict("Record a rejection reason for each image before returning the job")
        record_rejection(job, team, job.assignee_id)
        HubJobReview.objects.filter(job=job).delete()
        assignee = job.assignee_id if job.assignee_id in eligible_annotators(job, team) else None
        return {**updated, "stage": "annotation", "state": "rejected", "assignee": assignee}
    if frames is not None:
        raise ValidationError("Rejected frames are only accepted with state=rejected")
    if job.stage == "annotation" and target == ("validation", "new"):
        if actor != job.assignee_id or job.assignee_id not in team.annotators:
            raise PermissionDenied("Only the assigned annotator may submit this job")
        HubJobReview.objects.filter(job=job).delete()
        from cvat.apps.dataset_hub.frame_review import reopen_job_return
        reopen_job_return(job, actor)
    elif job.stage == "validation" and target == ("acceptance", "new"):
        if not can_review(team, job, actor):
            raise PermissionDenied("Only a dataset reviewer may send this job for acceptance")
        from cvat.apps.dataset_hub.frame_review import require_complete_review
        require_complete_review(job)
        HubJobReview.objects.update_or_create(job=job, defaults={"reviewed_by": actor})
        from cvat.apps.dataset_hub.acceptance_desk import route_to_reviewer
        route_to_reviewer(job, team.dataset_id, actor)
    elif job.stage == "acceptance" and target == ("acceptance", "completed"):
        if not can_review(team, job, actor):
            raise PermissionDenied("Only the dataset manager may complete acceptance")
        from cvat.apps.dataset_hub.frame_review import require_acceptable_review
        require_acceptable_review(job)
        from cvat.apps.engine.models import HubDatasetEngagement
        HubDatasetEngagement.objects.filter(dataset_id=team.dataset_id, closed_at=None).update(accepted_by=actor)
        from cvat.apps.dataset_hub.sprint_lock import handed_over
        if not HubJobReview.objects.filter(job=job).exists() and not handed_over(job):
            raise CapacityConflict("Reviewer approval is missing or its reviewer left the team; return this job for review first")
    elif job.stage == "acceptance" and target == ("validation", "new"):
        if not can_review(team, job, actor):
            raise PermissionDenied("Only a Hub administrator may request another review")
        from cvat.apps.dataset_hub.frame_review import ANOTHER_REVIEW, drop_decisions
        from cvat.apps.dataset_hub.job_frames import relative_frames
        # The caller moves the job: moving it here would hide the change from the partner's notification.
        drop_decisions(job, relative_frames(job), actor, ANOTHER_REVIEW)
        # A returned job is partner work again: the next acceptance needs the partner's approvals.
        from cvat.apps.engine.models import HubJobHandover
        HubJobHandover.objects.filter(job=job).delete()
    elif stage == job.stage and stage in {"validation", "acceptance"} and state in {"new", "in progress"}:
        if not can_review(team, job, actor) or job.state == "completed":
            raise PermissionDenied("Only the reviewer for this stage may change review progress")
    elif job.stage == "annotation" and stage == "annotation" and state in {"new", "in progress"}:
        if actor not in team.reviewers and (actor != job.assignee_id or actor not in team.annotators):
            raise PermissionDenied("Only the assigned annotator or a dataset reviewer may change annotation progress")
    else:
        raise CapacityConflict("Required workflow: annotation → validation/new → acceptance/new → acceptance/completed. Reject to return for corrections.")
    return updated


def review_task_ids(actor: int) -> list[int]:
    from cvat.apps.engine.models import HubDatasetEngagement
    active_datasets = list(HubDatasetEngagement.objects.filter(closed_at=None).values_list("dataset_id", flat=True))

    with metadata_connection() as db:
        if not db.execute("SELECT 1 FROM users WHERE cvat_user_id=%s AND disabled_at IS NULL", (actor,)).fetchone():
            return []
        rows = db.execute("""SELECT t.task_id FROM cvat_tasks t
            JOIN workforce_team_drafts w USING(dataset_id)
            JOIN datasets d USING(dataset_id)
            JOIN users u ON u.cvat_user_id=%s AND u.disabled_at IS NULL
            WHERE NOT t.archived AND t.ready AND d.working_revert_version IS NULL
            AND NOT (t.dataset_id=ANY(%s))
            AND (w.configuration->>'manager_id'=u.user_id::text
                OR w.configuration->'reviewer_ids' ? u.user_id::text)""", (actor, active_datasets)).fetchall()
        from cvat.apps.engine.models import HubDatasetEngagement
        datasets = list(HubDatasetEngagement.objects.filter(closed_at=None,
            partner__hubpartnermember__user_id=actor, partner__hubpartnermember__reviewer=True).values_list("dataset_id", flat=True))
        partner_rows = db.execute("SELECT t.task_id FROM cvat_tasks t JOIN datasets d USING(dataset_id) WHERE t.dataset_id=ANY(%s) AND NOT t.archived AND t.ready AND d.working_revert_version IS NULL", (datasets,)).fetchall()
    from cvat.apps.dataset_hub.partner_groups import scoped_review_jobs
    from cvat.apps.engine.models import Job
    partner_tasks = list(scoped_review_jobs(Job.objects.filter(type="annotation", hub_retired=False,
        segment__task_id__in=[row[0] for row in partner_rows]), actor).values_list("segment__task_id", flat=True))
    return sorted({row[0] for row in rows} | set(partner_tasks))



def review_job_ids(actor: int) -> list[int]:
    from cvat.apps.dataset_hub.partner_groups import scoped_review_jobs
    from cvat.apps.engine.models import Job
    jobs = Job.objects.filter(type="annotation", hub_retired=False, segment__task_id__in=review_task_ids(actor))
    return list(scoped_review_jobs(jobs, actor).values_list("pk", flat=True))

def sync_project_managers() -> None:
    from cvat.apps.engine.models import HubWorkforceLimit, Project
    from django.utils import timezone

    if not HubWorkforceLimit.objects.filter(pk=1, max_rejections_per_unit__isnull=False).exists():
        return
    with metadata_connection() as db:
        rows = db.execute("""SELECT p.project_id,u.cvat_user_id FROM cvat_projects p
            JOIN workforce_team_drafts w USING(dataset_id)
            JOIN users u ON u.user_id::text=w.configuration->>'manager_id'
            WHERE u.disabled_at IS NULL AND u.cvat_user_id IS NOT NULL""").fetchall()
    for project_id, manager_id in rows:
        Project.objects.filter(pk=project_id).exclude(assignee_id=manager_id).update(
            assignee_id=manager_id, assignee_updated_date=timezone.now())


def rejection_exclusions(jobs: list["Job"]) -> dict[int, set[int]]:
    if not jobs:
        return {}
    team = team_for_task(jobs[0].segment.task_id)
    if team is None or team.rejection_limit is None:
        return {}
    return {job.pk: set(team.annotators) - set(eligible_annotators(job, team)) for job in jobs}
