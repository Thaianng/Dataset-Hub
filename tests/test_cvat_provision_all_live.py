"""Exercise full-dataset provisioning against real CVAT, S3 and the active quota."""

import os
import secrets
import time
from uuid import uuid4

import django
import psycopg
import requests

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token
from cvat.apps.engine.models import HubAllocation, HubWorkforceLimit, Job, Project
from storage_api.auth import hash_api_key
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


def test_provision_all() -> None:
    limit = HubWorkforceLimit.objects.get(pk=1)
    database_url = load_settings().database_url
    dataset = uuid4()
    identities = [uuid4() for _ in range(5)]
    users = []
    project_id = None
    with psycopg.connect(database_url) as connection:
        hashes = [bytes(row[0]) for row in connection.execute("SELECT content_sha256 FROM images ORDER BY content_sha256 LIMIT 4").fetchall()]
    assert len(hashes) == 4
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
            for index, digest in enumerate(hashes):
                connection.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,original_name,
                    landing_key,batch_id,attrs,ingest_date) VALUES(%s,%s,%s,'test',%s,%s,'test','{}',CURRENT_DATE)""",
                    (uuid4(), digest, dataset, f"page-{index}.png", f"test/{dataset}/{index}"))
        check(requests.put(root + "/workforce/planning/team", headers=headers, json={
            "revision": 0, "manager_id": str(identities[4]), "reviewer_ids": [str(identities[4])],
            "annotator_ids": [str(value) for value in identities[2:4]]}, timeout=30), 200)
        manager_headers = {"Authorization": "Token " + Token.objects.create(user=users[4]).key}
        for _ in range(2):
            check(requests.delete(root + f"/members/{identities[3]}", headers=headers, timeout=30), 204)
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
        project_id = tasks[0]["project_id"]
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
        job_url = f"http://cvat-server:8080/api/jobs/{reviewed_job.pk}"
        check(requests.patch(job_url, headers=annotator_headers,
            json={"stage": "validation", "state": "new"}, timeout=20), 200)
        check(requests.patch(job_url, headers=manager_headers,
            json={"stage": "acceptance", "state": "new"}, timeout=20), 200)
        check(requests.patch(job_url, headers=manager_headers,
            json={"stage": "acceptance", "state": "completed"}, timeout=20), 200)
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
        print("PASS: manager reviewed and accepted the same job; two complete documents distributed into two jobs")
        print(f"PASS: queued promptly; 4 images -> 2 jobs; balanced {counts}; {2 - expected} queued; interrupted task resumed without duplicates")
    finally:
        with psycopg.connect(database_url) as connection:
            row = connection.execute("SELECT project_id FROM cvat_projects WHERE dataset_id=%s", (dataset,)).fetchone()
            connection.execute("DELETE FROM cvat_provision_runs WHERE dataset_id=%s", (dataset,))
        if row:
            Project.objects.filter(pk=row[0]).delete()
        HubAllocation.objects.filter(pk=dataset).delete()
        with psycopg.connect(database_url) as connection:
            connection.execute("DELETE FROM audit_log WHERE dataset_id=%s", (dataset,))
            connection.execute("DELETE FROM image_aliases WHERE dataset_id=%s", (dataset,))
            connection.execute("DELETE FROM cvat_tasks WHERE dataset_id=%s", (dataset,))
            connection.execute("DELETE FROM annotation_sets WHERE dataset_id=%s", (dataset,))
            connection.execute("DELETE FROM datasets WHERE dataset_id=%s", (dataset,))
            connection.execute("DELETE FROM audit_log WHERE actor_id=ANY(%s)", (identities,))
            connection.execute("DELETE FROM users WHERE user_id=ANY(%s)", (identities,))
        for user in reversed(users):
            user.delete()


if __name__ == "__main__":
    test_provision_all()
