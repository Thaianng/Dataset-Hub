"""Exercise deletion barriers and restart recovery against the real dev databases.

Run inside CVAT with /tmp/roles-fixture.json containing an isolated admin token.
Only this test's dataset and native project are modified; no S3 objects are written.
"""

import json
import os
import secrets
from pathlib import Path
from uuid import uuid4

import django
import psycopg
import requests

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from cvat.apps.engine.models import Data, HubRejectionCount, Job, Project, Segment, Task
from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token
from storage_api.auth import hash_api_key
from storage_api.settings import load_settings


def check(response: requests.Response, status: int) -> requests.Response:
    assert response.status_code == status, f"{response.request.method} {response.url}: {response.status_code} {response.text}"
    return response


def test_recovery() -> None:
    fixture = json.loads(Path("/tmp/roles-fixture.json").read_text())
    dataset = uuid4()
    url = load_settings().database_url
    session = requests.Session()
    session.headers["Authorization"] = "Token " + fixture["admin_token"]
    base = "http://cvat-server:8080"
    root = f"{base}/api/dataset-hub/v1/datasets/{dataset}"
    project = Project.objects.create(name="deletion-recovery-" + dataset.hex, owner_id=fixture["admin_id"])
    data = Data.objects.create(size=1, stop_frame=0, image_quality=100, chunk_size=1)
    task = Task.objects.create(name="deletion recovery", owner_id=fixture["admin_id"], project=project, data=data, mode="annotation")
    job = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=0), type="annotation")
    editor_id = uuid4()
    editor = get_user_model().objects.create_user(username="deletion-editor-" + editor_id.hex, password=secrets.token_urlsafe(24))
    editor_token = Token.objects.create(user=editor).key
    try:
        with psycopg.connect(url) as db:
            db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'recovery',%s)",
                (dataset, "deletion-recovery-" + dataset.hex, fixture["admin_hub_id"]))
            db.execute("INSERT INTO cvat_projects(dataset_id,project_id) VALUES(%s,%s)", (dataset, project.pk))
            db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','recovery','test',false)", (task.pk, dataset))
            db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,api_key_hash) VALUES(%s,%s,%s,%s)",
                (editor_id, editor.username, editor.pk, hash_api_key(secrets.token_urlsafe(32))))
            db.execute("INSERT INTO dataset_members(dataset_id,user_id,role,added_by) VALUES(%s,%s,'editor',%s)",
                (dataset, editor_id, fixture["admin_hub_id"]))
        check(requests.delete(root + "/cvat/assignment", headers={"Authorization": "Token " + editor_token}, timeout=30), 403)
        failed = check(session.delete(root + "/cvat/assignment", timeout=30), 502)
        assert "unfinished provisioning" in failed.text
        assert Task.objects.filter(pk=task.pk).exists() and Project.objects.filter(pk=project.pk).exists()
        with psycopg.connect(url) as db:
            assert db.execute("SELECT phase FROM cvat_assignment_deletions WHERE dataset_id=%s", (dataset,)).fetchone() is None
            # Persist the state after checkpoints completed, as if the process stopped before deleting resources.
            db.execute("INSERT INTO cvat_assignment_deletions(dataset_id,phase) VALUES(%s,'deleting')", (dataset,))
        check(session.patch(f"{base}/api/jobs/{job.pk}", json={"state": "in progress"}, timeout=30), 409)
        check(session.put(f"{base}/api/tasks/{task.pk}/annotations", json={"shapes": [], "tags": [], "tracks": []}, timeout=30), 409)
        check(session.post(root + "/cvat/provision", json={"task": "object-detection", "labels": ["object"], "capacity": 1}, timeout=30), 409)
        check(session.post(f"{base}/api/dataset-hub/v1/versions", json={"dataset_id": str(dataset), "dataset_name": "recovery",
            "dataset_version": "blocked", "created_by": "test", "selector": {"dataset_id": str(dataset)}}, timeout=30), 409)
        rejection = HubRejectionCount.objects.create(dataset_id=dataset, annotator_id=fixture["admin_id"], unit_key="test", count=3)
        # Simulate a successful remote DELETE whose HTTP response was lost.
        task.delete()
        check(session.delete(root + "/cvat/assignment", timeout=30), 200)
        assert not Project.objects.filter(pk=project.pk).exists()
        assert HubRejectionCount.objects.filter(pk=rejection.pk, count=3).exists()
        with psycopg.connect(url) as db:
            assert db.execute("SELECT 1 FROM datasets WHERE dataset_id=%s", (dataset,)).fetchone()
            assert not db.execute("SELECT 1 FROM cvat_tasks WHERE dataset_id=%s", (dataset,)).fetchone()
            assert not db.execute("SELECT 1 FROM cvat_assignment_deletions WHERE dataset_id=%s", (dataset,)).fetchone()
        check(session.delete(root + "/cvat/assignment", timeout=30), 200)
        print("PASS: unfinished upload blocks deletion, marker released on preflight failure, native Save/state and provision/version barriers, persisted partial-deletion recovery, repeat deletion, rejection history retained")
    finally:
        with psycopg.connect(url) as db:
            db.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            db.execute("DELETE FROM audit_log WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM datasets WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM users WHERE user_id=%s", (editor_id,))
        editor.delete()
        HubRejectionCount.objects.filter(dataset_id=dataset).delete()
        Project.objects.filter(pk=project.pk).delete()
        Data.objects.filter(pk=data.pk).delete()


if __name__ == "__main__":
    test_recovery()
