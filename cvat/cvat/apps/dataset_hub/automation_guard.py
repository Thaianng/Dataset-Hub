"""Partner and annotator accounts work in a browser: no API tokens, no password headers, no scripts, no AI browsers.

The User-Agent is only a claim, so this stops the tools that name themselves. Some cloud agents, such as ChatGPT's
browser, look like Chrome there but sign every request (https://datatracker.ietf.org/wg/webbotauth/about/); saying so
is enough to be refused, so the signature itself is not checked. `viewing_guard` watches what the rest actually do. Other accounts keep every way of signing in.
"""

import re
from collections.abc import Callable, Mapping
from datetime import timedelta
from typing import Any

from django.contrib.auth import logout
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils import timezone
from drf_spectacular.authentication import BasicScheme

from cvat.apps.dataset_hub import audit
from cvat.apps.dataset_hub.partner_authentication import MESSAGE
from cvat.apps.dataset_hub.viewing_guard import restricted_account
from cvat.apps.engine.models import HubAuditEvent, HubPartnerMember

ACTION = "access.automation_blocked"
QUIET = timedelta(minutes=10)
LOGIN_PATH = re.compile(r"/api/auth/login/?")

# Every browser starts its User-Agent with "Mozilla/"; Opera Mini still starts with "Opera/".
BROWSER = re.compile(r"(Mozilla|Opera)/")
AUTOMATION = re.compile(
    r"Antigravity|PerchAI|Headless|Electron/|Playwright|Puppeteer|Selenium|PhantomJS|Cypress|Claude|Anthropic"
    r"|ChatGPT|OpenAI|GPTBot|OAI-|Perplexity|Comet/|Cursor/|Windsurf|Manus|Browser-?Use|Devin", re.IGNORECASE)


def automated_client(user_agent: str) -> bool:
    return BROWSER.match(user_agent) is None or AUTOMATION.search(user_agent) is not None


def declared_agent(headers: Mapping[str, Any]) -> str | None:
    """The agent a request names outside its User-Agent, if any."""
    signer = headers.get("HTTP_SIGNATURE_AGENT", "").strip()
    if signer:
        return signer[:200]
    if "web-bot-auth" in headers.get("HTTP_SIGNATURE_INPUT", ""):
        return "web-bot-auth"
    brands = headers.get("HTTP_SEC_CH_UA", "")
    return brands[:200] if AUTOMATION.search(brands) else None


class HubBasicAuthenticationScheme(BasicScheme):
    target_class = "cvat.apps.dataset_hub.partner_authentication.HubBasicAuthentication"


def _record(request: HttpRequest, user_id: int, method: str) -> None:
    """One audit row per account and method every ten minutes; a script retries far more often."""
    if HubAuditEvent.objects.filter(action=ACTION, actor_id=user_id, detail__method=method,
        at__gte=timezone.now() - QUIET).exists():
        return
    agent = declared_agent(request.META)
    partner = HubPartnerMember.objects.filter(user_id=user_id).values_list("partner_id", flat=True).first()
    audit.record(request, "access", ACTION, actor_id=user_id, subject_id=user_id, partner_id=partner,
        target=request.path[:200], detail={"method": method} | ({"agent": agent} if agent else {}))


class AutomationGuardMiddleware:
    """Must be listed after AuthenticationMiddleware."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if not request.path.startswith("/api/"):
            return self.get_response(request)
        automated = automated_client(request.META.get("HTTP_USER_AGENT", "")) or declared_agent(request.META) is not None
        if automated and request.user.is_authenticated and restricted_account(request.user.pk):
            return self._refuse(request, request.user.pk, "session")
        response = self.get_response(request)
        refused = getattr(request, "hub_refused_automation", None)
        if refused is not None:
            _record(request, *refused)
        elif automated and LOGIN_PATH.fullmatch(request.path) and request.user.is_authenticated \
                and restricted_account(request.user.pk):
            user_id = request.user.pk
            logout(request)
            return self._refuse(request, user_id, "login")
        return response

    @staticmethod
    def _refuse(request: HttpRequest, user_id: int, method: str) -> HttpResponse:
        _record(request, user_id, method)
        return JsonResponse({"detail": MESSAGE}, status=403, json_dumps_params={"ensure_ascii": False})
