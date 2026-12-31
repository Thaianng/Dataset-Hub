"""Read side of the audit trail: one time-ordered feed over the four stores that hold user actions.

| source  | store                                   | holds                                             |
|---------|-----------------------------------------|---------------------------------------------------|
| partner | Django `HubAuditEvent`                  | partner, sign-in and download actions (Django)    |
| review  | Django `HubFrameReviewEvent`            | per-image review decisions                        |
| hub     | Hub Postgres `audit_log`                | dataset, version, account, training, MCP actions  |
| cvat    | ClickHouse `events`                     | CVAT object changes and label edits               |

Every row is ordered by `(at, key)` descending. A key is a one-letter source prefix plus a zero-padded
number, so keys from different sources compare consistently and one cursor pages through all four.
Visibility follows the performance views: Hub admins see everything, partner administrators their
partner, reviewers the groups they manage and ungrouped people, everyone else only themselves.
"""

import base64
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone as datetime_timezone
from typing import Any, Literal

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone
from pydantic import BaseModel
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from cvat.apps.dataset_hub.partner_activity import activity_job_references
from cvat.apps.dataset_hub.partner_performance import visible_scope
from cvat.apps.dataset_hub.partner_scope import partner_membership
from cvat.apps.dataset_hub.partner_views import administrator
from cvat.apps.engine.models import HubAuditEvent, HubDatasetEngagement, HubFrameReviewEvent, HubPartnerMember
from storage_api.app import app as hub_application
from storage_api.errors import ActivityUnavailableError
from storage_api.work_events import EventParameters, event_query

CATEGORIES = ("auth", "data", "labels", "review", "access", "workflow", "system")
Source = Literal["partner", "review", "hub", "cvat"]
PREFIX: dict[Source, str] = {"cvat": "c", "hub": "h", "partner": "p", "review": "r"}
MAX_WINDOW = timedelta(days=366)

# First match wins; `_` is escaped because LIKE treats it as a wildcard.
HUB_RULES: list[tuple[str, str]] = [
    ("dataset.export_requested", "data"), ("dataset.export_downloaded", "data"),
    ("version.release_accessed", "data"), ("version.reviewed", "review"), ("annotation.reviewed", "review"),
    ("mcp.accept_job", "review"), ("mcp.return_job", "review"), ("mcp.%", "data"), ("labels.%", "labels"),
    ("dataset.%", "data"), ("version.%", "data"),
    ("member.%", "access"), ("user.%", "access"), ("partner.%", "access"),
    ("job.%", "workflow"), ("workforce.%", "workflow"), ("cvat.%", "workflow"),
]
CVAT_OBJECTS = "project|task|job|organization|membership|user|cloudstorage|issue|comment|label|webhook|accesstoken|invitation|shapes|tracks|tags"
CVAT_SCOPES = (f"(match(scope, '^(create|update|delete):({CVAT_OBJECTS})$') "
               "OR scope IN ('export:dataset', 'import:dataset', 'call:function'))")
CVAT_CATEGORY = """multiIf(
    match(scope, ':(shapes|tracks|tags)$'), 'labels',
    startsWith(scope, 'export:') OR startsWith(scope, 'import:'), 'data',
    match(scope, ':(membership|user|accesstoken|invitation|organization)$'), 'access',
    match(scope, ':(issue|comment)$'), 'review',
    scope = 'call:function', 'system',
    'workflow')"""
CVAT_KEY = ("leftPad(toString(cityHash64(scope, ifNull(obj_name, ''), ifNull(obj_id, 0), ifNull(obj_val, ''), "
            "ifNull(user_id, 0), ifNull(job_id, 0), timestamp, ifNull(payload, ''))), 20, '0')")


class AuditEntry(BaseModel):
    key: str
    at: datetime
    source: Source
    category: str
    action: str
    actor_id: int | None
    actor_name: str
    subject_id: int | None = None
    subject_name: str = ""
    job_id: int | None = None
    target: str = ""
    detail: dict[str, Any] = {}
    ip: str | None = None
    user_agent: str = ""


