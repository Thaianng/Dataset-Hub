"""A CVAT task whose image upload failed must be rebuilt on retry, not re-read as the same failure.

Production case: the CVAT media cache (Kvrocks) was OOM-killed mid task creation. CVAT kept the
task with an empty data record and marked the upload request failed; every Hub retry then waited
on that failed request again and stopped with the original error.
"""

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

import boto3
from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token
from cvat.apps.engine.models import HubAllocation, Task
from storage_api.auth import hash_api_key
from storage_api.settings import load_settings

HUB = "http://cvat-server:8080/api/dataset-hub/v1"


def check(response: requests.Response, code: int) -> requests.Response:
    assert response.status_code == code, f"{response.status_code}: {response.text}"
    return response


def settle(root: str, headers: dict[str, str], body: dict[str, object]) -> dict[str, object]:
    for _ in range(10):
        response = requests.post(root + "/cvat/provision-all", headers=headers, json=body, timeout=30)
        if response.status_code != 409:
            break
        time.sleep(2)
    check(response, 202)
    deadline = time.monotonic() + 180
    while True:
        state = check(requests.get(root + "/cvat/provision-all", headers=headers, timeout=30), 200).json()
        if state["state"] in {"completed", "failed"}:
            return state
        assert time.monotonic() < deadline, state
        time.sleep(2)


@pytest.mark.usefixtures("active_workforce_quota")
def test_failed_cvat_upload_is_rebuilt_on_retry() -> None:
    settings = load_settings()
    s3 = boto3.client("s3", endpoint_url=settings.s3_internal_endpoint, aws_access_key_id=settings.s3_access_key_id,
        aws_secret_access_key=settings.s3_secret_access_key, region_name=settings.s3_region)
    dataset = uuid4()
    identities = [uuid4() for _ in range(3)]
    users = []
    root = f"{HUB}/datasets/{dataset}"
    body = {"task": "object-detection", "labels": ["object"]}
    try:
        for index, identity in enumerate(identities):
            user = get_user_model().objects.create_user(username=f"retry-check-{identity.hex}",
                password=secrets.token_urlsafe(24), is_staff=index == 0, is_superuser=index == 0)
            users.append(user)
            with psycopg.connect(settings.database_url) as connection:
                connection.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,%s,%s,%s)",
                    (identity, user.username, user.pk, index == 0, index == 1, hash_api_key("dh_" + secrets.token_urlsafe(32))))
        headers = {"Authorization": "Token " + Token.objects.create(user=users[0]).key}
        with psycopg.connect(settings.database_url) as connection:
            connection.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Retry check',%s)",
                (dataset, f"retry-check-{dataset}", identities[0]))
        digests = []
        for index in range(2):
            page = Image.new("RGB", (320, 240), "white")
            ImageDraw.Draw(page).text((20, 20), f"{dataset}: page {index}", fill="black")
            output = io.BytesIO()
            page.save(output, format="PNG")
            digests.append(hashlib.sha256(output.getvalue()).digest())
            item = check(requests.post(HUB + "/uploads/direct", headers=headers,
                data={"dataset_id": str(dataset), "source_system": "test", "expand_archives": "false"},
                files={"files": (f"page-{index}.png", output.getvalue(), "image/png")}, timeout=30), 200).json()["items"][0]
            check(requests.post(HUB + "/ingest/commit", headers=headers, json={"dataset_id": str(dataset),
                "batch_id": str(uuid4()), "source_system": "test",
                "items": [{"landing_key": item["landing_key"], "original_name": item["original_name"]}]}, timeout=30), 200)
        check(requests.put(root + "/workforce/planning/team", headers=headers, json={
            "revision": 0, "manager_id": str(identities[2]), "reviewer_ids": [str(identities[2])],
            "annotator_ids": [str(identities[1])]}, timeout=30), 200)
        manager = {"Authorization": "Token " + Token.objects.create(user=users[2]).key}
        with psycopg.connect(settings.database_url) as connection:
            bucket, key = connection.execute("SELECT s3_bucket, s3_key FROM blobs WHERE content_sha256=%s",
                (digests[1],)).fetchone()
        stored = s3.get_object(Bucket=bucket, Key=key)
        content, content_type = stored["Body"].read(), stored["ContentType"]
        # CVAT cannot read the image, so its upload request fails and leaves an empty data record.
        s3.delete_object(Bucket=bucket, Key=key)
        try:
            failed = settle(root, manager, body)
        finally:
            s3.put_object(Bucket=bucket, Key=key, Body=content, ContentType=content_type)
        assert failed["state"] == "failed", failed
        tasks = check(requests.get(root + "/cvat/tasks", headers=headers, timeout=30), 200).json()
        assert len(tasks) == 1 and not tasks[0]["ready"], tasks
        task = Task.objects.select_related("data").get(pk=tasks[0]["task_id"])
        assert task.data is not None and task.data.size == 0, "the failed upload should leave empty data"
        print(f"PASS: missing image fails task {task.pk}: {failed['error'].splitlines()[-1]}", flush=True)

        retried = settle(root, manager, body)
        assert retried["state"] == "completed", retried
        tasks = check(requests.get(root + "/cvat/tasks", headers=headers, timeout=30), 200).json()
        assert [entry["task_id"] for entry in tasks] == [task.pk] and tasks[0]["ready"], tasks
        task.refresh_from_db()
        assert task.data is not None and task.data.size == 2
        print(f"PASS: retry rebuilt task {task.pk} with both images instead of repeating the failed request", flush=True)
    finally:
        with psycopg.connect(settings.database_url) as connection:
            connection.execute("DELETE FROM cvat_provision_runs WHERE dataset_id=%s", (dataset,))
        HubAllocation.objects.filter(pk=dataset).delete()
        for _ in range(10):
            deleted = requests.delete(root, headers=headers, timeout=120)
            if deleted.status_code != 409:
                break
            time.sleep(2)
        with psycopg.connect(settings.database_url) as connection:
            connection.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            connection.execute("DELETE FROM audit_log WHERE actor_id=ANY(%s)", (identities,))
            connection.execute("DELETE FROM users WHERE user_id=ANY(%s)", (identities,))
        for user in reversed(users):
            user.delete()
