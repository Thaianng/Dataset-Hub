"""Exercise the durable portal queue with real S3 images and a native CVAT import worker."""

import io
import os
from uuid import uuid4
from PIL import Image
from rest_framework.test import APIClient
from cvat.apps.engine.models import Job
from storage_api.cvat_provision_worker import advance
from storage_api.deps import StorageContext
from storage_api.ingest import run_batch
from storage_api.models import CommitItem, IngestCommitRequest


def verify_provision(storage: StorageContext, dataset, reviewer: APIClient, engagement_id: int, annotator_id: int) -> None:
    assert "partner_review_metadata_test" in storage.settings.database_url
    assert storage.s3.raw_root.startswith("partner-release-test/")
    items = []
    for index in range(4):
        output = io.BytesIO()
        Image.new("RGB", (48, 48), (index * 40, 125, 61)).save(output, format="PNG")
        key = f"{storage.s3.raw_root}portal/{uuid4().hex}.png"
        storage.s3.put_landing(key, output.getvalue(), "image/png")
        items.append(CommitItem(landing_key=key, original_name=f"portal-{index}.png"))
    report = run_batch(storage.s3, storage.database, IngestCommitRequest(batch_id=uuid4().hex,
        dataset_id=dataset, source_system="test", items=items), 1, 1000000)
    assert all(item.content_sha256 is not None for item in report.items), report
    original_prefix = os.environ["S3_KEY_PREFIX"]
    os.environ["S3_KEY_PREFIX"] = "partner-release-test/"
    try:
        for _ in range(2):
            advance(storage, dataset)
        with storage.database.comparison_connection() as db:
            state, error = db.execute("SELECT state,error FROM cvat_provision_runs WHERE dataset_id=%s", (dataset,)).fetchone()
        assert state == "completed", (state, error)
        tasks = storage.database.cvat_tasks(dataset)
        assert len(tasks) == 2 and all(task.ready for task in tasks), tasks
        jobs = list(Job.objects.filter(segment__task_id__in=[task.task_id for task in tasks]))
        assert len(jobs) == 2 and sum(job.segment.stop_frame - job.segment.start_frame + 1 for job in jobs) == 4
        assert all(job.assignee_id is None for job in jobs)
        response = reviewer.post(f"/api/dataset-hub/v1/engagements/{engagement_id}",
            {"job_id": jobs[0].pk, "user_id": annotator_id}, format="json")
        assert response.status_code == 200, response.content
        jobs[0].refresh_from_db()
        assert jobs[0].assignee_id == annotator_id
        print("PASS: real S3 images -> durable partner queue -> two ready CVAT jobs -> reviewer assignment")
    finally:
        os.environ["S3_KEY_PREFIX"] = original_prefix
