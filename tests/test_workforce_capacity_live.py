"""Exercise allocation and competing native PATCH requests in the dev services.

Run explicitly inside cvat_server. Fixtures use isolated native jobs and Hub rows;
existing job assignments are never changed. The previous quota draft is restored.
"""

import os
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import django
import pytest
import psycopg
import requests
from psycopg.types.json import Jsonb

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from django.contrib.auth import get_user_model
from django.db.models import Count
from rest_framework.authtoken.models import Token

from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict, active_annotation_jobs
from cvat.apps.engine.models import Data, HubAllocation, HubWorkforceLimit, Job, Segment, Task
from cvat.apps.engine.serializers import JobWriteSerializer
from storage_api.auth import hash_api_key
from storage_api.settings import load_settings


def check(response: requests.Response, status: int) -> requests.Response:
    assert response.status_code == status, f"{response.request.method} {response.url}: {response.status_code} {response.text}"
    return response


@pytest.mark.usefixtures("no_workforce_quota")
def test_capacity_live() -> None:
    assert not HubWorkforceLimit.objects.exists(), "Run this fixture before activating a production quota"
    url = load_settings().database_url
    dataset = uuid4()
    identities = [uuid4() for _ in range(3)]
    users = []
    task = None
    data = None
    with psycopg.connect(url) as db:
        prior_quota = db.execute("SELECT configuration,updated_by,updated_at FROM workforce_quota_draft").fetchone()
        task_ids = [row[0] for row in db.execute("SELECT task_id FROM cvat_tasks WHERE NOT archived").fetchall()]
    counts = list(Job.objects.filter(active_annotation_jobs(), segment__task_id__in=task_ids,
        type="annotation", assignee_id__isnull=False).values("assignee_id").annotate(count=Count("id")))
    capacity = max([2, *(row["count"] for row in counts)])
    assert capacity <= 20, "Fixture is bounded to 20 active jobs; use an isolated environment for higher capacity"
    try:
        for index, identity in enumerate(identities):
            user = get_user_model().objects.create_user(username="capacity-check-" + identity.hex,
                password=secrets.token_urlsafe(24), is_superuser=index == 0, is_staff=index == 0)
            users.append(user)
            with psycopg.connect(url) as db:
                db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,%s,%s,%s)",
                    (identity, user.username, user.pk, index == 0, index == 2, hash_api_key("dh_" + secrets.token_urlsafe(32))))
        admin, reviewer, worker = users
        token = Token.objects.create(user=admin).key
        headers = {"Authorization": "Token " + token}
        worker_headers = {"Authorization": "Token " + Token.objects.create(user=worker).key}
        base = "http://cvat-server:8080"
        root = f"{base}/api/dataset-hub/v1/datasets/{dataset}/workforce/planning"
        with psycopg.connect(url) as db:
            db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,%s,%s)",
                (dataset, "capacity-" + dataset.hex, "Capacity fixture", identities[0]))
        data = Data.objects.create(size=1, image_quality=100, chunk_size=1)
        task = Task.objects.create(name="Capacity fixture", owner=admin, data=data, mode="annotation")
        jobs = [Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=0),
            stage="annotation", state="new", type="annotation") for _ in range(capacity + 2)]
        with psycopg.connect(url) as db:
            db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,%s,%s,%s,false)",
                (task.pk, dataset, "object-detection", "Capacity fixture", admin.username))
        team = check(requests.put(root + "/team", headers=headers, json={"revision": 0,
            "manager_id": str(identities[0]), "reviewer_ids": [str(identities[1])],
            "annotator_ids": [str(identities[2])]}, timeout=20), 200).json()
        quota = check(requests.put(root + "/quota", headers=headers, json={"revision": prior_quota[0]["revision"] if prior_quota else 0,
            "max_active_jobs": capacity, "max_rejections_per_unit": 3}, timeout=20), 200).json()
        check(requests.post(root + "/capacity", headers=headers, json={"quota_revision": quota["revision"], "capacity_revision": 0}, timeout=20), 200)
        # This fixture isolates capacity enforcement; staged review has its own real API fixture.
        HubWorkforceLimit.objects.filter(pk=1).update(max_rejections_per_unit=None)
        check(requests.post(root + "/capacity", headers=headers, json={"quota_revision": quota["revision"], "capacity_revision": 0}, timeout=20), 409)
        original_team = team
        invalid_team = check(requests.put(root + "/team", headers=headers, json={**team,
            "reviewer_ids": [str(identities[2])], "annotator_ids": [str(identities[1])]}, timeout=20), 200).json()
        denied = check(requests.get(root + "/preview", headers=headers, timeout=20), 409)
        assert "not eligible" in denied.text
        team = check(requests.put(root + "/team", headers=headers,
            json={**original_team, "revision": invalid_team["revision"]}, timeout=20), 200).json()
        assert check(requests.get(root + "/preview", headers=headers, timeout=20), 200).json()["items"] == []
        with psycopg.connect(url) as db:
            db.execute("UPDATE cvat_tasks SET ready=true WHERE task_id=%s", (task.pk,))
        for job in jobs[:capacity - 1]:
            check(requests.patch(f"{base}/api/jobs/{job.pk}", headers=headers, json={"assignee": worker.pk}, timeout=20), 200)

        def compete(job: Job) -> requests.Response:
            return requests.patch(f"{base}/api/jobs/{job.pk}", headers=headers, json={"assignee": worker.pk}, timeout=20)

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(compete, jobs[capacity - 1:capacity + 1]))
        assert sorted(response.status_code for response in results) == [200, 409], [response.text for response in results]
        assert Job.objects.filter(segment__task=task, assignee=worker).count() == capacity
        lower = check(requests.put(root + "/quota", headers=headers, json={"revision": quota["revision"],
            "max_active_jobs": capacity - 1, "max_rejections_per_unit": 3}, timeout=20), 200).json()
        check(requests.post(root + "/capacity", headers=headers, json={"quota_revision": lower["revision"], "capacity_revision": 1}, timeout=20), 409)
        assert HubWorkforceLimit.objects.get(pk=1).max_active_jobs == capacity
        quota = check(requests.put(root + "/quota", headers=headers, json={"revision": lower["revision"],
            "max_active_jobs": capacity, "max_rejections_per_unit": 3}, timeout=20), 200).json()
        body = {"team_revision": team["revision"], "quota_revision": quota["revision"]}

        def assign(payload: dict[str, object]) -> requests.Response:
            # Background allocation holds the dataset lock briefly; the API asks callers to retry.
            deadline = time.monotonic() + 30
            while True:
                response = requests.post(root + "/assign", headers=headers, json=payload, timeout=30)
                if response.status_code != 409 or "Retry allocation" not in response.text or time.monotonic() > deadline:
                    return response
                time.sleep(0.5)
        allocated = check(assign(body), 200).json()
        assert allocated == {"assigned": 0, "waiting": 2}, allocated
        unassigned = Job.objects.filter(segment__task=task, assignee_id=None).first()
        serializer = JobWriteSerializer(unassigned, data={"assignee": worker.pk}, partial=True)
        serializer.is_valid(raise_exception=True)
        try:
            serializer.save()
            raise AssertionError("Worker-side serializer bypassed capacity")
        except CapacityConflict:
            pass
        check(requests.put(f"{base}/api/dataset-hub/v1/datasets/{dataset}/workforce/jobs/{unassigned.pk}/assignee",
            headers=headers, json={"assignee_id": worker.pk}, timeout=20), 409)
        assigned = Job.objects.filter(segment__task=task, assignee=worker).first()
        # Only the assigned annotator may submit a job for review.
        check(requests.patch(f"{base}/api/jobs/{assigned.pk}", headers=worker_headers,
            json={"stage": "validation", "state": "new"}, timeout=20), 200)
        allocated = check(assign(body), 200).json()
        assert allocated["assigned"] in {0, 1} and allocated["waiting"] == 1, allocated
        assert Job.objects.filter(segment__task=task, assignee=worker, stage="annotation").count() == capacity
        check(requests.patch(f"{base}/api/jobs/{assigned.pk}", headers=headers,
            json={"state": "rejected"}, timeout=20), 409)
        assigned.refresh_from_db()
        assert assigned.stage == "validation" and assigned.state == "new"
        check(assign({**body, "team_revision": 9999}), 409)
        check(requests.patch(f"{base}/api/jobs/{assigned.pk}", headers=headers,
            json={"assignee": None, "state": "rejected"}, timeout=20), 400)
        # The API keeps an assignee through review; a job can still lose it (for example its account is
        # removed), and allocation must then leave it in review.
        Job.objects.filter(pk=assigned.pk).update(assignee=None)
        pending = check(requests.get(root + "/preview", headers=headers, timeout=20), 200).json()
        assert assigned.pk not in {item["job_id"] for item in pending["items"]}, "Allocation must not take jobs out of the review stage"
        print("PASS: native concurrent quota enforcement, no over-allocation, capacity released on submit, actual allocation after release, rejected-job capacity, stale revision rejection")
    finally:
        HubAllocation.objects.filter(pk=dataset).delete()
        HubWorkforceLimit.objects.filter(pk=1, revision=1, max_active_jobs=capacity).delete()
        with psycopg.connect(url) as db:
            db.execute("DELETE FROM workforce_team_drafts WHERE dataset_id=%s", (dataset,))
            if prior_quota:
                db.execute("UPDATE workforce_quota_draft SET configuration=%s,updated_by=%s,updated_at=%s WHERE singleton=true AND updated_by=%s",
                    (Jsonb(prior_quota[0]), prior_quota[1], prior_quota[2], identities[0]))
            else:
                db.execute("DELETE FROM workforce_quota_draft WHERE updated_by=%s", (identities[0],))
            db.execute("DELETE FROM cvat_tasks WHERE dataset_id=%s", (dataset,))
            db.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            db.execute("DELETE FROM audit_log WHERE dataset_id=%s OR actor_id=ANY(%s)", (dataset, identities))
            db.execute("DELETE FROM datasets WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM users WHERE user_id=ANY(%s)", (identities,))
        if task is not None:
            task.delete()
        if data is not None and data.pk is not None:
            data.delete()
        for user in users:
            user.delete()


if __name__ == "__main__":
    from workforce_quota import workforce_quota

    with workforce_quota(active=False):
        test_capacity_live()
