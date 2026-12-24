"""Flags jobs that partner members finished with a script, an AI browser or another agent instead of by hand.

On 2026-12-15 one reviewer approved 165 jobs and on 2026-12-22 one annotator submitted 59, all with scripts and
without opening them. Nothing noticed, because a finished job looks the same however it was finished. The annotation
page reports what a person does to ClickHouse and the server records which program finished the job, so a few minutes
after a job is submitted or approved this looks at both. On 2026-12-24 an annotator's script drove an ordinary browser,
so two traces that only software leaves count as well: clicks in a window that is not in front, and all labels of a job
replaced at once. Careless work by a person, such as submitting after one image, is left to the review.

A flag is only a warning for Hub administrators: nothing is returned or blocked. The browser sends the actions
itself, so a careful script can fake them, and a lost connection can hide real ones.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone as datetime_timezone
from itertools import groupby

from django.contrib.auth import get_user_model
from django.core.cache import caches
from django.db.models import Count, Q
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from cvat.apps.dataset_hub.automation_guard import AUTOMATION, BROWSER
from cvat.apps.dataset_hub.viewing_guard import PASSIVE_SCOPES
from cvat.apps.engine.models import HubFrameReviewEvent, HubJobAlert, HubPartnerMember, HubWorkNotification, Job
from storage_api.work_events import EventParameters, event_query

logger = logging.getLogger(__name__)
SETTLE = timedelta(minutes=10)  # the page sends its actions in batches, some after the job is finished
OVERLAP = timedelta(minutes=30)  # events that reached ClickHouse late
FIRST_LOOKBACK = timedelta(days=30)
WINDOW = timedelta(days=1)
NOTIFY_WITHIN = timedelta(days=1)  # older finds are listed without a notification
CURSOR = "hub:job-alerts:machine-signs-checked-until"  # a new name checks the last thirty days for new signs
PAGE = 10

REASONS = {
    "no_activity": "không mở job",
    "script": "dùng script thay vì trình duyệt",
    "ai_browser": "dùng trình duyệt AI",
    "unfocused": "bấm khi cửa sổ không hoạt động",
    "overwritten": "ghi đè toàn bộ nhãn nhiều lần",
}
CARELESS = "few_opened"  # flagged on 2026-12-23 only; kept readable in the handled list
FINISHED = {"annotator": "nộp", "reviewer": "duyệt"}
# In the 31 days up to 2026-12-24 these flag 57 of the 6945 jobs somebody clicked in, 51 of them by one annotator.
UNFOCUSED_CLICKS = 5
UNFOCUSED_SHARE = 0.05  # of the clicks on that job, so a few odd ones in a long job do not count
OVERWRITTEN_LABELS = 20
OVERWRITES = 2
LATE_EVENTS = timedelta(minutes=2)

FINISHES = """SELECT assumeNotNull(user_id) AS person, assumeNotNull(job_id) AS job,
        if(obj_name = 'workflow', 'annotator', 'reviewer') AS role, max(timestamp) AS finished,
        argMax(JSONExtractString(ifNull(payload, ''), 'request', 'user_agent'), timestamp) AS agent
    FROM events WHERE timestamp >= parseDateTime64BestEffort({start:String}, 3, 'UTC')
        AND timestamp < parseDateTime64BestEffort({end:String}, 3, 'UTC') AND scope = 'update:job'
        AND ((obj_name = 'workflow' AND obj_val = 'submitted') OR (obj_name = 'stage' AND obj_val = 'acceptance'))
        AND user_id IN {people:Array(UInt64)} AND job_id IS NOT NULL
    GROUP BY person, job, role"""

# An image is opened by moving to it; the one shown first is not reported, so loading the job counts for one.
ACTIVITY = f"""SELECT person, job, role, any(finished) AS finished, any(agent) AS agent,
        countIf(e.timestamp <= f.finished + INTERVAL 2 MINUTE AND e.source = 'client' AND e.scope NOT IN {{passive:Array(String)}}) AS actions,
        uniqExactIf(JSONExtractInt(ifNull(e.payload, ''), 'to'),
            e.scope = 'change:frame' AND e.timestamp <= f.finished + INTERVAL 2 MINUTE) AS moved_to
    FROM ({FINISHES}) AS f LEFT JOIN (SELECT assumeNotNull(user_id) AS person, assumeNotNull(job_id) AS job, timestamp, source, scope,
            if(scope = 'change:frame', payload, NULL) AS payload
        FROM events WHERE source = 'client' AND user_id IN (SELECT person FROM ({FINISHES}))
            AND job_id IN (SELECT job FROM ({FINISHES}))) AS e USING (person, job)
    GROUP BY person, job, role"""

CLICKS = """SELECT assumeNotNull(user_id) AS person, assumeNotNull(job_id) AS job,
        groupArray((timestamp, JSONExtractRaw(ifNull(payload, ''), 'is_active') = 'false')) AS clicks
    FROM events WHERE source = 'client' AND scope = 'click:element'
        AND user_id IN {people:Array(UInt64)} AND job_id IN {jobs:Array(UInt64)}
    GROUP BY person, job HAVING countIf(JSONExtractRaw(ifNull(payload, ''), 'is_active') = 'false') >= {least:UInt32}"""

# The page creates and deletes labels in separate requests, except after its "remove all" button.
OVERWRITING = """SELECT person, job, groupArray(at) AS times FROM (
        SELECT assumeNotNull(user_id) AS person, assumeNotNull(job_id) AS job, min(timestamp) AS at,
            JSONExtractString(ifNull(payload, ''), 'request', 'id') AS request
        FROM events WHERE source = 'server' AND scope IN ('create:shapes', 'delete:shapes') AND count >= {least:UInt32}
            AND user_id IN {people:Array(UInt64)} AND job_id IN {jobs:Array(UInt64)}
        GROUP BY person, job, request HAVING request != '' AND uniqExact(scope) = 2)
    GROUP BY person, job"""

RETURNS = """SELECT assumeNotNull(job_id) AS job, groupArray(timestamp) AS times FROM events WHERE scope = 'update:job'
        AND obj_name = 'stage' AND obj_val = 'annotation' AND job_id IN {jobs:Array(UInt64)} GROUP BY job"""


@dataclass(frozen=True)
class Finish:
    user_id: int
    job_id: int
    role: str
    at: datetime
    agent: str
    actions: int
    opened: int


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=datetime_timezone.utc)


def finishes(start: datetime, end: datetime, people: list[int]) -> list[Finish]:
    """Jobs these people submitted or approved in the window, with what the page saw them do there until then."""
    parameters: EventParameters = {"start": start.isoformat(), "end": end.isoformat(), "people": people}
    subject = "job alerts"
    if not event_query(f"SELECT 1 FROM ({FINISHES}) LIMIT 1", parameters, subject=subject).result_rows:
        return []
    # Without any page action from anybody the page's reporting is broken, not every partner member dishonest.
    # Raising keeps the window open until reports arrive again.
    if not event_query("""SELECT 1 FROM events WHERE timestamp >= parseDateTime64BestEffort({start:String}, 3, 'UTC')
            AND timestamp < parseDateTime64BestEffort({end:String}, 3, 'UTC') AND source = 'client' LIMIT 1""",
            {"start": parameters["start"], "end": parameters["end"]}, subject=subject).result_rows:
        raise RuntimeError(f"No page activity was recorded between {start} and {end}; job checks wait for it")
    rows = event_query(ACTIVITY, {**parameters, "passive": sorted(PASSIVE_SCOPES)}, subject=subject).result_rows
    return [Finish(person, job, role, _utc(at), agent, actions,
        moved_to + 1 if actions else 0) for person, job, role, at, agent, actions, moved_to in rows]


def reasons_for(actions: int, images: int, agent: str) -> list[str]:
    reasons = []
    if images and actions == 0:
        reasons.append("no_activity")
    if agent and BROWSER.match(agent) is None:
        reasons.append("script")
    elif AUTOMATION.search(agent):
        reasons.append("ai_browser")
    return reasons


def machine_signs(found: list[Finish]) -> dict[Finish, list[str]]:
    """Traces of software driving the page. Work done before the job was last returned belongs to an earlier round.

    A window comes to the front before a person's click reaches the page, so clicks without focus were made by a program.
    """
    if not found:
        return {}
    jobs: EventParameters = {"jobs": sorted({finish.job_id for finish in found})}
    both: EventParameters = {**jobs, "people": sorted({finish.user_id for finish in found})}
    subject = "job alerts"
    clicks = {(person, job): [(_utc(at), bool(away)) for at, away in rows] for person, job, rows in event_query(
        CLICKS, {**both, "least": UNFOCUSED_CLICKS}, subject=subject).result_rows}
    overwritten = {(person, job): [_utc(at) for at in times] for person, job, times in event_query(
        OVERWRITING, {**both, "least": OVERWRITTEN_LABELS}, subject=subject).result_rows}
    returned = {job: [_utc(at) for at in times] for job, times in event_query(RETURNS, jobs, subject=subject).result_rows}
    signs = {}
    for finish in found:
        key, end = (finish.user_id, finish.job_id), finish.at + LATE_EVENTS
        begun = max((at for at in returned.get(finish.job_id, []) if at < finish.at), default=None)
        during = lambda at: at <= end and (begun is None or at > begun)  # noqa: E731
        focus = [away for at, away in clicks.get(key, []) if during(at)]
        signs[finish] = [code for code, seen in (
            ("unfocused", sum(focus) >= max(UNFOCUSED_CLICKS, UNFOCUSED_SHARE * len(focus))),
            ("overwritten", sum(map(during, overwritten.get(key, []))) >= OVERWRITES)) if seen]
    return signs


def earlier_submitters(jobs: list[int]) -> dict[int, list[tuple[int, datetime]]]:
    if not jobs:
        return {}
    rows = event_query("""SELECT job_id, user_id, min(timestamp) FROM events WHERE scope = 'update:job'
        AND obj_name = 'workflow' AND obj_val = 'submitted' AND job_id IN {jobs:Array(UInt64)} AND user_id IS NOT NULL
        GROUP BY job_id, user_id ORDER BY min(timestamp)""", {"jobs": jobs}, subject="job alerts").result_rows
    found: dict[int, list[tuple[int, datetime]]] = {}
    for job, person, at in rows:
        found.setdefault(job, []).append((person, _utc(at)))
    return found


def close_decided() -> int:
    """A job returned for correction or accepted no longer needs a warning; nor does work that was only careless."""
    waiting = HubJobAlert.objects.filter(resolved_at=None)
    decided = waiting.filter(Q(job__stage="annotation") | Q(job__stage="acceptance", job__state="completed")
        | Q(role="reviewer") & ~Q(job__stage="acceptance") | Q(reasons=[CARELESS]))
    return HubJobAlert.objects.filter(pk__in=list(decided.values_list("pk", flat=True))).update(resolved_at=timezone.now())


def check_window(start: datetime, end: datetime) -> list[HubJobAlert]:
    """Flag the window's suspicious jobs that still wait for a decision; checking a window again adds nothing."""
    people = dict(HubPartnerMember.objects.filter(user__is_active=True).values_list("user_id", "user__username"))
    found = finishes(start, end, sorted(people)) if people else []
    jobs = {job.pk: job for job in Job.objects.filter(pk__in={finish.job_id for finish in found}, hub_retired=False)
        .exclude(stage="annotation").exclude(stage="acceptance", state="completed").select_related("segment__task__data")}
    approved = {(row["job_id"], row["actor_id"]): row["images"] for row in HubFrameReviewEvent.objects.filter(
        job_id__in=jobs, decision="accepted").values("job_id", "actor_id").annotate(images=Count("frame", distinct=True))}
    waiting = [finish for finish in found if finish.job_id in jobs
        and (finish.role == "annotator" or jobs[finish.job_id].stage == "acceptance")]
    signs = machine_signs(waiting)
    suspicious = []
    for finish in waiting:
        job = jobs[finish.job_id]
        # A reviewer answers for the images they approved, not for those a colleague did.
        images = job.segment.frame_count if finish.role == "annotator" else approved.get((job.pk, finish.user_id), 0)
        reasons = reasons_for(finish.actions, images, finish.agent) + signs[finish]
        if reasons:
            suspicious.append((finish, images, reasons))
    submitters = earlier_submitters([finish.job_id for finish, _, _ in suspicious if finish.role == "annotator"])
    alerts = []
    for finish, images, reasons in suspicious:
        known = HubJobAlert.objects.filter(job_id=finish.job_id, user_id=finish.user_id, role=finish.role)
        # An open warning is refreshed when the signs changed; one that was handled stays handled.
        if known.filter(finished_at__gte=finish.at).exclude(reasons=[CARELESS]).filter(
                Q(resolved_at__isnull=False) | Q(reasons=reasons)).exists():
            continue
        others = [person for person, at in submitters.get(finish.job_id, []) if person != finish.user_id and at < finish.at]
        alert, _ = known.update_or_create(resolved_at=None, defaults={
            "job_id": finish.job_id, "user_id": finish.user_id, "role": finish.role, "user_name": people[finish.user_id],
            "finished_at": finish.at, "reasons": reasons, "actions": finish.actions,
            "opened": min(finish.opened, images), "images": images,
            "submitted_before_by": others[-1] if finish.role == "annotator" and others else None})
        alerts.append(alert)
    return alerts


