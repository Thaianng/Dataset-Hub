"""Exercise full-dataset provisioning against real CVAT, S3 and the active quota."""

import hashlib
import io
import os
import secrets
import time
from uuid import uuid4

import django
import pytest
import psycopg
import requests
from PIL import Image, ImageDraw

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token
from cvat.apps.engine.models import HubAllocation, HubWorkforceLimit, Job
from storage_api.auth import hash_api_key
from storage_api.cvat_content import ensure_content_attributes
from storage_api.cvat_client import configured_cvat
from storage_api.cvat_annotations import frame_hash
from storage_api.settings import load_settings


def check(response: requests.Response, code: int) -> requests.Response:
    assert response.status_code == code, f"{response.status_code}: {response.text}"
    return response


def enqueue(root: str, headers: dict[str, str], body: dict[str, object]) -> None:
    for attempt in range(10):
        response = requests.post(root + "/cvat/provision-all", headers=headers, json=body, timeout=30)
        if response.status_code != 409 or not any(message in response.text for message in (
            "Dataset is being updated or versioned", "Dataset đang đồng bộ",
        )):
            check(response, 202)
            return
        print(f"Dataset sync holds its lock; retrying enqueue ({attempt + 1}/10)")
        time.sleep(2)
    check(response, 202)


def check_saved_labels(root: str, headers: dict[str, str], annotator: dict[str, str],
        reviewer: dict[str, str], job: Job, dataset: str) -> None:
    """Save through native CVAT and verify working and frozen Hub labels on S3."""
    base = "http://cvat-server:8080"
    job_url = f"{base}/api/jobs/{job.pk}"
    client = configured_cvat()
    attribute = ensure_content_attributes(job.segment.task_id, {"object"})["object"]
    label = next(value for value in client.labels(job.segment.task_id) if value.name == "object")
    annotations_url = job_url + "/annotations"
    native = check(requests.get(annotations_url, headers=annotator, timeout=30), 200).json()
    generation = check(requests.get(annotations_url, headers=annotator, timeout=30), 200).headers["X-Hub-Generation"]
    shapes = [{"type": "rectangle", "frame": frame, "label_id": label.id,
        "points": [1, 1, 10, 10], "occluded": False, "outside": False, "z_order": 0,
        "rotation": 0, "attributes": [{"spec_id": attribute, "value": f"<table><tr><td>page-{frame}</td></tr></table>"}]}
        for frame in range(2)]
    payload = {"version": native["version"], "shapes": shapes, "tracks": [], "tags": []}
    check(requests.patch(annotations_url, headers={**annotator, "X-Hub-Generation": "-1"},
        params={"action": "create"}, json=payload, timeout=30), 409)
    check(requests.patch(annotations_url, headers={**annotator, "X-Hub-Generation": generation},
        params={"action": "create"}, json=payload, timeout=30), 200)
    check(requests.patch(job_url, headers=annotator, json={"state": "in progress"}, timeout=30), 200)
    sync_url = f"{base}/api/dataset-hub/v1/cvat/tasks/{job.segment.task_id}/sync"
    deadline = time.monotonic() + 120
    while True:
        status = check(requests.get(sync_url, headers=headers, timeout=30), 200).json()
        if status["state"] == "synced":
            break
        assert time.monotonic() < deadline, status
        time.sleep(2)
    meta = client.request("GET", f"tasks/{job.segment.task_id}/data/meta", None).json()
    image_url = root + "/workspace/images/" + frame_hash(meta["frames"][0]["name"])
    selection = {"version": None, "revision": None, "history_cursor": None}
    working = check(requests.post(image_url, headers=headers, json=selection, timeout=30), 200).json()
    assert working["labels"][0]["label"]["annotations"][0]["text"] == shapes[0]["attributes"][0]["value"]
    detail_before = check(requests.get(root, headers=headers, timeout=30), 200).json()
    staged_id = uuid4()
    database_url = load_settings().database_url
    try:
        with psycopg.connect(database_url) as connection:
            connection.execute("""INSERT INTO annotation_sets(annotation_set_id,dataset_id,content_sha256,task,
                annotation_format,media_type,source_system,original_name,landing_key,created_by,metadata,discarded_at,asset_reference_count,supersedes)
                SELECT %s,dataset_id,content_sha256,task,annotation_format,media_type,source_system,
                original_name,%s,created_by,metadata || '{"cvat_pending_snapshot":true}'::jsonb,now(),asset_reference_count,annotation_set_id
                FROM annotation_sets WHERE annotation_set_id=%s""",
                (staged_id, f"test-pending/{staged_id}", working["labels"][0]["annotation_set_id"]))
            connection.execute("""INSERT INTO annotation_set_assets(annotation_set_id,asset_index,content_sha256)
                SELECT %s,asset_index,content_sha256 FROM annotation_set_assets WHERE annotation_set_id=%s""",
                (staged_id, working["labels"][0]["annotation_set_id"]))
        detail_pending = check(requests.get(root, headers=headers, timeout=30), 200).json()
        # Other jobs may finish syncing concurrently; staging must never reduce coverage.
        assert detail_pending["n_labeled_assets"] >= detail_before["n_labeled_assets"], (detail_before, detail_pending)
        pending = check(requests.post(image_url, headers=headers, json=selection, timeout=30), 200).json()
        assert str(staged_id) not in {entry["annotation_set_id"] for entry in pending["history"]}
        assert pending["labels"] == working["labels"]
        activity = check(requests.get(root + "/activity", headers=headers, timeout=30), 200).json()
        assert str(staged_id) not in str(activity)
        check(requests.post(image_url, headers=headers, json={**selection, "revision": str(staged_id)}, timeout=30), 404)
    finally:
        with psycopg.connect(database_url) as connection:
            connection.execute("DELETE FROM annotation_set_assets WHERE annotation_set_id=%s", (staged_id,))
            connection.execute("DELETE FROM annotation_sets WHERE annotation_set_id=%s", (staged_id,))
    freeze = {"dataset_id": dataset, "dataset_name": f"batch-check-{dataset}", "dataset_version": "draft",
        "created_by": "integration", "selector": {"dataset_id": dataset}}
    frozen = check(requests.post(f"{base}/api/dataset-hub/v1/versions", headers=headers, json=freeze, timeout=120), 201).json()
    # Unreviewed CVAT drafts never enter a version.
    assert frozen["member_count"] == 4 and frozen["pending_annotation_sets"] == 0, frozen
    current = check(requests.get(annotations_url, headers=annotator, timeout=30), 200).json()
    changed = dict(current["shapes"][0])
    changed["attributes"] = [{"spec_id": attribute, "value": "<table><tr><td>edited</td></tr></table>"}]
    update = {**current, "shapes": [changed]}
    # Before submission the job's team reviewers may correct labels alongside the annotator.
    check(requests.patch(annotations_url, headers=reviewer, params={"action": "update"}, json=update, timeout=30), 200)
    check(requests.patch(annotations_url, headers=annotator, params={"action": "update"}, json=update, timeout=30), 200)
    check(requests.patch(job_url, headers=annotator, json={"stage": "validation", "state": "new"}, timeout=30), 200)
    current = check(requests.get(annotations_url, headers=reviewer, timeout=30), 200).json()
    assert len(current["shapes"]) == 2
    assert current["shapes"][1]["attributes"][0]["value"] == shapes[1]["attributes"][0]["value"]
    # Submitted labels are locked for the annotator; the reviewer may fix them in place, approves each image,
    # and a Hub admin accepts the job.
    check(requests.patch(annotations_url, headers=annotator, params={"action": "update"}, json=current, timeout=30), 403)
    check(requests.patch(annotations_url, headers=reviewer, params={"action": "update"}, json=current, timeout=30), 200)
    check(requests.patch(job_url, headers=reviewer, json={"stage": "acceptance", "state": "new"}, timeout=30), 409)
    for frame in range(job.segment.start_frame, job.segment.stop_frame + 1):
        review_url = f"{base}/api/dataset-hub/v1/cvat/jobs/{job.pk}/frames/{frame}/review"
        decision = check(requests.get(review_url, headers=reviewer, timeout=30), 200).json()
        check(requests.post(review_url, headers=reviewer, json={"revision": decision["revision"],
            "action": "accepted", "reason": ""}, timeout=30), 200)
    check(requests.patch(job_url, headers=reviewer, json={"stage": "acceptance", "state": "new"}, timeout=30), 200)
    check(requests.patch(annotations_url, headers=reviewer, params={"action": "update"}, json=current, timeout=30), 403)
    check(requests.patch(job_url, headers=reviewer, json={"stage": "acceptance", "state": "completed"}, timeout=30), 403)
    check(requests.patch(job_url, headers=headers, json={"stage": "acceptance", "state": "completed"}, timeout=30), 200)
    checkpoint = check(requests.post(f"{base}/api/dataset-hub/v1/versions", headers=headers,
        json={**freeze, "dataset_version": "accepted"}, timeout=120), 201).json()
    assert checkpoint["member_count"] == 4
    working = check(requests.post(image_url, headers=headers, json=selection, timeout=30), 200).json()
    draft = check(requests.post(image_url, headers=headers, json={**selection, "version": "draft"}, timeout=30), 200).json()
    accepted = check(requests.post(image_url, headers=headers, json={**selection, "version": "accepted"}, timeout=30), 200).json()
    assert working["labels"][0]["label"]["annotations"][0]["text"] == changed["attributes"][0]["value"]
    # The version frozen before review keeps no CVAT labels; the accepted one holds the reviewed text.
    assert draft["labels"] == [], draft["labels"]
    assert accepted["labels"][0]["label"]["annotations"][0]["text"] == changed["attributes"][0]["value"]
    assert working["labels"][0]["review_status"] == "accepted"
    print("PASS: Save, HTML content, untouched frame, stage permissions, stale editor guard, review gate and accepted-only versions", flush=True)


