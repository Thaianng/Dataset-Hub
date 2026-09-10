"""Authentication path classification must reject lookalike prefixes.

Phần cuối file kiểm một thứ khác: route mà CLI thật sự gọi phải nhận được
X-API-Key. Xếp nhầm một route vào SERVICE_PATH_PREFIXES không làm test phân
loại nào đỏ — nó chỉ làm client thật 401, và đó đã là chuyện xảy ra thật với
/v1/uploads/presign.
"""

import ast
from pathlib import Path

import pytest

from storage_api.app import (
    DUAL_AUTH_PATH_PREFIXES,
    PUBLIC_PATH_PREFIXES,
    SERVICE_PATH_PREFIXES,
    path_matches_scope,
)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/health", True),
        ("/health/readiness", True),
        ("/healthcheck", False),
        ("/v1/labelstudio/media", True),
        ("/v1/labelstudio/media/abc", True),
        ("/v1/labelstudio/media-private", False),
        ("/docs/oauth2-redirect", True),
        ("/docs-private", False),
        ("/openapi.json", True),
        ("/openapi.json.backup", False),
    ],
)
def test_public_path_scope(path: str, expected: bool) -> None:
    assert path_matches_scope(path, PUBLIC_PATH_PREFIXES) is expected


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/v1/ingest/sources/claim", True),
        ("/v1/ingest/sources/claim-next", True),
        ("/v1/ingest/sources/source-id/items/1/commit-label", True),
        ("/v1/ingest/sources-malicious/source-id", False),
        # presign KHÔNG còn service-only: CLI nạp hàng loạt gọi nó bằng
        # X-API-Key của người chạy, xem DUAL_AUTH_PATH_PREFIXES.
        ("/v1/uploads/presign", False),
        ("/v1/annotations/presign", False),
    ],
)
def test_service_path_scope(path: str, expected: bool) -> None:
    assert path_matches_scope(path, SERVICE_PATH_PREFIXES) is expected


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/v1/ingest/commit", True),
        ("/v1/ingest/commit-batch", False),
        ("/v1/uploads/presign", True),
        ("/v1/uploads/presigned", False),
        ("/v1/annotations/presign", True),
        ("/v1/annotations/presigned", False),
        ("/v1/uploads/direct", False),
    ],
)
def test_dual_auth_path_scope(path: str, expected: bool) -> None:
    assert path_matches_scope(path, DUAL_AUTH_PATH_PREFIXES) is expected


def test_scopes_do_not_overlap() -> None:
    """Một path rơi vào đúng một nhóm. Middleware xét public -> service -> dual
    theo thứ tự, nên một path nằm ở hai nhóm sẽ im lặng chạy theo nhóm đầu."""
    for prefix in DUAL_AUTH_PATH_PREFIXES:
        assert not path_matches_scope(prefix, SERVICE_PATH_PREFIXES), prefix
        assert not path_matches_scope(prefix, PUBLIC_PATH_PREFIXES), prefix
    for prefix in SERVICE_PATH_PREFIXES:
        assert not path_matches_scope(prefix.rstrip("/"), PUBLIC_PATH_PREFIXES), prefix


def cli_request_paths() -> set[str]:
    """Path /v1/... xuất hiện dưới dạng string literal trong storage_client/.

    Mọi request ở đó đi qua StorageApiConnector, vốn CHỈ gắn X-API-Key
    (storage_client/api.py::_auth_headers) — không có đường nào gửi
    X-Service-Key. Quét literal thay vì liệt kê tay để route mới thêm vào CLI
    cũng được kiểm.
    """
    paths: set[str] = set()
    for source_file in sorted(Path(__file__).resolve().parent.parent.glob("cvat/cvat/apps/dataset_hub/storage_client/*.py")):
        tree = ast.parse(source_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if node.value.startswith("/v1/"):
                    paths.add(node.value)
    return paths


def test_cli_only_calls_routes_that_accept_an_api_key() -> None:
    assert cli_request_paths(), "không tìm thấy path nào trong storage_client — test hỏng"
    for path in sorted(cli_request_paths()):
        assert not path_matches_scope(path, SERVICE_PATH_PREFIXES), (
            f"{path}: CLI gọi route này nhưng nó đòi X-Service-Key mà "
            "StorageApiConnector không bao giờ gửi — client sẽ 401"
        )