def notify(alerts: list[HubJobAlert]) -> None:
    """One notification per person and kind of work, so a script that finishes fifty jobs does not send fifty.

    A job somebody else already submitted may have reached its new holder finished, so not opening it is only listed.
    """
    from cvat.apps.dataset_hub.work_notifications import hub_administrators, notify_people
    recent = [alert for alert in alerts if (alert.submitted_before_by is None or alert.reasons != ["no_activity"])
        and alert.finished_at >= timezone.now() - NOTIFY_WITHIN]
    owner = lambda alert: (alert.user_id, alert.role)  # noqa: E731
    for (user_id, role), group in groupby(sorted(recent, key=owner), key=owner):
        rows = list(group)
        reasons = ", ".join(text for code, text in REASONS.items() if any(code in row.reasons for row in rows))
        notify_people(rows[0].job, user_id, hub_administrators(), HubWorkNotification.Kind.JOB_FLAGGED, None, None,
            f"{rows[0].user_name} {FINISHED[role]} {len(rows)} job cần kiểm tra: {reasons}")


def check_finished_jobs(now: datetime | None = None) -> None:
    """Check everything finished since the last pass; only one process may run it at a time."""
    now = now or timezone.now()
    close_decided()
    client = caches["default"]._cache.get_client(None, write=True)
    stored = client.get(CURSOR)
    checked = datetime.fromtimestamp(float(stored), datetime_timezone.utc) if stored else now - FIRST_LOOKBACK
    while checked < now - SETTLE:
        end = min(checked + WINDOW, now - SETTLE)
        notify(check_window(checked - OVERLAP, end))
        client.set(CURSOR, end.timestamp())
        checked = end


