"""Exercise automatic team expansion against real Hub and native CVAT databases."""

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
from rest_framework.authtoken.models import Token
from cvat.apps.dataset_hub.workforce_allocation import allocate_pending
from cvat.apps.engine.models import Data, HubAllocation, HubWorkforceLimit, Job, Segment, Task
from cvat.apps.engine.serializers import JobWriteSerializer
from storage_api.auth import hash_api_key
from storage_api.database import DatabaseConnector
from storage_api.settings import load_settings


@pytest.mark.usefixtures("no_workforce_quota")
def test_rebalance() -> None:
    assert not HubWorkforceLimit.objects.exists(), "Use a dev environment without an activated quota"
    url = load_settings().database_url
    database = DatabaseConnector(url, 1, 4)
    database.open()
    dataset = uuid4()
    identities = [uuid4() for _ in range(4)]
    users = []
    task = None
    data = None
    try:
        for index, identity in enumerate(identities):
            user = get_user_model().objects.create_user(username="rebalance-" + identity.hex, password=secrets.token_urlsafe(24))
            users.append(user)
            with psycopg.connect(url) as db:
                db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,%s,%s,%s)",
                    (identity, user.username, user.pk, index == 0, index > 1, hash_api_key("dh_" + secrets.token_urlsafe(32))))
        with psycopg.connect(url) as db:
            db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,%s,%s)",
                (dataset, "rebalance-" + dataset.hex, "Rebalance fixture", identities[0]))
            team = {"revision": 1, "manager_id": str(identities[0]), "reviewer_ids": [str(identities[1])], "annotator_ids": [str(identities[2])]}
            db.execute("INSERT INTO workforce_team_drafts(dataset_id,configuration,updated_by) VALUES(%s,%s,%s)",
                (dataset, Jsonb(team), identities[0]))
        data = Data.objects.create(size=100, stop_frame=99, image_quality=100, chunk_size=100)
        task = Task.objects.create(name="Rebalance fixture", owner=users[0], data=data, mode="annotation")
        jobs = [Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=9),
            stage="annotation", state="new", type="annotation") for _ in range(6)]
        with psycopg.connect(url) as db:
            db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,%s,%s,%s,true)",
                (task.pk, dataset, "object-detection", "Rebalance fixture", users[0].username))
        HubWorkforceLimit.objects.create(pk=1, revision=1, max_active_jobs=4)
        HubAllocation.objects.create(dataset_id=dataset, team_revision=1, annotator_ids=[users[2].pk], error="")
        allocate_pending(database, dataset)
        assert Job.objects.filter(segment__task=task, assignee=users[2]).count() == 4
        assert Job.objects.filter(segment__task=task, assignee=None).count() == 2
        fixed = Job.objects.filter(segment__task=task, assignee=users[2]).first()
        # Workflow changes need an actor; the assigned annotator starts and pauses its own job.
        serializer = JobWriteSerializer(fixed, data={"state": "in progress"}, partial=True, context={"hub_actor_id": users[2].pk})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        fixed.refresh_from_db()
        assert fixed.hub_started_at is not None
        # Returning to new must not make previously started work movable.
        serializer = JobWriteSerializer(fixed, data={"state": "new"}, partial=True, context={"hub_actor_id": users[2].pk})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        frames = list(Job.objects.filter(segment__task=task).order_by("id").values_list("id", "segment_id", "segment__start_frame", "segment__stop_frame"))
        with psycopg.connect(url) as db:
            team = {**team, "revision": 2, "annotator_ids": [str(identities[2]), str(identities[3])]}
            db.execute("UPDATE workforce_team_drafts SET configuration=%s WHERE dataset_id=%s", (Jsonb(team), dataset))
        # Multiple schedulers must converge without double allocation or moving started work.
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = [executor.submit(allocate_pending, database, dataset) for _ in range(2)]
            for result in results:
                try:
                    result.result()
                except Exception as error:
                    from storage_api.errors import ConflictError
                    assert isinstance(error, ConflictError) and "waits" in str(error), str(error)
        allocate_pending(database, dataset)
        fixed.refresh_from_db()
        assert fixed.assignee_id == users[2].pk
        assert Job.objects.filter(segment__task=task, assignee=users[2]).count() == 3
        assert Job.objects.filter(segment__task=task, assignee=users[3]).count() == 3
        assert frames == list(Job.objects.filter(segment__task=task).order_by("id").values_list("id", "segment_id", "segment__start_frame", "segment__stop_frame"))
        before = list(Job.objects.filter(segment__task=task).order_by("id").values_list("id", "assignee_id"))
        allocate_pending(database, dataset)
        assert before == list(Job.objects.filter(segment__task=task).order_by("id").values_list("id", "assignee_id"))
        assert HubAllocation.objects.get(pk=dataset).team_revision == 2
        opened = Job.objects.filter(segment__task=task, assignee=users[3]).first()
        response = requests.get(f"http://cvat-server:8080/api/jobs/{opened.pk}/annotations",
            headers={"Authorization": "Token " + Token.objects.create(user=users[3]).key}, timeout=20)
        assert response.status_code == 200, response.text
        opened.refresh_from_db()
        assert opened.hub_started_at is not None, "Opening the assigned annotation workspace must reserve the job"
        late = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=10, stop_frame=19),
            stage="annotation", state="new", type="annotation")
        deadline = time.monotonic() + 20
        while late.assignee_id is None and time.monotonic() < deadline:
            time.sleep(0.5)
            late.refresh_from_db()
        assert late.assignee_id in {users[2].pk, users[3].pk}, "The background queue did not allocate a newly created job"
        with psycopg.connect(url) as db:
            db.execute("UPDATE datasets SET working_revert_version='@update/test' WHERE dataset_id=%s", (dataset,))
        from storage_api.errors import ConflictError
        try:
            allocate_pending(database, dataset)
            raise AssertionError("Pending dataset update did not block allocation")
        except ConflictError as error:
            assert "update" in str(error), str(error)
        print("PASS: quota queue, team expansion, 3/3 balance, intact documents, concurrent replay, native workspace reservation, background dispatch, pending-update exclusion")
    finally:
        HubAllocation.objects.filter(pk=dataset).delete()
        HubWorkforceLimit.objects.filter(pk=1, revision=1, max_active_jobs=4).delete()
        with psycopg.connect(url) as db:
            db.execute("DELETE FROM workforce_team_drafts WHERE dataset_id=%s", (dataset,))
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
        database.close()


if __name__ == "__main__":
    from workforce_quota import workforce_quota

    with workforce_quota(active=False):
        test_rebalance()
