"""Check per-user capacity via real Hub/native HTTP APIs and both databases.

Run inside cvat_server. Temporary users, jobs and datasets are removed in finally;
the deployed global quota is never modified.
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

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token
from cvat.apps.engine.models import Data, HubAllocation, HubRejectionCount, HubWorkforceLimit, Job, Segment, Task
from storage_api.auth import hash_api_key
from storage_api.settings import load_settings


def wait_assignment(job: Job, person: int | None) -> None:
    deadline = time.monotonic() + 45
    while True:
        job.refresh_from_db()
        if job.assignee_id == person:
            return
        assert time.monotonic() < deadline, (job.pk, job.assignee_id, person)
        time.sleep(1)


@pytest.mark.usefixtures("active_workforce_quota")
def test_image_capacity() -> None:
    original_limit = list(HubWorkforceLimit.objects.values())
    assert original_limit, "Activate global workforce capacity first"
    root = "http://cvat-server:8080/api/dataset-hub/v1"
    native = "http://cvat-server:8080/api/jobs"
    database_url = load_settings().database_url
    identities = [uuid4() for _ in range(3)]
    datasets = [uuid4(), uuid4()]
    users, tasks, data_rows = [], [], []
    try:
        for index, identity in enumerate(identities):
            user = get_user_model().objects.create_user(username="image-capacity-" + identity.hex,
                password=secrets.token_urlsafe(24), is_superuser=index == 0, is_staff=index == 0)
            users.append(user)
            with psycopg.connect(database_url) as db:
                db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,%s,%s,%s)",
                    (identity, user.username, user.pk, index == 0, index != 0, hash_api_key("dh_" + secrets.token_urlsafe(32))))
        admin = {"Authorization": "Token " + Token.objects.create(user=users[0]).key}
        annotator = {"Authorization": "Token " + Token.objects.create(user=users[1]).key}
        for dataset in datasets:
            with psycopg.connect(database_url) as db:
                db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,%s,%s)",
                    (dataset, "image-capacity-" + dataset.hex, "Image capacity fixture", identities[0]))
            data = Data.objects.create(size=12, stop_frame=11, image_quality=100, chunk_size=12)
            data_rows.append(data)
            task = Task.objects.create(name="Image capacity fixture", owner=users[0], data=data, mode="annotation")
            tasks.append(task)
            with psycopg.connect(database_url) as db:
                db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection',%s,%s,true)",
                    (task.pk, dataset, task.name, users[0].username))
            response = requests.put(f"{root}/datasets/{dataset}/workforce/planning/team", headers=admin,
                json={"revision": 0, "manager_id": str(identities[0]), "reviewer_ids": [str(identities[0])],
                    "annotator_ids": [str(identity) for identity in identities[1:]]}, timeout=20)
            assert response.status_code == 200, response.text
        capacity_urls = [f"{root}/admin/workforce/annotators/{identity}/capacity" for identity in identities]
        denied = requests.get(root + "/admin/workforce/capacity", headers=annotator, timeout=20)
        assert denied.status_code == 403, denied.text
        denied_write = requests.put(capacity_urls[1], headers=annotator,
            json={"revision": 0, "max_active_images": 999}, timeout=20)
        assert denied_write.status_code == 403, denied_write.text
        for index, maximum in [(1, 6), (2, 4)]:
            response = requests.put(capacity_urls[index], headers=admin,
                json={"revision": 0, "max_active_images": maximum}, timeout=20)
            assert response.status_code == 200, response.text
        stale = requests.put(capacity_urls[1], headers=admin, json={"revision": 0, "max_active_images": 999}, timeout=20)
        assert stale.status_code == 409, stale.text
        invalid = requests.put(capacity_urls[1], headers=admin, json={"revision": 1, "max_active_images": -1}, timeout=20)
        assert invalid.status_code == 422, invalid.text
        other = Job.objects.create(segment=Segment.objects.create(task=tasks[1], start_frame=0, stop_frame=2),
            type="annotation", stage="annotation", state="new", assignee=users[1])
        jobs = [Job.objects.create(segment=Segment.objects.create(task=tasks[0], start_frame=start, stop_frame=start + 3),
            type="annotation", stage="annotation", state="new") for start in [0, 4, 8]]
        plan = requests.get(f"{root}/datasets/{datasets[0]}/workforce/planning/preview", headers=admin, timeout=20)
        assert plan.status_code == 200, plan.text
        assert [item["assignee_id"] for item in plan.json()["items"]] == [str(identities[2]), None, None], plan.text
        HubAllocation.objects.create(dataset_id=datasets[0], team_revision=1,
            annotator_ids=[user.pk for user in users[1:]], error="")
        wait_assignment(jobs[0], users[2].pk)
        jobs[1].refresh_from_db()
        assert jobs[1].assignee_id is None
        increase = requests.put(capacity_urls[1], headers=admin, json={"revision": 1, "max_active_images": 7}, timeout=20)
        assert increase.status_code == 200, increase.text
        wait_assignment(jobs[1], users[1].pk)
        decrease = requests.put(capacity_urls[1], headers=admin, json={"revision": 2, "max_active_images": 6}, timeout=20)
        assert decrease.status_code == 409, decrease.text
        blocked = requests.patch(f"{native}/{jobs[1].pk}", headers=admin, json={"assignee": users[2].pk}, timeout=20)
        assert blocked.status_code == 409 and "limit=4" in blocked.text, blocked.text
        stats = requests.get(root + "/admin/workforce/capacity", headers=admin, timeout=20)
        assert stats.status_code == 200, stats.text
        person = next(row for row in stats.json()["items"] if row["user_id"] == str(identities[1]))
        assert (person["active_jobs"], person["active_images"], person["unopened_images"]) == (2, 7, 7), person
        submitted = requests.patch(f"{native}/{jobs[1].pk}", headers=annotator,
            json={"stage": "validation", "state": "new"}, timeout=20)
        assert submitted.status_code == 200, submitted.text
        wait_assignment(jobs[2], users[1].pk)
        # Returning a job needs an open issue and a rejection on each image. The annotator is full once
        # jobs[2] arrived, so the returned job waits unassigned instead of exceeding their quota.
        for frame in range(jobs[1].segment.start_frame, jobs[1].segment.stop_frame + 1):
            issue = requests.post("http://cvat-server:8080/api/issues", headers=admin, json={"job": jobs[1].pk, "frame": frame,
                "position": [1, 1, 5, 5], "message": "Correct this page"}, timeout=20)
            assert issue.status_code == 201, issue.text
            review_url = f"{root}/cvat/jobs/{jobs[1].pk}/frames/{frame}/review"
            current = requests.get(review_url, headers=admin, timeout=20)
            assert current.status_code == 200, current.text
            decided = requests.post(review_url, headers=admin, json={"revision": current.json()["revision"],
                "action": "rejected", "reason": ""}, timeout=20)
            assert decided.status_code == 200, decided.text
        rejected = requests.patch(f"{native}/{jobs[1].pk}", headers=admin, json={"stage": "annotation", "state": "rejected"}, timeout=20)
        assert rejected.status_code == 200, rejected.text
        jobs[1].refresh_from_db()
        assert jobs[1].assignee_id is None and jobs[1].state == "rejected"
        # Stop only the fixture's queue before checking concurrent manual assignments.
        HubAllocation.objects.filter(dataset_id=datasets[0]).delete()
        Job.objects.filter(pk=jobs[0].pk).update(assignee=None)
        reduced = requests.put(capacity_urls[2], headers=admin, json={"revision": 1, "max_active_images": 3}, timeout=20)
        assert reduced.status_code == 200, reduced.text
        concurrent = [Job.objects.create(segment=Segment.objects.create(task=tasks[1], start_frame=start, stop_frame=start + 1),
            type="annotation", stage="annotation", state="new") for start in [3, 5]]
        def assign(job: Job) -> int:
            return requests.patch(f"{native}/{job.pk}", headers=admin,
                json={"assignee": users[2].pk}, timeout=30).status_code
        with ThreadPoolExecutor(max_workers=2) as executor:
            statuses = list(executor.map(assign, concurrent))
        assert sorted(statuses) == [200, 409], statuses
        assert list(HubWorkforceLimit.objects.values()) == original_limit
        print("PASS: admin-only API, validation, stale revisions, cross-dataset image capacity, exact boundary, automatic queue drain, manual guard, submit/per-image reject, concurrent assignment, unchanged global quota")
    finally:
        HubAllocation.objects.filter(dataset_id__in=datasets).delete()
        HubRejectionCount.objects.filter(dataset_id__in=datasets).delete()
        with psycopg.connect(database_url) as db:
            db.execute("DELETE FROM workforce_team_drafts WHERE dataset_id=ANY(%s)", (datasets,))
            db.execute("DELETE FROM dataset_members WHERE dataset_id=ANY(%s)", (datasets,))
            db.execute("DELETE FROM cvat_tasks WHERE dataset_id=ANY(%s)", (datasets,))
            db.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            db.execute("DELETE FROM audit_log WHERE dataset_id=ANY(%s) OR actor_id=ANY(%s)", (datasets, identities))
            db.execute("DELETE FROM datasets WHERE dataset_id=ANY(%s)", (datasets,))
            db.execute("DELETE FROM users WHERE user_id=ANY(%s)", (identities,))
        for task in tasks:
            task.delete()
        for data in data_rows:
            if data.pk is not None:
                data.delete()
        for user in users:
            user.delete()


if __name__ == "__main__":
    from workforce_quota import workforce_quota

    with workforce_quota(active=True):
        test_image_capacity()