class JobAlert(serializers.Serializer):
    id = serializers.IntegerField()
    job_id = serializers.IntegerField()
    task_id = serializers.IntegerField()
    dataset_name = serializers.CharField()
    user_id = serializers.IntegerField()
    name = serializers.CharField()
    role = serializers.ChoiceField(choices=["annotator", "reviewer"])
    reasons = serializers.ListField(child=serializers.ChoiceField(choices=[*REASONS, CARELESS]))
    actions = serializers.IntegerField()
    opened = serializers.IntegerField()
    images = serializers.IntegerField()
    submitted_before_by = serializers.CharField(allow_null=True)
    finished_at = serializers.DateTimeField()
    stage = serializers.CharField()
    state = serializers.CharField()
    resolved_by = serializers.CharField(allow_null=True)
    resolved_at = serializers.DateTimeField(allow_null=True)


class JobAlertPage(serializers.Serializer):
    items = JobAlert(many=True)
    total = serializers.IntegerField()


class AlertQuery(serializers.Serializer):
    resolved = serializers.BooleanField(default=False)
    offset = serializers.IntegerField(min_value=0, default=0)


class ResolveReceipt(serializers.Serializer):
    resolved = serializers.IntegerField()


class ResolveDraft(serializers.Serializer):
    ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=200)