@dataclass(frozen=True)
class Scope:
    everything: bool = False
    people: frozenset[int] = frozenset()
    jobs: frozenset[int] = frozenset()
    partner_id: int | None = None
    sensitive: bool = False


@dataclass(frozen=True)
class Filters:
    start: datetime
    end: datetime
    category: str | None = None
    actor: int | None = None
    job: int | None = None
    cursor: tuple[datetime, str] | None = None
    limit: int = 50


def viewer_scope(request: Request) -> Scope:
    user_id = request.user.pk
    if administrator(request):
        return Scope(everything=True, sensitive=True)
    member = partner_membership(user_id)
    if member is None or not member.reviewer:
        return Scope(people=frozenset({user_id}))
    jobs: set[int] = set()
    for engagement in HubDatasetEngagement.objects.filter(partner_id=member.partner_id):
        try:
            jobs.update(activity_job_references(engagement, member))
        except ValidationError:
            continue  # an old closed engagement without its saved job list
    if member.administrator:
        people = set(HubPartnerMember.objects.filter(partner_id=member.partner_id).values_list("user_id", flat=True))
        return Scope(people=frozenset(people), jobs=frozenset(jobs), partner_id=member.partner_id, sensitive=True)
    _, people = visible_scope(member.partner_id, member)
    return Scope(people=frozenset(people or {user_id}), jobs=frozenset(jobs))


def encode_cursor(entry: AuditEntry) -> str:
    raw = json.dumps([entry.at.isoformat(), entry.key]).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(value: str) -> tuple[datetime, str]:
    try:
        at, key = json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))
        moment = datetime.fromisoformat(at)
        if moment.tzinfo is None or len(key) != 21 or key[0] not in PREFIX.values() or not key[1:].isdigit():
            raise ValueError(key)
        return moment, key
    except (ValueError, TypeError) as error:
        raise ValidationError({"cursor": "Invalid cursor"}) from error


def padded(source: Source, number: int) -> str:
    return f"{PREFIX[source]}{number:020d}"


def cursor_q(cursor: tuple[datetime, str] | None, source: Source, at_field: str, id_field: str) -> Q:
    """Rows strictly after the cursor in `(at, key)` descending order."""
    if cursor is None:
        return Q()
    at, key = cursor
    prefix = PREFIX[source]
    if prefix < key[0]:
        return Q(**{f"{at_field}__lte": at})
    if prefix > key[0]:
        return Q(**{f"{at_field}__lt": at})
    return Q(**{f"{at_field}__lt": at}) | Q(**{at_field: at, f"{id_field}__lt": int(key[1:])})


def cursor_sql(cursor: tuple[datetime, str] | None, source: Source, at_sql: str, key_sql: str,
               at_param: str, key_param: str) -> str:
    if cursor is None:
        return "TRUE"
    prefix = PREFIX[source]
    if prefix < cursor[1][0]:
        return f"{at_sql} <= {at_param}"
    if prefix > cursor[1][0]:
        return f"{at_sql} < {at_param}"
    return f"({at_sql} < {at_param} OR ({at_sql} = {at_param} AND {key_sql} < {key_param}))"


def partner_rows(scope: Scope, filters: Filters) -> list[AuditEntry]:
    rows = HubAuditEvent.objects.filter(at__gte=filters.start, at__lt=filters.end)
    if not scope.everything:
        visible = Q(actor_id__in=scope.people) | Q(subject_id__in=scope.people) | Q(job_id__in=scope.jobs)
        if scope.partner_id is not None:
            visible |= Q(partner_id=scope.partner_id)
        rows = rows.filter(visible)
    if filters.category:
        rows = rows.filter(category=filters.category)
    if filters.actor is not None:
        rows = rows.filter(actor_id=filters.actor)
    if filters.job is not None:
        rows = rows.filter(job_id=filters.job)
    rows = rows.filter(cursor_q(filters.cursor, "partner", "at", "id")).order_by("-at", "-id")[:filters.limit + 1]
    return [AuditEntry(key=padded("partner", row.id), at=row.at, source="partner", category=row.category,
        action=row.action, actor_id=row.actor_id, actor_name=row.actor_name, subject_id=row.subject_id,
        job_id=row.job_id, target=row.target, detail=row.detail, ip=row.ip, user_agent=row.user_agent) for row in rows]


