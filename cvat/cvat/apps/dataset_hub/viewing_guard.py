"""Limits how partner and annotator accounts may read job images and labels.

Between 2026-12-06 and 2026-12-23 ten partner accounts pulled original images straight from the data API with
scripts. Three rules apply to those accounts:

- the annotation page only ever asks for the copy prepared for viewing, so the original is refused;
- images or labels read from several jobs while the page reports no on-screen action for a while mean nobody is looking;
- more images in a short time than any person has ever opened is a bulk download.

Breaking one of the last two pauses image viewing for the account, writes an audit row and tells the Hub
administrators, who may lift the pause early. The thresholds come from replaying six weeks of production reads:
the busiest person opened 44 chunks in ten minutes and 104 in an hour.

State lives in Redis, shared by every server process. Losing it only ends the current pauses.
"""

import json
import time
from datetime import datetime, timezone
from typing import Any

from django.contrib.auth import get_user_model
from django.core.cache import caches
from django.http import HttpRequest
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from cvat.apps.dataset_hub import audit
from cvat.apps.engine.models import HubPartnerMember, HubWorkNotification, Job

IMAGE_TYPES = frozenset({"chunk", "frame"})
LABELS = "annotations"  # counts towards the jobs read, not towards the images
UNATTENDED_JOBS = 5
UNATTENDED_SECONDS = 10 * 60
BURST_SECONDS, BURST_ITEMS = 10 * 60, 60
HOUR_SECONDS, HOUR_ITEMS = 60 * 60, 120
PAUSE_SECONDS = 60 * 60
MEMORY_SECONDS = 24 * 60 * 60

# Sent by the page without anybody touching it, so they prove nothing.
PASSIVE_SCOPES = frozenset({"send:exception", "debug:info"})

ORIGINAL_REFUSED = "Tài khoản này không được tải ảnh gốc."
PAUSED = "Tài khoản tạm dừng xem ảnh vì có dấu hiệu tải ảnh tự động. Liên hệ quản trị viên Dataset Hub để mở lại."
REASONS = {
    "unattended": "Đọc ảnh của nhiều job mà không có thao tác nào trên trang",
    "bulk": "Tải ảnh nhanh hơn mức một người có thể xem",
    "automation": "Mở job bằng trình duyệt do phần mềm điều khiển",
}

LOCKS = "hub:viewing:locks"


def _redis() -> Any:
    return caches["default"]._cache.get_client(None, write=True)


def _keys(user_id: int) -> tuple[str, str]:
    return f"hub:viewing:{user_id}:jobs", f"hub:viewing:{user_id}:items"


def restricted_account(user_id: int) -> bool:
    """Annotators and partner members; never Hub administrators or the Hub's own data staff."""
    from cvat.apps.iam.dataset_hub_permissions import account_type
    kind = account_type(user_id)
    if kind is not None:
        return kind == "annotator" or (kind != "admin_hub" and HubPartnerMember.objects.filter(user_id=user_id).exists())
    return HubPartnerMember.objects.filter(user_id=user_id, user__is_superuser=False).exists()


def current_lock(user_id: int) -> dict[str, Any] | None:
    raw = _redis().hget(LOCKS, str(user_id))
    if raw is None:
        return None
    lock = json.loads(raw)
    if lock["until"] <= time.time():
        _redis().hdel(LOCKS, str(user_id))
        return None
    return lock