def _require_administrator(request: Request) -> None:
    from cvat.apps.dataset_hub.partner_views import administrator
    if not administrator(request):
        raise PermissionDenied("Hub administrator access is required")


@extend_schema(operation_id="job_alerts", responses=JobAlertPage, parameters=[
    OpenApiParameter("resolved", bool), OpenApiParameter("offset", int)])
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def job_alerts(request: Request) -> Response:
    """Jobs finished without visibly looking at the images, the latest first."""
    _require_administrator(request)
    query = AlertQuery(data=request.query_params)
    query.is_valid(raise_exception=True)
    values = query.validated_data
    rows = HubJobAlert.objects.filter(resolved_at__isnull=not values["resolved"])
    page = list(rows.select_related("job__segment__task__project").order_by(
        "-resolved_at" if values["resolved"] else "-finished_at", "-id")[values["offset"]:values["offset"] + PAGE])
    names = dict(get_user_model().objects.filter(pk__in={person for row in page
        for person in (row.resolved_by, row.submitted_before_by) if person}).values_list("pk", "username"))
    label = lambda person: None if person is None else names.get(person, f"#{person}")  # noqa: E731
    return Response({"total": rows.count(), "items": [{
        "id": row.pk, "job_id": row.job_id, "task_id": row.job.segment.task_id,
        "dataset_name": row.job.segment.task.project.name if row.job.segment.task.project else row.job.segment.task.name,
        "user_id": row.user_id, "name": row.user_name, "role": row.role, "reasons": row.reasons, "actions": row.actions,
        "opened": row.opened, "images": row.images, "submitted_before_by": label(row.submitted_before_by),
        "finished_at": row.finished_at.isoformat(), "stage": row.job.stage, "state": row.job.state,
        "resolved_by": label(row.resolved_by), "resolved_at": row.resolved_at.isoformat() if row.resolved_at else None,
    } for row in page]})


@extend_schema(operation_id="job_alerts_resolve", request=ResolveDraft, responses=ResolveReceipt)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def resolve_job_alerts(request: Request) -> Response:
    """Mark warnings as looked at. The jobs themselves do not change."""
    _require_administrator(request)
    body = ResolveDraft(data=request.data)
    body.is_valid(raise_exception=True)
    resolved = HubJobAlert.objects.filter(pk__in=body.validated_data["ids"], resolved_at=None).update(
        resolved_at=timezone.now(), resolved_by=request.user.pk)
    return Response({"resolved": resolved})
