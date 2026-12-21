"""Create work notifications in the same transaction as the job or issue event."""

from django.contrib.auth import get_user_model
from cvat.apps.dataset_hub.workforce_metadata import metadata_connection
from cvat.apps.dataset_hub.workforce_review import team_for_job
from cvat.apps.engine.models import HubAcceptanceAssignment, HubWorkNotification, Issue, Job


def notify_people(job: Job, actor: int, recipients: set[int], kind: str,
    frame: int | None, issue: Issue | None, message: str) -> None:
    people = get_user_model().objects.filter(pk__in=recipients - {actor}, is_active=True).values_list("pk", flat=True)
    HubWorkNotification.objects.bulk_create([HubWorkNotification(job=job, actor_id=actor, recipient_id=person,
        kind=kind, frame=frame, issue=issue, message=message[:500]) for person in people])


def hub_administrators() -> set[int]:
    """CVAT ids of enabled Hub administrators; annotator accounts never administer."""
    with metadata_connection() as db:
        return {row[0] for row in db.execute("""SELECT cvat_user_id FROM users WHERE is_admin AND NOT is_annotator
            AND disabled_at IS NULL AND cvat_user_id IS NOT NULL""").fetchall()}


def notify_issue(issue: Issue, actor: int, kind: str, message: str) -> None:
    job = issue.job
    team = team_for_job(job)
    if team is None:
        return
    recipients = {person for person in [*team.reviewers, job.assignee_id, issue.owner_id, issue.assignee_id]
        if person is not None and person in {*team.reviewers, *team.annotators}}
    from cvat.apps.dataset_hub.acceptance_desk import awaits_acceptance
    if awaits_acceptance(job):
        # A note for whoever accepts the job: the partner cannot act on it until the job is returned.
        holder = HubAcceptanceAssignment.objects.filter(job=job).values_list("reviewer_id", flat=True).first()
        recipients = {person for person in (holder, issue.owner_id) if person is not None}
    event_kind = HubWorkNotification.Kind.HELP_REQUESTED if (
        kind == HubWorkNotification.Kind.ISSUE_OPENED and actor == job.assignee_id and actor not in team.reviewers) else kind
    # Hub administrators follow new issues and help requests, not every later comment or status change.
    if kind == HubWorkNotification.Kind.ISSUE_OPENED:
        recipients |= hub_administrators()
    notify_people(job, actor, recipients, event_kind, issue.frame, issue, message)


def notify_job_change(job: Job, actor: int, previous_assignee: int | None,
    previous_stage: str, previous_state: str) -> None:
    if (job.assignee_id, job.stage, job.state) == (previous_assignee, previous_stage, previous_state):
        return
    team = team_for_job(job)
    if team is None:
        return
    kinds = HubWorkNotification.Kind
    if job.assignee_id is not None and job.assignee_id != previous_assignee:
        notify_people(job, actor, {job.assignee_id}, kinds.ASSIGNED, None, None, "")
    if (previous_stage, previous_state) == (job.stage, job.state):
        return
    recipients = set(team.reviewers)
    if job.assignee_id is not None:
        recipients.add(job.assignee_id)
    if job.stage == "annotation" and job.state == "rejected":
        if previous_assignee is not None:
            recipients.add(previous_assignee)
        notify_people(job, actor, recipients, kinds.RETURNED, None, None, "")
    elif job.stage == "validation" and previous_stage != "validation":
        notify_people(job, actor, set(team.reviewers), kinds.SUBMITTED, None, None, "")
        if previous_stage == "acceptance":
            # Issues noted during acceptance reach the partner now that the job is theirs again.
            for issue in job.issues.filter(resolved=False).order_by("pk"):
                first = issue.comments.order_by("pk").first()
                notify_people(job, actor, set(team.reviewers), kinds.ISSUE_OPENED, issue.frame, issue,
                    first.message if first is not None else "")
    elif job.stage == "acceptance":
        notify_people(job, actor, recipients, kinds.ACCEPTED if job.state == "completed" else kinds.REVIEWED,
            None, None, "")
