"""Exercise the durable portal queue with real S3 images and a native CVAT import worker."""

import io
import os
import time
from uuid import uuid4
from PIL import Image
from rest_framework.test import APIClient
from cvat.apps.engine.models import Job
from storage_api.cvat_provision_worker import advance
from storage_api.deps import StorageContext
from storage_api.ingest import run_batch
from storage_api.models import CommitItem, IngestCommitRequest
from storage_api.cvat_client import configured_cvat


def settle(storage: StorageContext, dataset) -> tuple[str, str | None]:
    """Advance the provision run until it leaves the queue. advance() skips while the server's synchronizer
    holds the dataset lock (one task at a time), so retry at once: the server's own provisioner, which polls
    every 2 s with another S3 prefix, must not take the run first."""
    deadline = time.monotonic() + 60
    while True:
        advance(storage, dataset)
        with storage.database.comparison_connection() as db:
            state, error = db.execute("SELECT state,error FROM cvat_provision_runs WHERE dataset_id=%s", (dataset,)).fetchone()
        if state not in ("queued", "running") or time.monotonic() > deadline:
            return state, error
        time.sleep(0.02)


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
        state, error = settle(storage, dataset)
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
        options = reviewer.get(f"/api/dataset-hub/v1/engagements/{engagement_id}/label-options")
        assert options.status_code == 200, options.content
        assert "paragraph" in options.data["configured_labels"] and not options.data["has_annotation_sources"]
        output = io.BytesIO()
        Image.new("RGB", (48, 48), (0, 0, 255)).save(output, format="PNG")
        key = f"{storage.s3.raw_root}portal/{uuid4().hex}.png"
        storage.s3.put_landing(key, output.getvalue(), "image/png")
        report = run_batch(storage.s3, storage.database, IngestCommitRequest(batch_id=uuid4().hex,
            dataset_id=dataset, source_system="test", items=[CommitItem(landing_key=key, original_name="new-page.png")]),
            1, 1000000)
        assert all(item.content_sha256 is not None for item in report.items), report
        # The synchronizer holds the dataset lock for tens of seconds per saved task on production. Queuing must
        # not wait for it (it used to time out after 10 s with 409), and a second request must not replace the run.
        held = storage.database.try_acquire_dataset_version_lock(dataset)
        assert held is not None
        try:
            started = time.monotonic()
            response = reviewer.post(f"/api/dataset-hub/v1/engagements/{engagement_id}/provision",
                {"task": "object-detection", "labels": [], "target_jobs": 1}, format="json")
            assert response.status_code == 202, response.content
            assert time.monotonic() - started < 5
            again = reviewer.post(f"/api/dataset-hub/v1/engagements/{engagement_id}/provision",
                {"task": "object-detection", "labels": [], "target_jobs": 2}, format="json")
            assert again.status_code == 409 and b"already queued" in again.content, again.content
        finally:
            storage.database.release_dataset_version_lock(held, dataset)
        assert settle(storage, dataset)[0] == "completed"
        tasks = storage.database.cvat_tasks(dataset)
        assert len(tasks) == 3 and all(task.ready for task in tasks), tasks
        for task in tasks:
            annotations = configured_cvat().request("GET", f"tasks/{task.task_id}/annotations", None).json()
            assert not annotations["shapes"] and not annotations["tags"] and not annotations["tracks"]
            assert "paragraph" in {label.name for label in configured_cvat().labels(task.task_id)}
        # Fixed job size: take only jobs x images now and leave the rest pending for a later run.
        items = []
        for index in range(5):
            output = io.BytesIO()
            Image.new("RGB", (48, 48), (index * 30, 60, 200)).save(output, format="PNG")
            key = f"{storage.s3.raw_root}portal/{uuid4().hex}.png"
            storage.s3.put_landing(key, output.getvalue(), "image/png")
            items.append(CommitItem(landing_key=key, original_name=f"trial-{index}.png"))
        report = run_batch(storage.s3, storage.database, IngestCommitRequest(batch_id=uuid4().hex,
            dataset_id=dataset, source_system="test", items=items), 1, 1000000)
        assert all(item.content_sha256 is not None for item in report.items), report
        before = len(storage.database.cvat_tasks(dataset))

        def run_fixed(jobs: int, size: int) -> list:
            response = reviewer.post(f"/api/dataset-hub/v1/engagements/{engagement_id}/provision",
                {"task": "object-detection", "labels": [], "target_jobs": jobs, "images_per_job": size}, format="json")
            assert response.status_code == 202, response.content
            state, error = settle(storage, dataset)
            assert state == "completed", (state, error)
            return storage.database.cvat_tasks(dataset)

        tasks = run_fixed(2, 2)
        fresh = tasks[before:]
        assert len(fresh) == 2 and [len(storage.database.cvat_task_assets(task.task_id)) for task in fresh] == [2, 2], fresh
        assert len(storage.database.cvat_pending_assets(dataset, "object-detection", 100)) == 1
        tasks = run_fixed(3, 2)
        assert len(tasks) == before + 3 and len(storage.database.cvat_task_assets(tasks[-1].task_id)) == 1, tasks
        assert storage.database.cvat_pending_assets(dataset, "object-detection", 100) == []
        print("PASS: fixed job size creates jobs x images and leaves the remainder for the next run")

        print("PASS: real S3 images -> durable partner queue -> two ready CVAT jobs -> reviewer assignment")
        print("PASS: new unlabeled image reuses existing project classes without creating image annotations")
    finally:
        os.environ["S3_KEY_PREFIX"] = original_prefix
