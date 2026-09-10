"""Client HTTP thuần cho Keycloak Admin REST API — không thêm dependency
(requests) chỉ để chạy 1 lần lúc bootstrap, theo đúng style
cvat/cvat/apps/dataset_hub/dataset_hub_tools/nifi_bootstrap/api.py."""

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping

logger = logging.getLogger(__name__)


class KeycloakApiConnector:
    def __init__(self, base_url: str, admin_username: str, admin_password: str, max_attempts: int) -> None:
        self._base_url = base_url.rstrip("/")
        self._admin_username = admin_username
        self._admin_password = admin_password
        self._max_attempts = max_attempts
        self._token: str | None = None

    def authenticate(self) -> None:
        """Đăng nhập vào realm `master` bằng client mặc định `admin-cli` —
        chuẩn Keycloak cho script vận hành, không cần tạo client riêng trước."""
        body = urllib.parse.urlencode(
            {
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": self._admin_username,
                "password": self._admin_password,
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            url=f"{self._base_url}/realms/master/protocol/openid-connect/token",
            data=body,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
        token = payload.get("access_token")
        if not token:
            raise RuntimeError("Keycloak admin authentication returned no access_token")
        self._token = token

    def request(
        self,
        method: str,
        path: str,
        payload: Mapping[str, object] | list[object] | None,
        ok_statuses: tuple[int, ...] = (200, 201, 204),
    ) -> tuple[int, dict[str, object] | list[object] | None, dict[str, str]]:
        """Trả (status, body_json_or_None, response_headers). Header cần cho
        Location (tạo realm/client/user trả 201 + Location, không trả body)."""
        if self._token is None:
            raise RuntimeError("Keycloak API request attempted before authenticate()")
        body = None if payload is None else json.dumps(payload).encode("utf-8")
        last_error: Exception | None = None
        for attempt in range(1, self._max_attempts + 1):
            request = urllib.request.Request(
                url=f"{self._base_url}{path}",
                data=body,
                method=method,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Content-Type": "application/json",
                },
            )
            try:
                with urllib.request.urlopen(request, timeout=30) as response:
                    status = response.status
                    headers = dict(response.headers.items())
                    raw = response.read()
                    parsed = json.loads(raw) if raw else None
                if status not in ok_statuses:
                    raise RuntimeError(f"unexpected status: method={method}, path={path}, status={status}")
                return status, parsed, headers
            except urllib.error.HTTPError as error:
                # 409 (đã tồn tại — realm/client/user trùng tên) không phải lỗi
                # tạm thời, không đáng retry, và bootstrap phải idempotent.
                if error.code == 409:
                    return error.code, None, {}
                last_error = error
                logger.warning(
                    "Keycloak API request failed",
                    extra={"method": method, "path": path, "attempt": attempt, "status": error.code},
                )
            except (urllib.error.URLError, TimeoutError) as error:
                last_error = error
                logger.warning(
                    "Keycloak API request failed",
                    extra={"method": method, "path": path, "attempt": attempt, "error": str(error)},
                )
            if attempt < self._max_attempts:
                time.sleep(min(2**attempt, 30))
        raise RuntimeError(f"Keycloak API request exhausted retries: method={method}, path={path}") from last_error