def review_rows(scope: Scope, filters: Filters) -> list[AuditEntry]:
    if filters.category not in (None, "review"):
        return []
    rows = HubFrameReviewEvent.objects.filter(created_at__gte=filters.start, created_at__lt=filters.end)
    if not scope.everything:
        rows = rows.filter(Q(actor_id__in=scope.people) | Q(annotator_id__in=scope.people) | Q(job_id__in=scope.jobs))
    if filters.actor is not None:
        rows = rows.filter(actor_id=filters.actor)
    if filters.job is not None:
        rows = rows.filter(job_id=filters.job)
    rows = rows.filter(cursor_q(filters.cursor, "review", "created_at", "id")).order_by("-created_at", "-id")
    return [AuditEntry(key=padded("review", row.id), at=row.created_at, source="review", category="review",
        action=f"review.{row.decision}", actor_id=row.actor_id, actor_name="", subject_id=row.annotator_id,
        job_id=row.job_id, target=f"job #{row.job_id} · frame {row.frame}",
        detail={"frame": row.frame, "decision": row.decision, "reason": row.reason})
        for row in rows[:filters.limit + 1]]


def hub_category_sql(parameters: list[object]) -> str:
    cases = []
    for pattern, category in HUB_RULES:
        cases.append("WHEN a.action LIKE %s THEN %s")
        parameters.extend([pattern.replace("_", "\\_"), category])
    return f"CASE {' '.join(cases)} ELSE 'system' END"


def hub_rows(scope: Scope, filters: Filters) -> list[AuditEntry]:
    parameters: list[object] = []
    category = hub_category_sql(parameters)
    conditions = ["a.at >= %s", "a.at < %s"]
    parameters.extend([filters.start, filters.end])
    if not scope.everything:
        conditions.append("(u.cvat_user_id = ANY(%s) OR a.detail->>'cvat_user_id' = ANY(%s) OR a.detail->>'partner_id' = %s)")
        parameters.extend([list(scope.people), [str(person) for person in scope.people],
                           None if scope.partner_id is None else str(scope.partner_id)])
    if filters.actor is not None:
        conditions.append("u.cvat_user_id = %s")
        parameters.append(filters.actor)
    if filters.job is not None:
        conditions.append("a.detail->>'job_id' = %s")
        parameters.append(str(filters.job))
    if filters.cursor is not None:
        conditions.append(cursor_sql(filters.cursor, "hub", "a.at", "a.audit_id", "%s", "%s"))
        if PREFIX["hub"] == filters.cursor[1][0]:
            parameters.extend([filters.cursor[0], filters.cursor[0], int(filters.cursor[1][1:])])
        else:
            parameters.append(filters.cursor[0])
    query = f"""SELECT * FROM (
        SELECT a.audit_id, a.at, a.action, a.dataset_id, a.detail, u.display_name, u.cvat_user_id,
               d.pretty_name, {category} AS category
        FROM audit_log a LEFT JOIN users u ON u.user_id = a.actor_id LEFT JOIN datasets d ON d.dataset_id = a.dataset_id
        WHERE {' AND '.join(conditions)}) AS rows
        {'WHERE category = %s' if filters.category else ''}
        ORDER BY at DESC, audit_id DESC LIMIT %s"""
    if filters.category:
        parameters.append(filters.category)
    parameters.append(filters.limit + 1)
    with hub_application.state.storage.database.comparison_connection() as connection:
        rows = connection.execute(query, parameters).fetchall()
    entries = []
    for audit_id, at, action, dataset_id, detail, actor_name, cvat_user_id, dataset_name, row_category in rows:
        detail = dict(detail or {})
        if dataset_id is not None:
            detail.setdefault("dataset_id", str(dataset_id))
        entries.append(AuditEntry(key=padded("hub", audit_id), at=at, source="hub", category=row_category,
            action=action, actor_id=cvat_user_id, actor_name=actor_name or "",
            target=dataset_name or str(detail.get("target") or detail.get("filename") or ""),
            detail=detail, ip=detail.pop("ip", None), user_agent=str(detail.pop("user_agent", ""))))
    return entries