@pytest.mark.usefixtures("active_workforce_quota")
def test_provision_all() -> None:
    limit = HubWorkforceLimit.objects.get(pk=1)
    database_url = load_settings().database_url
    dataset = uuid4()
    identities = [uuid4() for _ in range(5)]
    users = []
    hashes: list[bytes] = []
    root = f"http://cvat-server:8080/api/dataset-hub/v1/datasets/{dataset}"
    body = {"task": "object-detection", "labels": ["object"]}
    try:
        for index, identity in enumerate(identities):
            user = get_user_model().objects.create_user(username=f"batch-check-{identity.hex}",
                password=secrets.token_urlsafe(24), is_staff=index == 0, is_superuser=index == 0)
            users.append(user)
            with psycopg.connect(database_url) as connection:
                connection.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,%s,%s,%s)",
                    (identity, user.username, user.pk, index == 0, index in (1, 2, 3), hash_api_key("dh_" + secrets.token_urlsafe(32))))
        headers = {"Authorization": "Token " + Token.objects.create(user=users[0]).key}
        with psycopg.connect(database_url) as connection:
            connection.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Batch check',%s)",
                (dataset, f"batch-check-{dataset}", identities[0]))
        # The test brings its own pages so it never depends on, or deletes, another dataset's images.
        hub = "http://cvat-server:8080/api/dataset-hub/v1"
        for index in range(4):
            page = Image.new("RGB", (400, 300), "white")
            ImageDraw.Draw(page).text((20, 20), f"{dataset}: page {index}", fill="black")
            output = io.BytesIO()
            page.save(output, format="PNG")
            content = output.getvalue()
            hashes.append(hashlib.sha256(content).digest())
            upload = check(requests.post(hub + "/uploads/direct", headers=headers,
                data={"dataset_id": str(dataset), "source_system": "test", "expand_archives": "false"},
                files={"files": (f"page-{index}.png", content, "image/png")}, timeout=30), 200).json()
            item = upload["items"][0]
            check(requests.post(hub + "/ingest/commit", headers=headers, json={"dataset_id": str(dataset),
                "batch_id": str(uuid4()), "source_system": "test",
                "items": [{"landing_key": item["landing_key"], "original_name": item["original_name"]}]}, timeout=30), 200)
        check(requests.put(root + "/workforce/planning/team", headers=headers, json={
            "revision": 0, "manager_id": str(identities[4]), "reviewer_ids": [str(identities[4])],
            "annotator_ids": [str(value) for value in identities[2:4]]}, timeout=30), 200)
        manager_headers = {"Authorization": "Token " + Token.objects.create(user=users[4]).key}
        for _ in range(2):
            check(requests.delete(root + f"/members/{identities[3]}", headers=headers, timeout=30), 204)
        failure = check(requests.post(root + "/cvat/provision-all", headers=manager_headers,
            json={"task": "object-detection", "labels": []}, timeout=30), 422).json()
        assert "Specify non-empty label names" in failure["detail"], failure
        assert check(requests.get(root + "/cvat/tasks", headers=headers, timeout=30), 200).json() == []
        print("PASS: missing classes are rejected before queueing; unlabeled images can use explicit classes", flush=True)
        started = time.monotonic()
        enqueue(root, manager_headers, body)
        assert time.monotonic() - started < 15, "Enqueue waited for image processing"
        deadline = time.monotonic() + 180
        while True:
            state = check(requests.get(root + "/cvat/provision-all", headers=headers, timeout=30), 200).json()
            assert state["state"] != "failed", state
            if state["state"] == "completed":
                break
            assert time.monotonic() < deadline, state
            time.sleep(2)
        tasks = check(requests.get(root + "/cvat/tasks", headers=headers, timeout=30), 200).json()
        assert len(tasks) == 2 and all(task["ready"] for task in tasks), tasks
        task_ids = [task["task_id"] for task in tasks]
        jobs = Job.objects.filter(segment__task_id__in=task_ids, type="annotation")
        assert jobs.count() == 2
        assert sorted(job.segment.frame_count for job in jobs.select_related("segment")) == [2, 2]
        deadline = time.monotonic() + 30
        expected = min(2, limit.max_active_jobs * 2)
        while jobs.exclude(assignee_id=None).count() != expected:
            assert time.monotonic() < deadline, list(jobs.values("id", "assignee_id"))
            time.sleep(2)
        counts = [jobs.filter(assignee=user).count() for user in users[2:4]]
        assert abs(counts[0] - counts[1]) <= 1, counts
        assert jobs.filter(assignee_id=None).count() == 2 - expected
        reviewed_job = jobs.order_by("id").first()
        annotator_headers = {"Authorization": "Token " + Token.objects.create(user=reviewed_job.assignee).key}
        check_saved_labels(root, headers, annotator_headers, manager_headers, reviewed_job, str(dataset))
        inactive = next(user for user in users[2:4] if user.pk != reviewed_job.assignee_id)
        with psycopg.connect(database_url) as connection:
            connection.execute("UPDATE users SET disabled_at=now() WHERE cvat_user_id=%s", (inactive.pk,))
        try:
            frozen = check(requests.post("http://cvat-server:8080/api/dataset-hub/v1/versions",
                headers=headers, json={"dataset_id": str(dataset), "dataset_name": f"batch-check-{dataset}",
                    "dataset_version": "inactive-member", "created_by": "integration",
                    "selector": {"dataset_id": str(dataset)}}, timeout=120), 201).json()
            assert frozen["member_count"] == 4
            print("PASS: inactive teammate does not block saved-label synchronization or version creation", flush=True)
        finally:
            with psycopg.connect(database_url) as connection:
                connection.execute("UPDATE users SET disabled_at=NULL WHERE cvat_user_id=%s", (inactive.pk,))
        # Simulate a restart after CVAT accepted data but before Hub marked the task ready.
        with psycopg.connect(database_url) as connection:
            connection.execute("UPDATE cvat_tasks SET ready=false WHERE task_id=%s", (task_ids[0],))
        enqueue(root, manager_headers, body)
        deadline = time.monotonic() + 60
        while True:
            state = check(requests.get(root + "/cvat/provision-all", headers=headers, timeout=30), 200).json()
            assert state["state"] != "failed", state
            if state["state"] == "completed":
                break
            assert time.monotonic() < deadline, state
            time.sleep(2)
        repeated = check(requests.get(root + "/cvat/tasks", headers=headers, timeout=30), 200).json()
        assert [task["task_id"] for task in repeated] == task_ids, repeated
        assert all(task["ready"] for task in repeated)
        for attempt in range(10):
            deleted = requests.delete(root + "/cvat/assignment", headers=headers, timeout=120)
            if deleted.status_code != 409:
                check(deleted, 200)
                break
            print(f"Waiting for sync before regrouping ({attempt + 1}/10)")
            time.sleep(2)
        else:
            check(deleted, 200)
        with psycopg.connect(database_url) as connection:
            for index, digest in enumerate(hashes):
                connection.execute("""UPDATE image_aliases SET attrs=jsonb_build_object('custom_source',
                    jsonb_build_object('document_id',%s::text,'page_index',%s::int))
                    WHERE dataset_id=%s AND content_sha256=%s""",
                    (f"document-{index // 2}", index % 2, dataset, digest))
        enqueue(root, manager_headers, body)
        deadline = time.monotonic() + 120
        while True:
            state = check(requests.get(root + "/cvat/provision-all", headers=headers, timeout=30), 200).json()
            assert state["state"] != "failed", state
            if state["state"] == "completed":
                break
            assert time.monotonic() < deadline, state
            time.sleep(2)
        packed = check(requests.get(root + "/cvat/tasks", headers=headers, timeout=30), 200).json()
        assert len(packed) == 2 and all(task["ready"] for task in packed), packed
        packed_jobs = Job.objects.filter(segment__task_id__in=[task["task_id"] for task in packed], type="annotation")
        assert sorted(job.segment.frame_count for job in packed_jobs.select_related("segment")) == [2, 2]
        print("PASS: team reviewer approved every image and a Hub admin accepted the job; two complete documents distributed into two jobs")
        print(f"PASS: queued promptly; 4 images -> 2 jobs; balanced {counts}; {2 - expected} queued; interrupted task resumed without duplicates")
    finally:
        with psycopg.connect(database_url) as connection:
            connection.execute("DELETE FROM cvat_provision_runs WHERE dataset_id=%s", (dataset,))
        HubAllocation.objects.filter(pk=dataset).delete()
        for attempt in range(10):
            deleted = requests.delete(root, headers=headers, timeout=120)
            if deleted.status_code != 409:
                check(deleted, 204)
                break
            print(f"Waiting for sync before fixture cleanup ({attempt + 1}/10)", flush=True)
            time.sleep(2)
        else:
            check(deleted, 204)
        with psycopg.connect(database_url) as connection:
            connection.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            connection.execute("DELETE FROM audit_log WHERE actor_id=ANY(%s)", (identities,))
            connection.execute("DELETE FROM users WHERE user_id=ANY(%s)", (identities,))
        for user in reversed(users):
            user.delete()


if __name__ == "__main__":
    from workforce_quota import workforce_quota

    with workforce_quota(active=True):
        test_provision_all()
