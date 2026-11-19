"""Write side of the Hub audit trail for actions handled by Django.

`record` inserts into the caller's transaction, so a rolled-back action leaves no audit row and a
committed one always has its row. Categories match the read side in `audit_views`.
"""

from ipaddress import ip_address
from typing import Any, Literal

from django.contrib.auth import get_user_model
from django.http import HttpRequest
from rest_framework.request import Request

from cvat.apps.engine.models import HubAuditEvent
from cvat.apps.events.event import get_remote_addr

Category = Literal["auth", "data", "labels", "review", "access", "workflow", "system"]
RETENTION_DAYS = 365


def client_ip(request: HttpRequest | Request | None) -> str | None:
    """First valid address from the proxy-aware CVAT resolver."""
    if request is None:
        return None
    for candidate in (get_remote_addr(request) or "").split(","):
        try:
            return str(ip_address(candidate.strip()))
        except ValueError:
            continue
    return None


def user_name(user_id: int | None) -> str:
    if user_id is None:
        return ""
    user = get_user_model().objects.filter(pk=user_id).only("username", "first_name", "last_name").first()
    if user is None:
        return ""
    return " ".join(part for part in (user.first_name, user.last_name) if part) or user.username


def record(
    request: HttpRequest | Request | None, category: Category, action: str, *,
    actor_id: int | None = None, subject_id: int | None = None, partner_id: int | None = None,
    job_id: int | None = None, target: str = "", detail: dict[str, Any] | None = None,
) -> HubAuditEvent:
    """Append one audit row. The actor defaults to the authenticated request user."""
    user = getattr(request, "user", None)
    if actor_id is None and user is not None and user.is_authenticated:
        actor_id = user.pk
    headers = getattr(request, "META", {}) if request is not None else {}
    return HubAuditEvent.objects.create(
        category=category, action=action, actor_id=actor_id, actor_name=user_name(actor_id),
        subject_id=subject_id, partner_id=partner_id, job_id=job_id, target=target[:200],
        detail=detail or {}, ip=client_ip(request), user_agent=str(headers.get("HTTP_USER_AGENT", ""))[:300],
    )


def connect_auth_signals() -> None:
    """Sign-in history: password and SSO logins both go through `django.contrib.auth.login`."""
    from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed

    def logged_in(sender: object, request: HttpRequest, user: Any, **_: object) -> None:
        record(request, "auth", "auth.login", actor_id=user.pk, subject_id=user.pk, target=user.username)

    def logged_out(sender: object, request: HttpRequest, user: Any, **_: object) -> None:
        if user is not None:
            record(request, "auth", "auth.logout", actor_id=user.pk, subject_id=user.pk, target=user.username)

    def login_failed(sender: object, credentials: dict[str, Any], request: HttpRequest | None = None, **_: object) -> None:
        # Django masks secrets in `credentials`; only the submitted identifier is kept.
        name = str(credentials.get("username") or credentials.get("email") or "")[:150]
        known = get_user_model().objects.filter(username=name).values_list("pk", flat=True).first() if name else None
        record(request, "auth", "auth.login_failed", subject_id=known, target=name)

    # Closures die with this call unless the signal holds them strongly.
    user_logged_in.connect(logged_in, weak=False, dispatch_uid="hub_audit_login")
    user_logged_out.connect(logged_out, weak=False, dispatch_uid="hub_audit_logout")
    user_login_failed.connect(login_failed, weak=False, dispatch_uid="hub_audit_login_failed")


def changes(before: dict[str, Any], after: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Per-field `{before, after}` for the fields whose value changed."""
    return {key: {"before": before.get(key), "after": value} for key, value in after.items() if before.get(key) != value}


def purge_expired() -> None:
    """Periodic job: drop audit rows past retention in both the Django and Hub stores."""
    from django.utils import timezone
    from datetime import timedelta
    from storage_api.app import app as hub_application

    # One spare day keeps the cutoff behind the guard's calendar "1 year" in leap years.
    cutoff = timezone.now() - timedelta(days=RETENTION_DAYS + 1)
    HubAuditEvent.objects.filter(at__lt=cutoff).delete()
    hub_application.state.storage.database.purge_audit_before(cutoff)