def cvat_detail(scope_name: str, obj_name: str | None, obj_id: int | None, obj_val: str | None,
                count: int | None, payload: dict[str, Any]) -> dict[str, Any]:
    verb, _, entity = scope_name.partition(":")
    if entity in ("shapes", "tracks", "tags"):
        return {"count": count}
    if verb == "update" and obj_name:
        return {"field": obj_name, "before": payload.get("old_value"), "after": obj_val}
    return {"id": obj_id} if obj_id else {}


def cvat_rows(scope: Scope, filters: Filters) -> list[AuditEntry]:
    parameters: EventParameters = {
        "start": filters.start.astimezone(datetime_timezone.utc).isoformat(),
        "end": filters.end.astimezone(datetime_timezone.utc).isoformat(),
        "limit": filters.limit + 1,
    }
    conditions = ["timestamp >= parseDateTime64BestEffort({start:String}, 6, 'UTC')",
                  "timestamp < parseDateTime64BestEffort({end:String}, 6, 'UTC')", CVAT_SCOPES]
    if not scope.everything:
        visible = []
        if scope.people:
            parameters["people"] = sorted(scope.people)
            visible.append("user_id IN {people:Array(UInt64)}")
        if scope.jobs:
            parameters["jobs"] = sorted(scope.jobs)
            visible.append("job_id IN {jobs:Array(UInt64)}")
        if not visible:
            return []
        conditions.append(f"({' OR '.join(visible)})")
    if filters.category:
        parameters["category"] = filters.category
        conditions.append(f"{CVAT_CATEGORY} = {{category:String}}")
    if filters.actor is not None:
        parameters["actor"] = filters.actor
        conditions.append("user_id = {actor:UInt64}")
    if filters.job is not None:
        parameters["job"] = filters.job
        conditions.append("job_id = {job:UInt64}")
    if filters.cursor is not None:
        parameters["cursor_at"] = filters.cursor[0].astimezone(datetime_timezone.utc).isoformat()
        parameters["cursor_key"] = filters.cursor[1][1:]
        conditions.append(cursor_sql(filters.cursor, "cvat", "timestamp", "key",
            "parseDateTime64BestEffort({cursor_at:String}, 6, 'UTC')", "{cursor_key:String}"))
    result = event_query(f"""SELECT timestamp, scope, obj_name, obj_id, obj_val, count, task_id, job_id, user_id,
            user_name, remote_addr, payload, {CVAT_CATEGORY} AS category, {CVAT_KEY} AS key
        FROM events WHERE {' AND '.join(conditions)}
        ORDER BY timestamp DESC, key DESC LIMIT {{limit:UInt32}}""", parameters, subject="audit trail")
    entries = []
    for (at, scope_name, obj_name, obj_id, obj_val, count, task_id, job_id, user_id, user_name, remote_addr,
            payload, category, key) in result.result_rows:
        try:
            extra = json.loads(payload) if payload else {}
        except ValueError:
            extra = {}
        entity = scope_name.partition(":")[2]
        target = f"job #{job_id}" if entity in ("shapes", "tracks", "tags") and job_id else \
            f"{entity} #{obj_id}" if obj_id else entity
        detail = cvat_detail(scope_name, obj_name, obj_id, obj_val, count, extra if isinstance(extra, dict) else {})
        if task_id:
            detail["task_id"] = task_id
        entries.append(AuditEntry(key=f"c{key}", at=at if at.tzinfo else at.replace(tzinfo=datetime_timezone.utc),
            source="cvat", category=category, action=scope_name, actor_id=user_id, actor_name=user_name or "",
            job_id=job_id, target=target, detail=detail, ip=remote_addr,
            user_agent=str(extra.get("user_agent", "")) if isinstance(extra, dict) else ""))
    return entries


