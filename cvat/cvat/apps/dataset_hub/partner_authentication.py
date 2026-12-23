"""API authentication that refuses partner and annotator accounts, which may only sign in on the page.

REST framework imports these classes while its own modules are still loading, so nothing here may import views.
"""

from typing import Any

from rest_framework.authentication import TokenAuthentication
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request

from cvat.apps.access_tokens.authentication import AccessTokenAuthentication
from cvat.apps.iam.authentication import BasicAuthenticationEx

MESSAGE = "Tài khoản này chỉ được dùng bằng trình duyệt thông thường. Công cụ tự động và trình duyệt AI bị chặn."


def _refuse_restricted(request: Request, result: tuple[Any, Any] | None, method: str) -> tuple[Any, Any] | None:
    from cvat.apps.dataset_hub.viewing_guard import restricted_account
    if result is not None and restricted_account(result[0].pk):
        # The view may run in a transaction that this refusal rolls back; the middleware writes the audit row.
        request._request.hub_refused_automation = (result[0].pk, method)
        raise PermissionDenied(MESSAGE)
    return result


class HubTokenAuthentication(TokenAuthentication):
    def authenticate(self, request: Request) -> tuple[Any, Any] | None:
        return _refuse_restricted(request, super().authenticate(request), "token")


class HubAccessTokenAuthentication(AccessTokenAuthentication):
    def authenticate(self, request: Request) -> tuple[Any, Any] | None:
        return _refuse_restricted(request, super().authenticate(request), "access_token")


class HubBasicAuthentication(BasicAuthenticationEx):
    def authenticate(self, request: Request) -> tuple[Any, Any] | None:
        return _refuse_restricted(request, super().authenticate(request), "password_header")
