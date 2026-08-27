import json
import logging
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping

logger = logging.getLogger(__name__)


class NifiApiConnector:
    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        max_attempts: int,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._username = username
        self._password = password
        self._max_attempts = max_attempts
        self._ssl_context = ssl._create_unverified_context()
        self._token: str | None = None

    def authenticate(self) -> None:
        body = urllib.parse.urlencode(
            {"username": self._username, "password": self._password}
        ).encode("utf-8")
        request = urllib.request.Request(
            url=f"{self._base_url}/access/token",
            data=body,
            method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        with urllib.request.urlopen(
            request,
            timeout=30,
            context=self._ssl_context,
        ) as response:
            token = response.read().decode("utf-8")
        if not token:
            raise RuntimeError("NiFi authentication returned an empty token")
        self._token = token

    def request(
        self,
        method: str,
        path: str,
        payload: Mapping[str, object] | None,
    ) -> dict[str, object]:
        if self._token is None:
            raise RuntimeError("NiFi API request attempted before authentication")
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
                with urllib.request.urlopen(
                    request,
                    timeout=60,
                    context=self._ssl_context,
                ) as response:
                    decoded: object = json.loads(response.read())
                    return require_object(decoded, f"{method} {path}")
            except urllib.error.HTTPError as error:
                response_body = error.read().decode("utf-8", errors="replace")
                if error.code < 500 and error.code != 409:
                    raise RuntimeError(
                        "NiFi API rejected request: "
                        f"method={method}, path={path!r}, status={error.code}, "
                        f"response={response_body!r}"
                    ) from error
                last_error = RuntimeError(
                    "NiFi API transient failure: "
                    f"method={method}, path={path!r}, status={error.code}, "
                    f"response={response_body!r}"
                )
            except (TimeoutError, urllib.error.URLError) as error:
                last_error = error
            logger.warning(
                "NiFi API request failed and will be retried",
                extra={
                    "attempt": attempt,
                    "attempts": self._max_attempts,
                    "method": method,
                    "path": path,
                },
            )
            if attempt < self._max_attempts:
                time.sleep(float(min(2 ** (attempt - 1), 30)))
        if last_error is None:
            raise RuntimeError(
                f"NiFi API request exhausted retries without an error: method={method}, path={path!r}"
            )
        raise last_error


def require_object(value: object, context: str) -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise RuntimeError(f"NiFi response must be an object: context={context!r}, value={value!r}")
    return value


def require_list(value: object, context: str) -> list[object]:
    if not isinstance(value, list):
        raise RuntimeError(f"NiFi response must be a list: context={context!r}, value={value!r}")
    return value


def component_id(entity: Mapping[str, object], context: str) -> str:
    component = require_object(entity.get("component"), context)
    identifier = component.get("id")
    if not isinstance(identifier, str):
        raise RuntimeError(f"NiFi component has no ID: context={context!r}, entity={entity!r}")
    return identifier


def entity_version(entity: Mapping[str, object], context: str) -> int:
    revision = require_object(entity.get("revision"), context)
    version = revision.get("version")
    if not isinstance(version, int):
        raise RuntimeError(f"NiFi entity revision is invalid: context={context!r}")
    return version
