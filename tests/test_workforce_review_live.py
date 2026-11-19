"""Real API checks for staged acceptance, document rejects, and queued reassignment."""

import os
import secrets
import time
from uuid import uuid4

import django
import psycopg
import requests
from psycopg.types.json import Jsonb

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token
from cvat.apps.engine.models import Data, Image, Project, HubAllocation, HubJobReview, HubRejectionCount, HubWorkforceLimit, Job, Segment, Task
from storage_api.auth import hash_api_key
from storage_api.settings import load_settings


def check(response: requests.Response, status: int) -> requests.Response:
    assert response.status_code == status, f"{response.request.method} {response.url}: {response.status_code} {response.text}"
    return response


def test_review() -> None:
    assert not HubWorkforceLimit.objects.exists(), "Run in dev before activating real quotas"
    url = load_settings().database_url
    dataset = uuid4()
    identities = [uuid4() for _ in range(6)]
    users = []
    task = data = project = None
    base = "http://cvat-server:8080"
    root = f"{base}/api/dataset-hub/v1/datasets/{dataset}/workforce/planning"
    with psycopg.connect(url) as db:
        previous_quota = db.execute("SELECT configuration,updated_by,updated_at FROM workforce_quota_draft").fetchone()
        hashes = [bytes(row[0]) for row in db.execute("SELECT content_sha256 FROM images LIMIT 2").fetchall()]
    assert len(hashes) == 2, "Fixture requires two existing image blobs; it never modifies S3"
    try:
        headers = []
        for index, identity in enumerate(identities):
            user = get_user_model().objects.create_user(username="review-check-" + identity.hex,
                password=secrets.token_urlsafe(24), is_superuser=index == 0, is_staff=index == 0)
            users.append(user)
            headers.append({"Authorization": "Token " + Token.objects.create(user=user).key})
            with psycopg.connect(url) as db:
                db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,%s,%s,%s)",
                    (identity, user.username, user.pk, index == 0, 0 < index < 5, hash_api_key("dh_" + secrets.token_urlsafe(32))))
        with psycopg.connect(url) as db:
            db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,%s,%s)",
                (dataset, "review-" + dataset.hex, "Review fixture", identities[0]))
            for index, digest in enumerate(hashes):
                db.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,original_name,
                    landing_key,batch_id,attrs,ingest_date) VALUES(%s,%s,%s,'test',%s,%s,'test',%s,CURRENT_DATE)""",
                    (uuid4(), digest, dataset, f"page-{index}.png", f"test/{dataset}/{index}",
                     Jsonb({"custom_source": {"document_id": "book", "page_index": index}})))
        project = Project.objects.create(name="Review fixture", owner=users[0])
        data = Data.objects.create(size=2, stop_frame=1, image_quality=100, chunk_size=2)
        Image.objects.bulk_create([Image(data=data, path=f"review-fixture-{index}.png", frame=index, width=32, height=32) for index, digest in enumerate(hashes)])
        task = Task.objects.create(name="Review fixture", owner=users[0], project=project, data=data, mode="annotation")
        job = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=1),
            stage="annotation", state="new", type="annotation", assignee=users[2])
        with psycopg.connect(url) as db:
            db.execute("INSERT INTO cvat_projects(dataset_id,project_id) VALUES(%s,%s)", (dataset, project.pk))
            db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','Review fixture',%s,true)", (task.pk, dataset, users[0].username))
            for index, digest in enumerate(hashes):
                db.execute("INSERT INTO cvat_task_assets(task_id,content_sha256,page_order) VALUES(%s,%s,%s)", (task.pk,digest,index))
        team = check(requests.put(root + "/team", headers=headers[0], json={"revision": 0, "manager_id": str(identities[5]),
            "reviewer_ids": [str(identities[1])], "annotator_ids": [str(identities[2]),str(identities[3])]}, timeout=20),200).json()
        quota = check(requests.put(root + "/quota", headers=headers[0], json={"revision": previous_quota[0]["revision"] if previous_quota else 0,
            "max_active_jobs": 100, "max_rejections_per_unit": 2}, timeout=20),200).json()
        check(requests.post(root + "/capacity", headers=headers[0], json={"quota_revision":quota["revision"],"capacity_revision":0}, timeout=20),200)
        project.refresh_from_db()
        assert project.assignee_id == users[5].pk
        assert not HubAllocation.objects.filter(pk=dataset).exists()
        endpoint = f"{base}/api/jobs/{job.pk}"
        listed = check(requests.get(f"{base}/api/jobs", headers=headers[0],
            params={"task_id": task.pk, "page": 1}, timeout=20), 200).json()
        assert any(item["id"] == job.pk for item in listed["results"])

        def patch(actor: int, change: dict[str, object], status: int) -> dict:
            response = check(requests.patch(endpoint, headers=headers[actor], json=change, timeout=20),status)
            return response.json()

        check(requests.get(endpoint, headers=headers[1], timeout=20),200)
        check(requests.get(endpoint, headers=headers[4], timeout=20),403)
        patch(2,{"stage":"acceptance","state":"completed"},403)
        patch(2,{"stage":"validation","state":"new"},200)
        patch(0,{"assignee":None},409)
        job.refresh_from_db()
        assert job.assignee_id == users[2].pk
        workforce = check(requests.get(root.removesuffix("/planning") + "/jobs",
            headers=headers[0], params={"page":1,"mine":"false","person":0,"status":"all"}, timeout=20),200).json()
        assert {person["id"] for person in workforce["candidates"]} == {users[2].pk, users[3].pk}
        patch(0,{"stage":"acceptance","state":"completed"},403)
        patch(1,{"stage":"acceptance","state":"completed"},409)
        check(requests.patch(endpoint + "/annotations", headers=headers[2], params={"action":"create"},
            json={"version":0,"tags":[],"tracks":[],"shapes":[]}, timeout=20),403)
        check(requests.patch(endpoint + "/annotations", headers=headers[1], params={"action":"create"},
            json={"version":0,"tags":[],"tracks":[],"shapes":[]}, timeout=20),200)
        patch(1,{"stage":"annotation","state":"rejected","hub_rejected_frames":[99]},400)
        assert not HubRejectionCount.objects.filter(dataset_id=dataset).exists()
        rejected = {"stage":"annotation","state":"rejected","hub_rejected_frames":[0,1]}
        patch(1,rejected,200)
        assert HubRejectionCount.objects.get(dataset_id=dataset,annotator_id=users[2].pk).count == 1
        patch(1,rejected,403)
        job.refresh_from_db()
        assert job.assignee_id == users[2].pk
        patch(2,{"stage":"validation","state":"new"},200)
        occupied = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=1),
            stage="annotation", state="in progress", type="annotation", assignee=users[3])
        HubWorkforceLimit.objects.filter(pk=1).update(max_active_jobs=1)
        patch(1,rejected,200)
        job.refresh_from_db()
        assert job.assignee_id is None, "A full eligible annotator must not exceed active capacity"
        check(requests.patch(f"{base}/api/jobs/{occupied.pk}", headers=headers[3],
            json={"stage":"validation","state":"new"}, timeout=20),200)
        deadline = time.monotonic()+30
        while job.assignee_id is None and time.monotonic()<deadline:
            time.sleep(0.5)
            job.refresh_from_db()
        assert job.assignee_id == users[3].pk
        HubWorkforceLimit.objects.filter(pk=1).update(max_active_jobs=100)
        assert HubRejectionCount.objects.get(dataset_id=dataset,annotator_id=users[2].pk).count == 2
        patch(2,{"stage":"validation","state":"new"},403)
        patch(3,{"stage":"validation","state":"new"},200)
        patch(1,{"stage":"acceptance","state":"new"},200)
        assert HubJobReview.objects.get(job=job).reviewed_by == users[1].pk
        check(requests.patch(endpoint + "/annotations", headers=headers[5], params={"action":"create"},
            json={"version":0,"tags":[],"tracks":[],"shapes":[]}, timeout=20),403)
        patch(1,{"state":"completed"},403)
        patch(0,{"state":"completed"},403)
        manager_jobs = check(requests.get(root.removesuffix("/planning") + "/jobs",
            headers=headers[5], params={"page":1,"mine":"false","person":0,"status":"all"}, timeout=20),200).json()
        assert manager_jobs["manager"] and any(item["can_review"] for item in manager_jobs["items"] if item["id"] == job.pk)
        check(requests.post(root.removesuffix("/planning") + f"/jobs/{job.pk}/review",
            headers=headers[5], json={"action":"accept","frames":None}, timeout=20),200)
        patch(5,rejected,200)
        patch(3,{"stage":"validation","state":"new"},200)
        patch(1,rejected,200)
        job.refresh_from_db()
        assert job.assignee_id is None and job.state == "rejected"
        assert HubRejectionCount.objects.get(dataset_id=dataset,annotator_id=users[3].pk).count == 2
        team = check(requests.put(root + "/team", headers=headers[0], json={**team,
            "annotator_ids":[str(identities[2]),str(identities[3]),str(identities[4])]}, timeout=20),200).json()
        deadline = time.monotonic()+30
        while job.assignee_id is None and time.monotonic()<deadline:
            time.sleep(0.5)
            job.refresh_from_db()
        assert job.assignee_id == users[4].pk, HubAllocation.objects.get(pk=dataset).error
        patch(4,{"state":"new"},200)
        patch(0,{"assignee":users[2].pk},409)
        assert job.segment.frame_count == 2
        print("PASS: reviewer isolation, no stage skipping, label lock, document deduplication, reject threshold, acceptance proof, queued reassignment, no quota reset")
    finally:
        HubAllocation.objects.filter(pk=dataset).delete()
        HubRejectionCount.objects.filter(dataset_id=dataset).delete()
        HubWorkforceLimit.objects.filter(pk=1,revision=1,max_active_jobs__in=[1,100]).delete()
        with psycopg.connect(url) as db:
            db.execute("DELETE FROM dataset_members WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM workforce_team_drafts WHERE dataset_id=%s", (dataset,))
            if previous_quota:
                db.execute("UPDATE workforce_quota_draft SET configuration=%s,updated_by=%s,updated_at=%s WHERE updated_by=%s",
                    (Jsonb(previous_quota[0]),previous_quota[1],previous_quota[2],identities[0]))
            else:
                db.execute("DELETE FROM workforce_quota_draft WHERE updated_by=%s", (identities[0],))
            db.execute("DELETE FROM cvat_task_assets WHERE task_id IN (SELECT task_id FROM cvat_tasks WHERE dataset_id=%s)", (dataset,))
            db.execute("DELETE FROM cvat_job_sync WHERE task_id IN (SELECT task_id FROM cvat_tasks WHERE dataset_id=%s)", (dataset,))
            db.execute("DELETE FROM cvat_tasks WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM cvat_projects WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM image_aliases WHERE dataset_id=%s", (dataset,))
            db.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            db.execute("DELETE FROM audit_log WHERE dataset_id=%s OR actor_id=ANY(%s)", (dataset,identities))
            db.execute("DELETE FROM datasets WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM users WHERE user_id=ANY(%s)", (identities,))
        if task is not None: task.delete()
        if data is not None and data.pk is not None: data.delete()
        if project is not None: project.delete()
        for user in users: user.delete()


if __name__ == "__main__":
    test_review()
