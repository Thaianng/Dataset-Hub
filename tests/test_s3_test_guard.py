"""Tests must never write to the shared Viettel bucket; conftest refuses any S3 endpoint but local MinIO."""
import pytest

S3 = pytest.importorskip("storage_api.s3")


def connector(endpoint, public="same", bucket="hubtest"):
    return S3.S3Connector(internal_endpoint=endpoint, public_endpoint=endpoint if public == "same" else public,
        access_key_id="test", secret_access_key="test", region="us-east-1", addressing_style="path",
        bucket=bucket, key_prefix="guard-test/", presigned_url_ttl_seconds=60, max_pool_connections=1)


@pytest.mark.parametrize("endpoint", ["https://os-north-1.viettelcloud.vn", None, "", "https://s3.amazonaws.com"])
def test_refuses_remote_or_aws_endpoints(endpoint):
    with pytest.raises(RuntimeError, match="only use the test stack's MinIO"):
        connector(endpoint, bucket="vtsai-datalake")


def test_refuses_remote_public_endpoint():
    with pytest.raises(RuntimeError):
        connector("http://minio:9000", public="https://os-north-1.viettelcloud.vn")


def test_allows_local_minio():
    assert connector("http://minio:9000").bucket == "hubtest"
    assert connector("http://127.0.0.1:9000", public=None).bucket == "hubtest"
