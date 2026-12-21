"""Jobs sent back from acceptance: the audit row for returns made in CVAT, and the desk's returned list."""

import re
from collections import defaultdict
from collections.abc import Iterable

from django.db.models import Q
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from cvat.apps.dataset_hub import audit
from cvat.apps.dataset_hub.frame_review import ANOTHER_REVIEW, JOB_RETURN_PREFIX
from cvat.apps.dataset_hub.job_frames import image_count, image_count_fields
from cvat.apps.engine.models import (
    Comment,
    HubAcceptanceAssignment,
    HubAuditEvent,
    HubDatasetEngagement,
    HubFrameReviewEvent,
    Job,
)

ACTION = "acceptance.returned"
# Reasons the Hub writes about an issue; the issue's own comment says what is wrong.
ISSUE_REASON = re.compile(r"^(Open issues:|(Opened|Reopened|Removed) issue) #")
Note = tuple[int | None, str]


def review_notes(reasons: Iterable[tuple[int, str]]) -> list[Note]:
    """What the person wrote: a whole-job reason once without a frame, others per frame, Hub wording dropped."""
    notes = [(None, text.removeprefix(JOB_RETURN_PREFIX)) if text.startswith(JOB_RETURN_PREFIX) else (frame, text)
        for frame, text in reasons if text and text != ANOTHER_REVIEW and not ISSUE_REASON.match(text)]
    return list(dict.fromkeys(notes))


def open_issue_notes(job: Job) -> list[Note]:
    """The first message of every open issue: what the person returning the job found wrong."""
    notes: dict[int, Note] = {}
    for issue, frame, message in Comment.objects.filter(issue__job=job, issue__resolved=False).order_by("pk").values_list(
            "issue_id", "issue__frame", "message"):
        notes.setdefault(issue, (frame, message))
    return list(notes.values())


def record_cvat_return(request: Request, job: Job, notes: list[Note]) -> None:
    """Audit a return made in CVAT; the desk and MCP write their own row with their sample or notes."""
    from cvat.apps.dataset_hub.workforce_review import team_for_job
    team = team_for_job(job)
    engagement = None if team is None else HubDatasetEngagement.objects.filter(
        dataset_id=team.dataset_id, closed_at=None).first()
    if engagement is None:
        return
    audit.record(request, "workflow", ACTION, partner_id=engagement.partner_id, job_id=job.pk, target=f"job #{job.pk}",
        detail={"via": "cvat", "frames": [frame for frame, _ in notes], "notes": [text for _, text in notes]})


def returned_jobs(engagement: HubDatasetEngagement):
    """Jobs returned at least once: an audited return, or held for acceptance but no longer at that stage.

    The second case covers returns made in CVAT before they were audited.
    """
    from cvat.apps.dataset_hub.partner_views import engagement_jobs
    audited = list(HubAuditEvent.objects.filter(partner_id=engagement.partner_id, action=ACTION,
        at__gte=engagement.created_at, job_id__isnull=False).values_list("job_id", flat=True).distinct())
    return engagement_jobs(engagement).filter(
        Q(pk__in=audited) | (Q(hub_acceptance__engagement=engagement) & ~Q(stage="acceptance")))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def returned(request: Request, engagement_id: int) -> Response:
    """Jobs of the engagement sent back from acceptance: who returned each last, why, and where it is now."""
    from cvat.apps.dataset_hub.acceptance_desk import (
        active_engagement,
        people,
        require_desk_access,
    )
    engagement = active_engagement(engagement_id)
    require_desk_access(request, engagement)
    rows = list(returned_jobs(engagement).order_by("pk").values_list(
        "pk", "segment__task_id", "assignee_id", "stage", "state", "updated_date", *image_count_fields()))
    ids = [row[0] for row in rows]
    events: dict[int, tuple[int | None, object, str, list[Note]]] = {}
    for job_id, actor, at, detail in HubAuditEvent.objects.filter(action=ACTION, job_id__in=ids,
            at__gte=engagement.created_at).order_by("at", "pk").values_list("job_id", "actor_id", "at", "detail"):
        frames, texts = detail.get("frames") or [], detail.get("notes") or []
        # MCP joins several notes of one frame, so frames and notes pair up only when their counts agree.
        notes = list(zip(frames if len(frames) == len(texts) else [None] * len(texts), texts))
        events[job_id] = (actor, at, detail.get("via") or "sample", notes)

    # In CVAT the job goes back first and the same person often rejects its images right after, with the reasons.
    returners = {job_id: (event[0], event[1]) for job_id, event in events.items() if event[2] == "cvat"}
    holders = {job_id: (reviewer, since) for job_id, reviewer, since in HubAcceptanceAssignment.objects.filter(
        job_id__in=[pk for pk in ids if pk not in events]).values_list("job_id", "reviewer_id", "assigned_at")}
    returners.update(holders)
    decisions = defaultdict(list)
    for job_id, actor, at, frame, reason in HubFrameReviewEvent.objects.filter(job_id__in=returners,
            decision__in=("rejected", "invalidated")).order_by("pk").values_list("job_id", "actor_id", "created_at", "frame", "reason"):
        reviewer, since = returners[job_id]
        if actor == reviewer and at >= since:
            decisions[job_id].append((at, frame, reason))
    for job_id, (reviewer, _) in returners.items():
        made = decisions[job_id]
        _, at, _, notes = events.get(job_id, (None, made[-1][0] if made else None, "cvat", []))
        events[job_id] = (reviewer, at, "cvat", [*notes, *review_notes((frame, text) for _, frame, text in made)])

    issues: dict[int, tuple[int, int | None, int, str]] = {}
    for issue, job_id, owner, frame, message in Comment.objects.filter(issue__job_id__in=ids, issue__resolved=False).order_by(
            "pk").values_list("issue_id", "issue__job_id", "issue__owner_id", "issue__frame", "message"):
        issues.setdefault(issue, (job_id, owner, frame, message))
    open_issues = defaultdict(list)
    for job_id, owner, frame, message in issues.values():
        if owner == events[job_id][0]:
            open_issues[job_id].append((frame, message))

    jobs = []
    for job_id, task_id, annotator, stage, state, updated, *segment in rows:
        actor, at, via, notes = events[job_id]
        jobs.append({"id": job_id, "task_id": task_id, "images": image_count(*segment), "annotator": annotator,
            "stage": stage, "state": state, "returned_by": actor, "returned_at": (at or updated).isoformat(), "via": via,
            "notes": [{"frame": frame, "text": text} for frame, text in dict.fromkeys([*notes, *open_issues[job_id]]) if text]})
    names = people({person for job in jobs for person in (job["annotator"], job["returned_by"]) if person is not None})
    return Response({"jobs": jobs, "people": names})
