import json
import logging
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LandingTarget:
    landing_key: str
    original_name: str
    url: str
    headers: dict[str, str]


@dataclass(frozen=True)
class IngestItem:
    item_index: int
    landing_key: str
    original_name: str
    original_path: str | None
    status: Literal["new", "duplicate_in_batch", "duplicate_in_lake", "quarantined"]
    content_sha256: str | None
    alias_id: UUID | None
    error: str | None


def retry_delay_seconds(attempt: int) -> float:
    return float(min(2 ** (attempt - 1), 30))


def validate_json_object(value: object, context: str) -> dict[str, object]:
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise RuntimeError(f"JSON value must be an object: context={context!r}, value={value!r}")
    return value


class StorageApiError(RuntimeError):
    """An HTTP failure with enough context for callers to distinguish conflicts."""
    def __init__(self, method: str, path: str, status: int, body: str):
        self.status = status
        self.path = path
        super().__init__(f"Storage API {method} {path} failed: status={status}, response={body!r}")


class StorageProtocolError(RuntimeError):
    pass


def decode_response(content: bytes, content_type: str, method: str, path: str, status: int, secret: str | None) -> object:
    text = content.decode("utf-8", errors="replace")
    detail = text.replace(secret, "<redacted>") if secret else text
    if "application/json" not in content_type and "+json" not in content_type:
        raise StorageProtocolError(f"Storage API {method} {path} returned non-JSON: status={status}, "
            f"content_type={content_type!r}, response={detail[:1000]!r}. Check the API URL and server readiness.")
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise StorageProtocolError(f"Storage API {method} {path} returned invalid JSON: status={status}, "
            f"response={detail[:1000]!r}") from error


class StorageApiConnector:
    def __init__(self, base_url: str, max_attempts: int, api_key: str | None = None) -> None:
        self._base_url = base_url.rstrip("/")
        self._max_attempts = max_attempts
        # None hợp lệ chỉ khi gọi route công khai (/health) hoặc route
        # nội bộ dùng X-Service-Key riêng (script đó tự thêm header, không đi
        # qua connector này) — mọi route end-user khác sẽ nhận 401 nếu thiếu.
        self._api_key = api_key

    def _auth_headers(self) -> dict[str, str]:
        return {"X-API-Key": self._api_key} if self._api_key else {}

    def post(self, path: str, payload: Mapping[str, object]) -> dict[str, object]:
        return self._write_json("POST", path, payload)

    def patch(self, path: str, payload: Mapping[str, object]) -> dict[str, object]:
        return self._write_json("PATCH", path, payload)

    def _write_json(self, method: Literal["POST", "PATCH"], path: str, payload: Mapping[str, object]) -> dict[str, object]:
        url = f"{self._base_url}{path}"
        body = json.dumps(payload).encode("utf-8")
        last_error: Exception | None = None
        for attempt in range(1, self._max_attempts + 1):
            request = urllib.request.Request(
                url=url,
                data=body,
                method=method,
                headers={"Content-Type": "application/json", **self._auth_headers()},
            )
            try:
                # Commit đọc và probe từng ảnh nên chậm hơn presign nhiều.
                with urllib.request.urlopen(request, timeout=600) as response:
                    decoded = decode_response(response.read(), response.headers.get("Content-Type", ""), method, path, response.status, self._api_key)
                    return validate_json_object(decoded, f"{method} {path}")
            except urllib.error.HTTPError as error:
                response_body = error.read().decode("utf-8", errors="replace")
                if self._api_key:
                    response_body = response_body.replace(self._api_key, "<redacted>")
                failure = StorageApiError(method, path, error.code, response_body[:2000])
                if error.code not in {429, 502, 503, 504}:
                    raise failure from error
                last_error = failure
            except (TimeoutError, urllib.error.URLError) as error:
                last_error = error

            logger.warning(
                "Storage API request failed and will be retried",
                extra={"attempt": attempt, "attempts": self._max_attempts, "method": method, "path": path, "error": str(last_error)},
            )
            if attempt < self._max_attempts:
                time.sleep(retry_delay_seconds(attempt))
        if last_error is None:
            raise RuntimeError(
                f"Storage API request exhausted retries without an error: path={path!r}"
            )
        raise last_error

    def get_required(self, path: str) -> dict[str, object]:
        """Như get_optional, nhưng 404 là lỗi thật (vd version không tồn tại
        khi caller đã tự xác nhận tên/số version trước đó) chứ không phải
        "chưa đăng ký, việc bình thường" như require_dataset()."""
        response = self.get_optional(path)
        if response is None:
            raise RuntimeError(f"Storage API returned 404: path={path!r}")
        return response

    def get_list(self, path: str) -> list[dict[str, object]]:
        """Cho endpoint trả JSON array thẳng (vd /v1/datasets/{id}/versions
        -> list[VersionResponse]), không bọc trong {"items": [...]}."""
        decoded = self._get_json(path)
        if not isinstance(decoded, list) or not all(isinstance(item, dict) for item in decoded):
            raise RuntimeError(f"GET {path} did not return a JSON array of objects: value={decoded!r}")
        return decoded

    def get_optional(self, path: str) -> dict[str, object] | None:
        decoded = self._get_json(path)
        return None if decoded is None else validate_json_object(decoded, f"GET {path}")

    def _get_json(self, path: str) -> object | None:
        url = f"{self._base_url}{path}"
        last_error: Exception | None = None
        for attempt in range(1, self._max_attempts + 1):
            request = urllib.request.Request(url=url, method="GET", headers=self._auth_headers())
            try:
                with urllib.request.urlopen(request, timeout=120) as response:
                    return decode_response(response.read(), response.headers.get("Content-Type", ""), "GET", path, response.status, self._api_key)
            except urllib.error.HTTPError as error:
                response_body = error.read().decode("utf-8", errors="replace")
                if self._api_key:
                    response_body = response_body.replace(self._api_key, "<redacted>")
                if error.code == 404:
                    return None
                failure = StorageApiError("GET", path, error.code, response_body[:2000])
                if error.code not in {429, 502, 503, 504}:
                    raise failure from error
                last_error = failure
            except (TimeoutError, urllib.error.URLError) as error:
                last_error = error
            logger.warning(
                "Storage API request failed and will be retried",
                extra={"attempt": attempt, "attempts": self._max_attempts, "path": path, "error": str(last_error)},
            )
            if attempt < self._max_attempts:
                time.sleep(retry_delay_seconds(attempt))
        if last_error is None:
            raise RuntimeError(
                f"Storage API request exhausted retries without an error: path={path!r}"
            )
        raise last_error

    def require_dataset(self, dataset_id: UUID) -> dict[str, object]:
        response = self.get_optional(f"/v1/datasets/{str(dataset_id)}")
        if response is None:
            raise RuntimeError(
                "dataset must be registered before upload: "
                f"dataset_id={str(dataset_id)!r}, endpoint='/v1/datasets'"
            )
        returned_id = response.get("dataset_id")
        if returned_id != str(dataset_id):
            raise RuntimeError(
                "Storage API returned the wrong dataset: "
                f"requested_dataset_id={str(dataset_id)!r}, returned_dataset_id={returned_id!r}"
            )
        return response