def pause(request: HttpRequest | Request, reason: str, job: Job | None, detail: dict[str, Any]) -> None:
    """Stop image viewing for the calling account and tell the administrators, once per pause."""
    from cvat.apps.dataset_hub.work_notifications import hub_administrators, notify_people
    user_id, now = request.user.pk, time.time()
    client = _redis()
    if current_lock(user_id) is not None or not client.hsetnx(
        LOCKS, str(user_id), json.dumps({"reason": reason, "at": now, "until": now + PAUSE_SECONDS})):
        return
    client.delete(*_keys(user_id))
    partner = HubPartnerMember.objects.filter(user_id=user_id).values_list("partner_id", flat=True).first()
    audit.record(request, "access", "screen.view_paused", subject_id=user_id, partner_id=partner,
        job_id=job.pk if job is not None else None, target=request.user.username,
        detail={"reason": reason, "minutes": PAUSE_SECONDS // 60, **detail})
    if job is not None:
        notify_people(job, user_id, hub_administrators(), HubWorkNotification.Kind.VIEW_PAUSED, None, None, REASONS[reason])


def refusal(request: Request, job: Job | None, resource: str, data_type: str | None, quality: str, item: str | None) -> str | None:
    """Why this read of images or labels must be refused, or None after counting it.

    The caller returns the refusal instead of raising it, so the audit row is never rolled back with the request.
    """
    if data_type not in {*IMAGE_TYPES, LABELS} or not restricted_account(request.user.pk):
        return None
    user_id = request.user.pk
    if current_lock(user_id) is not None:
        return PAUSED
    if quality == "original":
        return ORIGINAL_REFUSED
    now = time.time()
    jobs, items = _keys(user_id)
    pipe = _redis().pipeline()
    pipe.zadd(jobs, {resource: now}, nx=True)
    pipe.expire(jobs, MEMORY_SECONDS)
    pipe.zcard(jobs)
    pipe.zrange(jobs, 0, 0, withscores=True)
    if data_type in IMAGE_TYPES:
        pipe.zadd(items, {f"{resource}:{data_type}:{item}": now})
    pipe.expire(items, HOUR_SECONDS)
    pipe.zremrangebyscore(items, 0, now - HOUR_SECONDS)
    pipe.zcard(items)
    pipe.zcount(items, now - BURST_SECONDS, "+inf")
    results = pipe.execute()
    unseen, first, hour, burst = results[2], results[3][0][1], results[-2], results[-1]
    if unseen >= UNATTENDED_JOBS and now - first >= UNATTENDED_SECONDS:
        pause(request, "unattended", job, {"jobs": unseen, "span_minutes": int((now - first) // 60)})
        return PAUSED
    if burst >= BURST_ITEMS or hour >= HOUR_ITEMS:
        pause(request, "bulk", job, {"items_10_minutes": burst, "items_hour": hour})
        return PAUSED
    return None


def note_activity(user_id: int, scopes: set[str]) -> None:
    """The page reported something a person did, so the jobs read so far were looked at."""
    if scopes - PASSIVE_SCOPES:
        _redis().delete(_keys(user_id)[0])


class ViewPause(serializers.Serializer):
    user_id = serializers.IntegerField()
    name = serializers.CharField()
    reason = serializers.CharField()
    paused_at = serializers.DateTimeField()
    until = serializers.DateTimeField()


class ViewPauses(serializers.Serializer):
    items = ViewPause(many=True)


def _require_administrator(request: Request) -> None:
    from cvat.apps.dataset_hub.partner_views import administrator
    if not administrator(request):
        raise PermissionDenied("Hub administrator access is required")


@extend_schema(operation_id="view_pauses", responses=ViewPauses)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def view_pauses(request: Request) -> Response:
    """Accounts whose image viewing is paused right now, the latest first."""
    _require_administrator(request)
    now = time.time()
    locks = {int(key): json.loads(value) for key, value in _redis().hgetall(LOCKS).items()}
    active = sorted(((user, lock) for user, lock in locks.items() if lock["until"] > now), key=lambda row: -row[1]["at"])
    names = dict(get_user_model().objects.filter(pk__in=[user for user, _ in active]).values_list("pk", "username"))
    return Response({"items": [{
        "user_id": user, "name": names[user], "reason": lock["reason"],
        "paused_at": datetime.fromtimestamp(lock["at"], timezone.utc).isoformat(),
        "until": datetime.fromtimestamp(lock["until"], timezone.utc).isoformat(),
    } for user, lock in active if user in names]})


@extend_schema(operation_id="view_pause_lift", request=None, responses={204: None})
@api_view(["DELETE"])
@permission_classes([IsAuthenticated])
def lift_view_pause(request: Request, user_id: int) -> Response:
    _require_administrator(request)
    if current_lock(user_id) is None:
        raise NotFound("Image viewing is not paused for this account")
    _redis().hdel(LOCKS, str(user_id))
    _redis().delete(*_keys(user_id))
    partner = HubPartnerMember.objects.filter(user_id=user_id).values_list("partner_id", flat=True).first()
    audit.record(request, "access", "screen.view_resumed", subject_id=user_id, partner_id=partner,
        target=audit.user_name(user_id))
    return Response(status=204)
