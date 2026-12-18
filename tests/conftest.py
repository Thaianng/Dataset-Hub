"""Make repository and Dataset Hub modules available to tests."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

HUB_ROOT = ROOT / "cvat" / "cvat" / "apps" / "dataset_hub"

for path in (ROOT, HUB_ROOT):
    path_str = str(path)
    if path_str not in sys.path:
        sys.path.insert(0, path_str)


import functools
import inspect
from urllib.parse import urlsplit

import pytest

# Tests write and delete real objects. They may only reach the throwaway MinIO of a test stack, never the shared
# Viettel bucket: on 2026-11-17 partner tests run with production S3 settings left 336 objects in vtsai-datalake.
LOCAL_S3_HOSTS = frozenset({"minio", "hubtest-minio", "localhost", "127.0.0.1", "::1", "host.docker.internal"})


def local_s3_endpoint(endpoint: str | None) -> bool:
    """An empty endpoint means real AWS S3, so it is not local either."""
    return bool(endpoint) and urlsplit(endpoint).hostname in LOCAL_S3_HOSTS


def guard_s3_connector() -> None:
    try:
        from storage_api.s3 import S3Connector
    except ImportError:  # unit-test environments without boto3 never open S3
        return
    original = S3Connector.__init__
    if getattr(original, "local_s3_only", False):
        return
    signature = inspect.signature(original)

    @functools.wraps(original)
    def guarded(self, *args, **kwargs):
        arguments = signature.bind_partial(self, *args, **kwargs).arguments
        internal, public = arguments.get("internal_endpoint"), arguments.get("public_endpoint")
        if not local_s3_endpoint(internal) or (public is not None and not local_s3_endpoint(public)):
            raise RuntimeError(
                f"Tests may only use the test stack's MinIO, not {internal or 'AWS S3'} (bucket "
                f"{arguments.get('bucket')!r}). Run them in hubtest-server, whose S3 settings point at http://minio:9000.")
        original(self, *args, **kwargs)

    guarded.local_s3_only = True
    S3Connector.__init__ = guarded


def pytest_configure(config):
    guard_s3_connector()


@pytest.fixture
def no_workforce_quota():
    """For live tests that activate the global quota themselves; restores the previous quota afterwards."""
    from workforce_quota import workforce_quota

    with workforce_quota(active=False):
        yield


@pytest.fixture
def active_workforce_quota():
    """For live tests of behaviour that needs an active global quota; restores the previous state afterwards."""
    from workforce_quota import workforce_quota

    with workforce_quota(active=True):
        yield
