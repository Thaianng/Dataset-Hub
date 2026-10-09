"""Exercise real S3 multipart ZIP output and cleanup after integrity failures."""

import hashlib
import io
import json
import os
import zipfile
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from storage_api.dataset_export_plan import ExportFile, ExportPlan
from storage_api.dataset_zip import PART_BYTES, build_zip
from storage_api.errors import ObjectMissingError
from storage_api.s3 import S3Connector
from storage_api.settings import load_settings


@pytest.mark.skipif(os.environ.get("HUB_ZIP_S3_TEST") != "1",reason="Requires configured live S3")
def test_multipart_zip_and_failed_checksum_cleanup() -> None:
    settings = load_settings()
    s3 = S3Connector(internal_endpoint=settings.s3_internal_endpoint,public_endpoint=settings.s3_public_endpoint,
        access_key_id=settings.s3_access_key_id,secret_access_key=settings.s3_secret_access_key,
        region=settings.s3_region,addressing_style=settings.s3_addressing_style,bucket=settings.s3_bucket,
        key_prefix=settings.s3_key_prefix,presigned_url_ttl_seconds=settings.presigned_url_ttl_seconds,max_pool_connections=4)
    identifier = uuid4()
    source = f"{s3.raw_root}landing/zip-smoke-{identifier}.bin"
    output = f"{s3.curated_root}exports/zip-smoke-{identifier}.zip"
    failed = f"{s3.curated_root}exports/zip-smoke-{identifier}-failed.zip"
    data = bytes(range(256))*((PART_BYTES+1024*1024)//256)
    digest = hashlib.sha256(data).hexdigest()
    item = ExportFile(path="images/multipart.bin",original_name="multipart.bin",original_path=None,
        content_sha256=digest,size_bytes=len(data),s3_bucket=s3.bucket,s3_key=source,
        annotation_set_id=None,task=None,annotation_format=None,references=[])
    plan = ExportPlan(dataset_id=identifier,pretty_name="ZIP multipart integration",dataset_version=None,
        working_revision=0,created_at=datetime.now(UTC),files=[item])
    progress: list[tuple[int,int]] = []
    try:
        s3.put_landing(source,data,"application/octet-stream")
        size = build_zip(s3,output,plan,lambda files,size: progress.append((files,size)))
        assert size > PART_BYTES
        assert s3.object_size(s3.bucket,output) == size
        assert progress[-1] == (1,len(data))
        assert s3.find_multipart(s3.bucket,output) is None
        with zipfile.ZipFile(io.BytesIO(s3.read_range(s3.bucket,output,0,size))) as archive:
            assert archive.testzip() is None
            assert archive.read(item.path) == data
            manifest = json.loads(archive.read("manifest.json"))
            assert manifest["files"][0]["content_sha256"] == digest
        invalid = plan.model_copy(update={"files":[item.model_copy(update={"content_sha256":"0"*64})]})
        with pytest.raises(ValueError,match="Checksum không khớp"):
            build_zip(s3,failed,invalid,lambda files,size: None)
        assert s3.find_multipart(s3.bucket,failed) is None
        with pytest.raises(ObjectMissingError):
            s3.object_size(s3.bucket,failed)
    finally:
        for key in (source,output,failed):
            upload = s3.find_multipart(s3.bucket,key)
            if upload is not None:
                s3.abort_multipart(s3.bucket,key,upload)
            s3.delete_object(key)
