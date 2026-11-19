"""Exercise retries and in-progress results against disposable PostgreSQL, S3 and the authenticated API."""

import io
import os
from datetime import UTC, datetime
from uuid import uuid4

import boto3
import httpx
import pytest
from PIL import Image
from psycopg.types.json import Jsonb

from storage_api.auth import hash_api_key
from storage_api.database import DatabaseConnector
from storage_api.deps import StorageContext
from storage_api.iceberg import IcebergConnector, sql_catalog
from storage_api.ivp import InferResult, PredictedRegion
from storage_api.models import PrelabelEndpointConfig, VersionSelector
from storage_api.prelabel_endpoint import PrelabelPreviewRow, finish_preview, save_preview
from storage_api.prelabel_batches import commit_prelabel_batches
from storage_api.prelabel_worker import _finalize_run, _publish_prelabel_results
from storage_api.s3 import S3Connector
from storage_api.settings import Settings


def retry_test_storage(database_url: str, endpoint: str) -> StorageContext:
    settings = Settings(
        database_url=database_url, database_pool_min_size=1, database_pool_max_size=6,
        s3_internal_endpoint=endpoint, s3_public_endpoint=endpoint, s3_access_key_id="isolated-test",
        s3_secret_access_key="isolated-test-secret", s3_region="us-east-1", s3_addressing_style="path",
        s3_bucket="prelabel-test", s3_key_prefix="", presigned_url_ttl_seconds=300, ingest_workers=1,
        max_image_bytes=1048576, max_annotation_bytes=1048576, max_pdf_bytes=1048576,
        max_concurrent_uploads=1, max_direct_upload_files=10, max_direct_upload_bytes=1048576,
        prelabel_concurrency=1, pii_scan_model_url="http://localhost:1", pii_scan_model_token="isolated-test",
        internal_service_key="isolated-test-service-key", storage_api_internal_url="http://localhost:1",
    )
    database = DatabaseConnector(database_url, 1, 6)
    database.open()
    s3 = S3Connector(internal_endpoint=endpoint, public_endpoint=endpoint, access_key_id="isolated-test",
        secret_access_key="isolated-test-secret", region="us-east-1", addressing_style="path", bucket="prelabel-test",
        key_prefix="", presigned_url_ttl_seconds=300, max_pool_connections=4)
    iceberg = IcebergConnector(sql_catalog(database_url=database_url, warehouse="s3://prelabel-test/warehouse",
        s3_endpoint=endpoint, access_key_id="isolated-test", secret_access_key="isolated-test-secret",
        region="us-east-1", addressing_style="path"))
    return StorageContext(settings, database, s3, iceberg)


@pytest.mark.skipif(not all(os.environ.get(name) for name in ["PRELABEL_FAILURES_TEST_DATABASE_URL",
    "PRELABEL_FAILURES_TEST_URL", "PRELABEL_RETRY_TEST_S3_ENDPOINT"]), reason="Requires disposable Hub API, PostgreSQL and S3")