READERS = {"partner": partner_rows, "review": review_rows, "hub": hub_rows, "cvat": cvat_rows}


def audit_feed(scope: Scope, filters: Filters) -> tuple[list[AuditEntry], str | None, list[str]]:
    """Merge the sources; each returns at most `limit + 1` rows, so a longer merge means more pages."""
    collected: list[AuditEntry] = []
    unavailable: list[str] = []
    for source in PREFIX:
        try:
            collected.extend(READERS[source](scope, filters))
        except ActivityUnavailableError:
            unavailable.append(source)
    collected.sort(key=lambda entry: (entry.at, entry.key), reverse=True)
    page = collected[:filters.limit]
    names = {pk: " ".join(part for part in (first, last) if part) or username
        for pk, username, first, last in get_user_model().objects.filter(
            pk__in={person for entry in page for person in (entry.actor_id, entry.subject_id) if person}
        ).values_list("pk", "username", "first_name", "last_name")}
    for entry in page:
        # Current account names first; snapshots cover accounts deleted since.
        entry.actor_name = names.get(entry.actor_id, entry.actor_name) if entry.actor_id else entry.actor_name
        entry.subject_name = names.get(entry.subject_id, "") if entry.subject_id else ""
        if not scope.sensitive:
            entry.ip, entry.user_agent = None, ""
    more = len(collected) > filters.limit
    return page, encode_cursor(page[-1]) if more and page else None, unavailable


class AuditQuery(serializers.Serializer):
    start = serializers.DateTimeField(required=False)
    end = serializers.DateTimeField(required=False)
    category = serializers.ChoiceField(choices=CATEGORIES, required=False)
    actor = serializers.IntegerField(min_value=1, required=False)
    job = serializers.IntegerField(min_value=1, required=False)
    cursor = serializers.CharField(max_length=200, required=False)
    limit = serializers.IntegerField(min_value=1, max_value=200, default=50)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        end = attrs.get("end") or timezone.now()
        start = attrs.get("start") or end - timedelta(days=7)
        if start >= end:
            raise ValidationError({"start": "Start must be before end"})
        if end - start > MAX_WINDOW:
            raise ValidationError({"start": "Choose a window of at most one year"})
        return {**attrs, "start": start, "end": end}


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def audit_logs(request: Request) -> Response:
    query = AuditQuery(data=request.query_params)
    query.is_valid(raise_exception=True)
    values = query.validated_data
    scope = viewer_scope(request)
    filters = Filters(start=values["start"], end=values["end"], category=values.get("category"),
        actor=values.get("actor"), job=values.get("job"), limit=values["limit"],
        cursor=decode_cursor(values["cursor"]) if values.get("cursor") else None)
    items, cursor, unavailable = audit_feed(scope, filters)
    return Response({"items": [item.model_dump(mode="json") for item in items], "next_cursor": cursor,
        "unavailable": unavailable, "scope": "all" if scope.everything else "partner" if scope.partner_id else
        "team" if scope.jobs else "self"})


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def audit_people(request: Request) -> Response:
    """Choices for the person filter, limited to the people the viewer may see."""
    scope = viewer_scope(request)
    users = get_user_model().objects.order_by("username")
    if not scope.everything:
        users = users.filter(pk__in=scope.people)
    return Response([{"id": user_id, "name": name} for user_id, name in users.values_list("pk", "username")[:2000]])
