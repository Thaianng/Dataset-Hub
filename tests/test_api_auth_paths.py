"""Authentication path classification must reject lookalike prefixes."""

import pytest

from storage_api.app import PUBLIC_PATH_PREFIXES, SERVICE_PATH_PREFIXES, path_matches_scope


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/health", True),
        ("/health/readiness", True),
        ("/healthcheck", False),
        ("/viewer", True),
        ("/viewer-private", False),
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
        ("/v1/uploads/presign", True),
        ("/v1/uploads/presigned", False),
    ],
)
def test_service_path_scope(path: str, expected: bool) -> None:
    assert path_matches_scope(path, SERVICE_PATH_PREFIXES) is expected