def test_retry_changes_parameters_preserves_versions_and_exposes_incremental_results(monkeypatch: pytest.MonkeyPatch) -> None:
    import hashlib

    storage = retry_test_storage(os.environ["PRELABEL_FAILURES_TEST_DATABASE_URL"], os.environ["PRELABEL_RETRY_TEST_S3_ENDPOINT"])
    database = storage.database
    owner, viewer, outsider, dataset, source = [uuid4() for _ in range(5)]
    keys = {user: f"dh_{uuid4().hex}" for user in [owner, viewer, outsider]}
    config = PrelabelEndpointConfig(preset=None, url="http://localhost:1", model="chandra", task="object-detection",
        prompt="Detect boxes", max_tokens=8192, temperature=0)
    result = InferResult(text="[]", elapsed_ms=12,
        regions=[PredictedRegion(label="Paragraph", bbox_2d=[100, 100, 800, 700], text="Stored content")])
    s3 = boto3.client("s3", endpoint_url=os.environ["PRELABEL_RETRY_TEST_S3_ENDPOINT"],
        aws_access_key_id="isolated-test", aws_secret_access_key="isolated-test-secret", region_name="us-east-1")
    hashes: list[str] = []
    try:
        with database.comparison_connection() as connection:
            for person, key in keys.items():
                connection.execute("INSERT INTO users(user_id,display_name,api_key_hash,is_admin) VALUES(%s,%s,%s,%s)",
                    (person, str(person), hash_api_key(key), person == owner))
            connection.execute("INSERT INTO datasets(dataset_id,owner_id,slug,pretty_name) VALUES(%s,%s,%s,%s)",
                (dataset, owner, str(dataset), "Prelabel retry integration"))
            connection.execute("INSERT INTO dataset_members(dataset_id,user_id,role,added_by) VALUES(%s,%s,'viewer',%s)",
                (dataset, viewer, owner))
            connection.execute("INSERT INTO prelabel_runs(run_id,dataset_id,status,n_total,n_done,n_failed,created_by,endpoint_config) "
                "VALUES(%s,%s,'failed',5,2,3,'integration',%s)", (source, dataset, Jsonb(config.model_dump(mode="json"))))
            for index in range(5):
                content = io.BytesIO()
                Image.new("RGB", (64, 48), (index * 40, uuid4().int % 256, uuid4().int % 256)).save(content, format="PNG")
                raw = content.getvalue()
                digest = hashlib.sha256(raw).hexdigest()
                hashes.append(digest)
                key = f"fixtures/{dataset}/{digest}.png"
                s3.put_object(Bucket="prelabel-test", Key=key, Body=raw, ContentType="image/png")
                connection.execute("INSERT INTO blobs(content_sha256,kind,s3_bucket,s3_key,size_bytes,mime,status,ingest_date) "
                    "VALUES(%s,'image','prelabel-test',%s,%s,'image/png','active',current_date)", (bytes.fromhex(digest), key, len(raw)))
                connection.execute("INSERT INTO images(content_sha256,width,height,channels,phash64) VALUES(%s,64,48,3,0)", (bytes.fromhex(digest),))
                connection.execute("INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,original_name,landing_key,batch_id,ingest_date) "
                    "VALUES(%s,%s,%s,'integration',%s,%s,'integration',current_date)", (uuid4(), bytes.fromhex(digest), dataset, f"ảnh-{index}.png", key))
                stored_key = f"fixtures/{dataset}/{digest}.json"
                if index < 2:
                    storage.s3.put_landing(stored_key, result.model_dump_json().encode(), "application/json")
                connection.execute("INSERT INTO prelabel_run_items(run_id,content_sha256,original_name,width,height,status,retry_count,error_msg,completed_at,result_landing_key) "
                    "VALUES(%s,%s,%s,64,48,%s,3,%s,clock_timestamp(),%s)",
                    (source, digest, f"ảnh-{index}.png", "done" if index < 2 else "failed", None if index < 2 else "max_tokens exceeded", stored_key if index < 2 else None))
        resume_path = f"/v1/prelabel/runs/{source}/resume"
        with httpx.Client(base_url=os.environ["PRELABEL_FAILURES_TEST_URL"], timeout=20) as client:
            assert client.post(resume_path, headers={"X-API-Key": keys[viewer]}).status_code == 403
            response = client.post(resume_path, headers={"X-API-Key": keys[owner]})
            assert response.status_code == 200 and response.json()["status"] == "merging", response.text
            assert client.post(resume_path, headers={"X-API-Key": keys[owner]}).status_code == 409
        assert database.claim_prelabel_items(source, 5, 900) == []
        database.finish_prelabel_run(source, "failed", None, None, "Publication failed before restart")

        monkeypatch.setattr("storage_api.prelabel_batches.BATCH_ASSETS", 1)
        rows = database.done_prelabel_items(source)
        batch_ids = commit_prelabel_batches(database, storage.s3, source, database.prelabel_run(source), rows,
                                            "object-detection", storage.settings.max_annotation_bytes)
        assert len(set(batch_ids)) == 2
        assert commit_prelabel_batches(database, storage.s3, source, database.prelabel_run(source), rows,
                                       "object-detection", storage.settings.max_annotation_bytes) == batch_ids
        with database.comparison_connection() as connection:
            assert connection.execute(
                "SELECT count(*) FROM annotation_sets WHERE dataset_id=%s AND discarded_at IS NULL", (dataset,),
            ).fetchone()[0] == 0
        database.save_prelabel_annotation_batches(source, batch_ids)
        _publish_prelabel_results(database, storage.s3, storage.settings, source, storage.iceberg)
        before = database.prelabel_run(source)
        assert before["status"] == "done", before
        old_version = database.version_by_dataset(dataset, before["dataset_version"])
        assert old_version["selector"]["prelabel_annotation_set_ids"] == [str(value) for value in batch_ids]
        with database.comparison_connection() as connection:
            assert connection.execute(
                "SELECT count(*) FROM annotation_sets WHERE annotation_set_id=ANY(%s) AND discarded_at IS NULL",
                (batch_ids,),
            ).fetchone()[0] == 2
        pages = database.stream_members_for_annotation_sets(
            VersionSelector(dataset_id=dataset), database.sequence_watermark(), batch_ids, 2,
        )
        assert {identifier for page in pages for _, _, ids, _ in page for identifier in ids} == set(batch_ids)
        summary_path = f"/v1/datasets/{dataset}/workspace/summary"
        with httpx.Client(base_url=os.environ["PRELABEL_FAILURES_TEST_URL"], headers={"X-API-Key": keys[owner]}, timeout=20) as client:
            response = client.post(summary_path, json={"hashes": hashes[:2], "version": None})
            assert response.status_code == 200, response.text
            assert {row["content_sha256"]: row["label_count"] for row in response.json()} == {
                digest: 1 for digest in hashes[:2]
            }
        with database.comparison_connection() as connection:
            connection.execute("UPDATE image_aliases SET discarded_at=clock_timestamp() WHERE dataset_id=%s AND content_sha256=%s",
                (dataset, bytes.fromhex(hashes[4])))

        def preview_for(configured: PrelabelEndpointConfig, digest: str) -> str:
            preview = PrelabelPreviewRow(preview_id=uuid4(), dataset_id=dataset, actor_id=owner,
                content_sha256=digest, config=configured, result=None, status="pending", error_msg=None, created_at=datetime.now(UTC))
            save_preview(database._pool, preview)
            finish_preview(database._pool, preview.preview_id, result)
            return str(preview.preview_id)

        headers = {"X-API-Key": keys[owner]}
        with httpx.Client(base_url=os.environ["PRELABEL_FAILURES_TEST_URL"], headers=headers, timeout=60) as client:
            path = f"/v1/prelabel/runs/{source}/retry"
            changed = config.model_copy(update={"max_tokens": 16384})
            preview_id = preview_for(changed, hashes[2])
            for person, status in [(viewer, 403), (outsider, 403)]:
                assert client.post(path, json={"preview_id": preview_id}, headers={"X-API-Key": keys[person]}).status_code == status
            wrong_sample = preview_for(changed, hashes[0])
            assert client.post(path, json={"preview_id": wrong_sample}).status_code == 409
            wrong_task = preview_for(changed.model_copy(update={"task": "text-detection"}), hashes[2])
            assert client.post(path, json={"preview_id": wrong_task}).status_code == 409
            response = client.post(path, json={"preview_id": preview_id})
            assert response.status_code == 201, response.text
            retried = response.json()
            run_id = retried["run_id"]
            assert retried["retry_of_run_id"] == str(source)
            assert (retried["n_total"], retried["n_done"], retried["n_failed"]) == (4, 2, 0)
            assert retried["endpoint_config"]["max_tokens"] == 16384
            assert client.post(path, json={"preview_id": preview_id}).json()["run_id"] == run_id
            assert client.post(path, json={"preview_id": preview_for(changed, hashes[3])}).status_code == 409
            page = client.get(f"/v1/prelabel/runs/{run_id}/results?limit=1&offset=0").json()
            assert page["total"] == 2 and len(page["items"]) == 1
            assert client.get(f"/v1/prelabel/runs/{run_id}/results/{hashes[0]}").json()["regions"] == result.model_dump(mode="json")["regions"]
            assert client.get(f"/v1/prelabel/runs/{run_id}/results/{hashes[2]}").status_code == 404
            assert client.get(f"/v1/prelabel/runs/{run_id}/results?limit=101&offset=0").status_code == 422
            assert client.get(f"/v1/prelabel/runs/{run_id}/results?limit=50&offset=0", headers={"X-API-Key": keys[viewer]}).status_code == 200
            assert client.get(f"/v1/prelabel/runs/{run_id}/results/{hashes[0]}", headers={"X-API-Key": keys[outsider]}).status_code == 403

            from uuid import UUID
            retried_id = UUID(run_id)
            assert client.post(f"/v1/prelabel/runs/{run_id}/pause").status_code == 200
            assert client.post(f"/v1/prelabel/runs/{run_id}/resume").status_code == 200
            claimed = database.claim_prelabel_items(retried_id, 10, 900)
            assert {item["content_sha256"] for item in claimed} == set(hashes[2:4])
            new_key = f"fixtures/{dataset}/retried.json"
            storage.s3.put_landing(new_key, result.model_dump_json().encode(), "application/json")
            database.mark_prelabel_item_done(retried_id, hashes[2], new_key)
            assert client.get(f"/v1/prelabel/runs/{run_id}/results?limit=50&offset=0").json()["total"] == 3
            for attempt in range(3):
                database.mark_prelabel_item_failed(retried_id, hashes[3], "endpoint unavailable")
                remaining = database.claim_prelabel_items(retried_id, 10, 900)
                assert len(remaining) == (1 if attempt < 2 else 0)
            assert database.mark_prelabel_run_merging(retried_id)
            retry_batches = commit_prelabel_batches(database, storage.s3, retried_id,
                database.prelabel_run(retried_id), database.done_prelabel_items(retried_id),
                "object-detection", storage.settings.max_annotation_bytes)
            assert len(retry_batches) == 3
            response = client.post(summary_path, json={"hashes": hashes[:4], "version": None})
            assert response.status_code == 200, response.text
            assert {row["content_sha256"]: row["label_count"] for row in response.json()} == {
                digest: int(index < 2) for index, digest in enumerate(hashes[:4])
            }
            database.save_prelabel_annotation_batches(retried_id, retry_batches)
            _finalize_run(database, storage.s3, storage.settings, retried_id, storage.iceberg)
            response = client.post(summary_path, json={"hashes": hashes[:4], "version": None})
            assert response.status_code == 200, response.text
            assert {row["content_sha256"]: row["label_count"] for row in response.json()} == {
                digest: int(index < 3) for index, digest in enumerate(hashes[:4])
            }
            after = database.prelabel_run(retried_id)
            assert after["status"] == "done" and after["n_failed"] == 1, after
            assert database.prelabel_run(source) == before
            assert database.version_by_dataset(dataset, before["dataset_version"]) == old_version
            assert after["dataset_version"] != before["dataset_version"]
    finally:
        database.close()
