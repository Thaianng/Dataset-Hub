"""Run inside cvat_server against real PostgreSQL and ClickHouse with disposable records.

The performance report attributes client working time to the open image, adds the review result
of each image, and limits non-managers to their own rows.
"""

import hashlib
import json
import os
import secrets
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import django
import psycopg
import requests

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

import clickhouse_connect
from django.conf import settings
from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token

from cvat.apps.engine.models import Data, HubFrameProgress, HubFrameReview, HubFrameReviewEvent, Image, Job, Segment, Task
from cvat.apps.events.utils import compute_working_time_per_ids
from storage_api.auth import hash_api_key
from storage_api.settings import load_settings

ROOT = "http://cvat-server:8080/api/dataset-hub/v1/datasets/"


def clickhouse():
    config = settings.CLICKHOUSE["events"]
    return clickhouse_connect.get_client(host=config["HOST"], port=config["PORT"], database=config["NAME"],
        username=config["USER"], password=config["PASSWORD"])


def test_performance_report() -> None:
    dataset = uuid4()
    identities = [uuid4() for _ in range(3)]  # admin manager, annotator, viewer member
    digests = [hashlib.sha256(f"performance-{dataset}-{index}".encode()).digest() for index in range(3)]
    database_url = load_settings().database_url
    users, task, data = [], None, None
    try:
        for index, identity in enumerate(identities):
            user = get_user_model().objects.create_user(username=f"performance-{index}-" + identity.hex[:8],
                password=secrets.token_urlsafe(24), is_superuser=index == 0, is_staff=index == 0)
            users.append(user)
        headers = [{"Authorization": "Token " + Token.objects.create(user=user).key} for user in users]
        with psycopg.connect(database_url) as db:
            for index, (identity, user) in enumerate(zip(identities, users)):
                db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,%s,%s,%s)",
                    (identity, user.username, user.pk, index == 0, index == 1, hash_api_key("dh_" + secrets.token_urlsafe(32))))
            db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Performance fixture',%s)",
                (dataset, "performance-" + dataset.hex, identities[0]))
            db.execute("INSERT INTO dataset_members(dataset_id,user_id,role,added_by) VALUES(%s,%s,'viewer',%s)", (dataset, identities[2], identities[0]))
            for index, digest in enumerate(digests):
                db.execute("INSERT INTO blobs(content_sha256,kind,s3_bucket,s3_key,size_bytes,mime,status,ingest_date) "
                    "VALUES(%s,'image','test',%s,1,'image/jpeg','active',CURRENT_DATE)", (digest, f"performance/{digest.hex()}.jpg"))
                db.execute("INSERT INTO images(content_sha256,width,height,channels,phash64) VALUES(%s,10,10,3,0)", (digest,))
                db.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,original_name,original_path,
                    landing_key,batch_id,attrs,ingest_date) VALUES(%s,%s,%s,'test',%s,%s,%s,'performance','{}',CURRENT_DATE)""",
                    (uuid4(), digest, dataset, f"page-{index}.jpg", f"scan/page-{index}.jpg", f"performance/{dataset.hex}/{index}"))
        data = Data.objects.create(size=3, stop_frame=2, image_quality=100, chunk_size=3)
        for index, digest in enumerate(digests):
            Image.objects.create(data=data, path=f"performance/{digest.hex()}.jpg", frame=index, width=10, height=10)
        task = Task.objects.create(name="Performance fixture", owner=users[0], data=data, mode="annotation")
        job = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=2),
            type="annotation", stage="validation", state="new", assignee=users[1])
        with psycopg.connect(database_url) as db:
            db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','performance','test',true)",
                (task.pk, dataset))

        start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=1)
        plan = [(0, "load:job", {}), (10, "zoom:image", {}), (30, "change:frame", {"from": 0, "to": 1}), (50, "zoom:image", {}),
                (60, "change:frame", {"from": 1, "to": 2}), (65, "zoom:image", {}), (400, "zoom:image", {})]
        events = [{"scope": scope, "timestamp": start + timedelta(seconds=second), "duration": 0, "job_id": job.pk, "task_id": task.pk,
                   "project_id": None, "payload": json.dumps({"is_active": True, **payload})} for second, scope, payload in plan]
        expected = sum((value["value"] for value in compute_working_time_per_ids({"previous_event": None, "events": events}).values()), timedelta())
        assert expected == timedelta(seconds=65)
        with clickhouse() as client:
            client.insert("events", [[event["scope"], "client", event["timestamp"], event["duration"], task.pk, job.pk, users[1].pk,
                users[1].username, event["payload"]] for event in events],
                column_names=["scope", "source", "timestamp", "duration", "task_id", "job_id", "user_id", "user_name", "payload"])

        now = datetime.now(timezone.utc)
        HubFrameProgress.objects.create(job=job, frame=2, edited_at=now, edited_by=users[1].pk)
        HubFrameReview.objects.create(job=job, frame=0, fingerprint="a", decision="accepted", reason="", actor_id=users[0].pk,
            annotator_id=users[1].pk, reviewed_at=now)
        HubFrameReview.objects.create(job=job, frame=1, fingerprint="b", decision="rejected", reason="Thiếu box số tiền",
            actor_id=users[0].pk, annotator_id=users[1].pk, reviewed_at=now)
        HubFrameReviewEvent.objects.create(job=job, frame=1, fingerprint="b", decision="rejected", reason="Thiếu box số tiền",
            actor_id=users[0].pk, annotator_id=users[1].pk)

        response = requests.get(ROOT + f"{dataset}/workforce/performance", params={"days": 7}, headers=headers[0], timeout=30)
        assert response.status_code == 200, response.text
        report = response.json()
        person = next(item for item in report["people"] if item["user_id"] == users[1].pk)
        assert person | {"last_seen": None} == {"user_id": users[1].pk, "name": users[1].username, "working_ms": 65_000, "images": 3,
            "jobs": 1, "accepted": 1, "rejected": 1, "pending": 1, "returned": 1, "accuracy": 0.5, "ms_per_image": 21_666, "last_seen": None}
        assert report["total"]["working_ms"] == 65_000 and report["total"]["images"] == 3

        response = requests.get(ROOT + f"{dataset}/workforce/performance/{users[1].pk}/frames", params={"days": 7}, headers=headers[0], timeout=30)
        assert response.status_code == 200, response.text
        rows = [{key: row[key] for key in ("job_id", "task_id", "frame", "image", "working_ms", "result", "reason", "reviewer", "returned")}
                for row in response.json()]
        assert rows == [
            {"job_id": job.pk, "task_id": task.pk, "frame": 0, "image": "scan/page-0.jpg", "working_ms": 30_000, "result": "accepted",
             "reason": "", "reviewer": users[0].username, "returned": 0},
            {"job_id": job.pk, "task_id": task.pk, "frame": 1, "image": "scan/page-1.jpg", "working_ms": 30_000, "result": "rejected",
             "reason": "Thiếu box số tiền", "reviewer": users[0].username, "returned": 1},
            {"job_id": job.pk, "task_id": task.pk, "frame": 2, "image": "scan/page-2.jpg", "working_ms": 5_000, "result": "pending",
             "reason": "", "reviewer": None, "returned": 0},
        ], rows

        # A viewer who is not a manager sees only their own (empty) report and cannot open someone else's images.
        own = requests.get(ROOT + f"{dataset}/workforce/performance", params={"days": 7}, headers=headers[2], timeout=30)
        assert own.status_code == 200 and own.json()["people"] == [], own.text
        other = requests.get(ROOT + f"{dataset}/workforce/performance/{users[1].pk}/frames", params={"days": 7}, headers=headers[2], timeout=30)
        assert other.status_code == 403, other.text
        print("PASS: per-image time matches CVAT working time; review results, returns and image names; non-managers see only themselves")
    finally:
        if task is not None:
            with clickhouse() as client:
                client.command("ALTER TABLE events DELETE WHERE task_id = {task:UInt64}", parameters={"task": task.pk})
        with psycopg.connect(database_url) as db:
            db.execute("DELETE FROM cvat_tasks WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM dataset_members WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM image_aliases WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM images WHERE content_sha256=ANY(%s)", (digests,))
            db.execute("DELETE FROM blobs WHERE content_sha256=ANY(%s)", (digests,))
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
    test_performance_report()