def parse_landing_targets(response: Mapping[str, object]) -> list[LandingTarget]:
    raw_items = response.get("items")
    if not isinstance(raw_items, list):
        raise RuntimeError(f"presign response has no items list: response={response!r}")
    targets: list[LandingTarget] = []
    for raw_item in raw_items:
        item = validate_json_object(raw_item, "presign item")
        landing_key = item.get("landing_key")
        original_name = item.get("original_name")
        url = item.get("url")
        raw_headers = item.get("headers")
        if (
            not isinstance(landing_key, str)
            or not isinstance(original_name, str)
            or not isinstance(url, str)
            or not isinstance(raw_headers, dict)
        ):
            raise RuntimeError(f"presign item is invalid: item={item!r}")
        headers = {
            str(key): str(value)
            for key, value in raw_headers.items()
            if isinstance(key, str) and isinstance(value, str)
        }
        if len(headers) != len(raw_headers):
            raise RuntimeError(f"presign headers must contain strings: headers={raw_headers!r}")
        targets.append(
            LandingTarget(
                landing_key=landing_key,
                original_name=original_name,
                url=url,
                headers=headers,
            )
        )
    return targets


def parse_ingest_items(response: Mapping[str, object]) -> list[IngestItem]:
    raw_items = response.get("items")
    if not isinstance(raw_items, list):
        raise RuntimeError(f"ingest response has no items list: response={response!r}")
    items: list[IngestItem] = []
    valid_statuses = {"new", "duplicate_in_batch", "duplicate_in_lake", "quarantined"}
    for raw_item in raw_items:
        item = validate_json_object(raw_item, "ingest item")
        item_index = item.get("item_index")
        landing_key = item.get("landing_key")
        original_name = item.get("original_name")
        original_path = item.get("original_path")
        item_status = item.get("status")
        content_sha256 = item.get("content_sha256")
        alias_id_value = item.get("alias_id")
        error = item.get("error")
        if (
            not isinstance(item_index, int)
            or not isinstance(landing_key, str)
            or not isinstance(original_name, str)
            or original_path is not None and not isinstance(original_path, str)
            or not isinstance(item_status, str)
            or item_status not in valid_statuses
            or content_sha256 is not None and not isinstance(content_sha256, str)
            or alias_id_value is not None and not isinstance(alias_id_value, str)
            or error is not None and not isinstance(error, str)
        ):
            raise RuntimeError(f"ingest item is invalid: item={item!r}")
        if content_sha256 is not None and (
            len(content_sha256) != 64
            or any(character not in "0123456789abcdef" for character in content_sha256)
        ):
            raise RuntimeError(f"ingest content hash is invalid: item={item!r}")
        items.append(
            IngestItem(
                item_index=item_index,
                landing_key=landing_key,
                original_name=original_name,
                original_path=original_path,
                status=item_status,
                content_sha256=content_sha256,
                alias_id=None if alias_id_value is None else UUID(alias_id_value),
                error=error,
            )
        )
    return items
