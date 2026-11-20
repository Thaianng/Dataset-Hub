"""Exercise handoff and automatic reassignment with real Hub and CVAT databases."""

import os
import secrets
import time
from uuid import uuid4

import django
import pytest
import psycopg
import requests

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.authtoken.models import Token

from cvat.apps.engine.models import Data, HubAllocation, HubWorkforceLimit, Job, Segment, Task
from storage_api.auth import hash_api_key
from storage_api.database import DatabaseConnector
from storage_api.settings import load_settings


def wait_for_assignee(job: Job, assignee_id: int | None) -> None:
    deadline = time.monotonic() + 45
    while True:
        job.refresh_from_db()
        if job.assignee_id == assignee_id:
            return
        assert time.monotonic() < deadline, f"Job {job.pk}: expected assignee={assignee_id}, actual={job.assignee_id}"
        time.sleep(1)


@pytest.mark.usefixtures("active_workforce_quota")
def test_team_removal() -> None:
    assert HubWorkforceLimit.objects.exists(), "Activate a workforce quota before this integration test"
    database_url = load_settings().database_url
    database = DatabaseConnector(database_url, 1, 4)
    database._pool.open(wait=True, timeout=30.0)
    dataset_id = uuid4()
    identities = [uuid4() for _ in range(4)]
    users = []
    task = None
    data = None
    try:
        for index, identity in enumerate(identities):
            user = get_user_model().objects.create_user(
                username="team-removal-" + identity.hex,
                password=secrets.token_urlsafe(24),
                is_superuser=index == 0,
                is_staff=index == 0,
            )
            users.append(user)
            with psycopg.connect(database_url) as connection:
                connection.execute(
                    "INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,%s,%s,%s)",
                    (identity, user.username, user.pk, index == 0, index > 1,
                     hash_api_key("dh_" + secrets.token_urlsafe(32))),
                )
        with psycopg.connect(database_url) as connection:
            connection.execute(
                "INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,%s,%s)",
                (dataset_id, "team-removal-" + dataset_id.hex, "Team removal fixture", identities[0]),
            )
        data = Data.objects.create(size=2, stop_frame=1, image_quality=100, chunk_size=2)
        task = Task.objects.create(name="Team removal fixture", owner=users[0], data=data, mode="annotation")
        untouched = Job.objects.create(
            segment=Segment.objects.create(task=task, start_frame=0, stop_frame=0),
            stage="annotation", state="new", type="annotation", assignee=users[2],
        )
        started = Job.objects.create(
            segment=Segment.objects.create(task=task, start_frame=1, stop_frame=1),
            stage="annotation", state="in progress", type="annotation",
            assignee=users[2], hub_started_at=timezone.now(),
        )
        with psycopg.connect(database_url) as connection:
            connection.execute(
                "INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection',%s,%s,true)",
                (task.pk, dataset_id, task.name, users[0].username),
            )
        root = f"http://cvat-server:8080/api/dataset-hub/v1/datasets/{dataset_id}/workforce"
        headers = {"Authorization": "Token " + Token.objects.create(user=users[0]).key}
        initial = requests.put(root + "/planning/team", headers=headers, json={
            "revision": 0, "manager_id": str(identities[0]),
            "reviewer_ids": [str(identities[1])],
            "annotator_ids": [str(identities[2]), str(identities[3])],
        }, timeout=20)
        assert initial.status_code == 200, initial.text
        HubAllocation.objects.create(dataset_id=dataset_id, team_revision=1,
            annotator_ids=[users[2].pk, users[3].pk], error="")
        with psycopg.connect(database_url) as connection:
            connection.execute("UPDATE users SET disabled_at=now() WHERE user_id=%s", (identities[2],))
        native_url = f"http://cvat-server:8080/api/jobs/{started.pk}"
        readable = requests.get(native_url, headers=headers, timeout=20)
        assert readable.status_code == 200, readable.text
        saved_labels = requests.get(native_url + "/annotations", headers=headers, timeout=20)
        assert saved_labels.status_code == 200, saved_labels.text
        revoked_headers = {"Authorization": "Token " + Token.objects.create(user=users[2]).key}
        revoked = requests.get(native_url, headers=revoked_headers, timeout=20)
        assert revoked.status_code == 403, revoked.text
        with psycopg.connect(database_url) as connection:
            connection.execute("UPDATE users SET disabled_at=NULL WHERE user_id=%s", (identities[2],))
        removal = {"revision": 1, "manager_id": str(identities[0]),
            "reviewer_ids": [str(identities[1])], "annotator_ids": [str(identities[3])]}
        blocked = requests.put(root + "/planning/team", headers=headers, json=removal, timeout=20)
        assert blocked.status_code == 409 and f"#{started.pk}" in blocked.text, blocked.text
        assert database.cvat_task_dataset(task.pk) == dataset_id
        transfer = requests.put(root + f"/jobs/{started.pk}/assignee", headers=headers,
            json={"assignee_id": users[3].pk}, timeout=20)
        assert transfer.status_code == 200, transfer.text
        saved = requests.put(root + "/planning/team", headers=headers, json=removal, timeout=20)
        assert saved.status_code == 200, saved.text
        wait_for_assignee(untouched, users[3].pk)
        started.refresh_from_db()
        assert untouched.assignee_id == users[3].pk
        assert started.assignee_id == users[3].pk
        assert untouched.hub_started_at is None
        assert not Job.objects.filter(segment__task=task, assignee=users[2]).exists()
        added = requests.put(root + "/planning/team", headers=headers, json={
            **removal, "revision": 2, "annotator_ids": [str(identities[2]), str(identities[3])],
        }, timeout=20)
        assert added.status_code == 200, added.text
        wait_for_assignee(untouched, users[2].pk)
        started.refresh_from_db()
        assert untouched.assignee_id == users[2].pk
        assert started.assignee_id == users[3].pk
        limit = HubWorkforceLimit.objects.get(pk=1).max_active_jobs
        fillers = [Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=0),
            stage="annotation", state="in progress", type="annotation", assignee=users[3],
            hub_started_at=timezone.now()) for _ in range(limit - 1)]
        full = requests.put(root + f"/jobs/{untouched.pk}/assignee", headers=headers,
            json={"assignee_id": users[3].pk}, timeout=20)
        assert full.status_code == 409, full.text
        queued = requests.put(root + "/planning/team", headers=headers,
            json={**removal, "revision": 3}, timeout=20)
        assert queued.status_code == 200, queued.text
        wait_for_assignee(untouched, None)
        assert untouched.assignee_id is None
        fillers[0].delete()
        wait_for_assignee(untouched, users[3].pk)
        assert untouched.assignee_id == users[3].pk
    finally:
        HubAllocation.objects.filter(dataset_id=dataset_id).delete()
        with psycopg.connect(database_url) as connection:
            connection.execute("DELETE FROM workforce_team_drafts WHERE dataset_id=%s", (dataset_id,))
            connection.execute("DELETE FROM cvat_tasks WHERE dataset_id=%s", (dataset_id,))
            connection.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            connection.execute("DELETE FROM audit_log WHERE dataset_id=%s OR actor_id=ANY(%s)",
                               (dataset_id, identities))
            connection.execute("DELETE FROM datasets WHERE dataset_id=%s", (dataset_id,))
            connection.execute("DELETE FROM users WHERE user_id=ANY(%s)", (identities,))
        if task is not None:
            task.delete()
        if data is not None and data.pk is not None:
            data.delete()
        for user in users:
            user.delete()
        database.close()


if __name__ == "__main__":
    from workforce_quota import workforce_quota

    with workforce_quota(active=True):
        test_team_removal()
    print("PASS: explicit handoff, untouched rebalancing, full-quota guard, waiting queue drained, task/job IDs preserved")
