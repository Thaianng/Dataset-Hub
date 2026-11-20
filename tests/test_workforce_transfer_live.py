"""Exercise native frame partitions and quota protection against both real databases."""

import os
import secrets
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
from cvat.apps.engine.models import (
    AttributeSpec, Data, HubAllocation, HubAnnotatorCapacity, HubFrameProgress,
    HubJobProgress, HubRejectionCount, Image, Job, Label, Segment, Task,
)
from cvat.apps.dataset_hub.job_frames import relative_frames
from cvat.apps.dataset_hub.workforce_capacity import capacity_transaction
from cvat.apps.dataset_hub.workforce_transfer import balance_new_people
from storage_api.auth import hash_api_key
from storage_api.database import DatabaseConnector
from storage_api.settings import load_settings


def check(response: requests.Response, status: int) -> requests.Response:
    assert response.status_code == status, f"{response.status_code}: {response.text}"
    return response


@pytest.mark.usefixtures("active_workforce_quota")
def test_transfer() -> None:
    base = "http://cvat-server:8080/api"
    dataset = uuid4()
    identities = [uuid4() for _ in range(3)]
    users = []
    database_url = load_settings().database_url
    task = None
    data = None
    try:
        for index, identity in enumerate(identities):
            user = get_user_model().objects.create_user(username="transfer-check-" + identity.hex,
                password=secrets.token_urlsafe(24), is_superuser=index == 0, is_staff=index == 0)
            users.append(user)
            with psycopg.connect(database_url) as db:
                db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,%s,%s,%s)",
                    (identity, user.username, user.pk, index == 0, index != 0, hash_api_key("dh_" + secrets.token_urlsafe(32))))
        headers = [{"Authorization": "Token " + Token.objects.create(user=user).key} for user in users]
        root = f"{base}/dataset-hub/v1/datasets/{dataset}"
        with psycopg.connect(database_url) as db:
            db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,%s,%s)",
                (dataset, "transfer-check-" + dataset.hex, "Transfer integration", identities[0]))
            hashes = [bytes(row[0]) for row in db.execute("SELECT DISTINCT content_sha256 FROM image_aliases WHERE discarded_at IS NULL AND superseded_by IS NULL ORDER BY content_sha256 LIMIT 6")]
            assert len(hashes) == 6
            for frame, digest in enumerate(hashes):
                db.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,original_name,landing_key,batch_id,attrs,ingest_date)
                    VALUES(%s,%s,%s,'test',%s,%s,'test',jsonb_build_object('custom_source',jsonb_build_object('document_id',%s::text)),CURRENT_DATE)""",
                    (uuid4(), digest, dataset, f"{frame}.png", f"test/{dataset}/{frame}", "document" if frame < 2 else f"page-{frame}"))
        data = Data.objects.create(size=6, stop_frame=5, image_quality=100, chunk_size=6, storage_method="cache")
        task = Task.objects.create(name="Transfer fixture", owner=users[0], data=data, mode="annotation", dimension="2d", overlap=0, media_type="image")
        for frame, digest in enumerate(hashes):
            Image.objects.create(data=data, frame=frame, path=digest.hex() + ".png", width=100, height=100)
        with psycopg.connect(database_url) as db:
            db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection',%s,%s,false)",
                (task.pk, dataset, task.name, users[0].username))
        check(requests.put(root + "/workforce/planning/team", headers=headers[0], json={"revision": 0,
            "manager_id": str(identities[0]), "reviewer_ids": [str(identities[0])],
            "annotator_ids": [str(identity) for identity in identities[1:]]}, timeout=30), 200)
        job = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=5),
            type="annotation", stage="annotation", state="new", assignee=users[1])
        label = Label.objects.create(task=task, name="Table")
        attribute = AttributeSpec.objects.create(label=label, name="content", mutable=False, input_type="text", default_value="", values="")
        url = f"{base}/jobs/{job.pk}/annotations"
        shapes = [{"type": "rectangle", "frame": frame, "label_id": label.pk, "points": [0, 0, 10, 10],
            "occluded": False, "outside": False, "z_order": 0, "rotation": 0, "group": 0,
            "attributes": [{"spec_id": attribute.pk, "value": f"<table><tr><td>{frame}</td></tr></table>"}]}
            for frame in range(6)]
        # Initial labels are imported before human work starts.
        check(requests.put(url, headers=headers[0], json={"shapes": shapes, "tags": [], "tracks": []}, timeout=30), 200)
        HubFrameProgress.objects.filter(job=job).delete()
        loaded = check(requests.get(url, headers=headers[1], timeout=30), 200)
        original = loaded.json()
        HubFrameProgress.objects.create(job=job, frame=0, edited_at=timezone.now(), edited_by=users[1].pk)
        HubFrameProgress.objects.create(job=job, frame=2, confirmed_at=timezone.now(), confirmed_by=users[1].pk)
        HubAnnotatorCapacity.objects.create(user=users[2], max_active_images=2, revision=1)
        HubRejectionCount.objects.create(dataset_id=dataset, annotator_id=users[1].pk, unit_key=f"job:{job.pk}", count=2)
        transfer_url = root + f"/workforce/jobs/{job.pk}/transfer"
        check(requests.get(transfer_url, headers=headers[1], timeout=30), 403)
        preview = check(requests.get(transfer_url, headers=headers[0], timeout=30), 200).json()
        assert (preview["movable_images"], preview["protected_images"]) == (3, 3), preview
        moved = check(requests.post(transfer_url, headers=headers[0], json={"revision": preview["revision"], "assignee_id": users[2].pk}, timeout=30), 200).json()
        assert (moved["images"], moved["remaining_images"]) == (2, 4), moved
        child = Job.objects.select_related("segment__task__data").get(pk=moved["job_id"])
        job.refresh_from_db()
        assert relative_frames(job) == {0, 1, 2, 5} and relative_frames(child) == {3, 4}
        assert HubRejectionCount.objects.get(dataset_id=dataset, annotator_id=users[1].pk, unit_key=f"job:{child.pk}").count == 2
        check(requests.put(url, headers={**headers[0], "X-Hub-Assignment": loaded.headers["X-Hub-Assignment"]}, json=original, timeout=30), 409)
        check(requests.post(transfer_url, headers=headers[0], json={"revision": preview["revision"], "assignee_id": users[2].pk}, timeout=30), 409)
        for current, person, expected in [(job, 1, {0, 1, 2, 5}), (child, 2, {3, 4})]:
            annotations_url = f"{base}/jobs/{current.pk}/annotations"
            response = check(requests.get(annotations_url, headers=headers[person], timeout=30), 200)
            annotations = response.json()
            assert {shape["frame"] for shape in annotations["shapes"]} == expected
            assert {shape["id"] for shape in annotations["shapes"]} == {shape["id"] for shape in original["shapes"] if shape["frame"] in expected}
            for shape in annotations["shapes"]:
                assert shape["attributes"][0]["value"] == f'<table><tr><td>{shape["frame"]}</td></tr></table>'
            safe_headers = {**headers[person], "X-Hub-Assignment": response.headers["X-Hub-Assignment"]}
            annotations["shapes"] = [{key: value for key, value in shape.items() if key != "id"} for shape in annotations["shapes"]]
            check(requests.put(annotations_url, headers=safe_headers, json=annotations, timeout=30), 200)
            invalid = {**annotations, "shapes": [shapes[next(frame for frame in range(6) if frame not in expected)]]}
            check(requests.put(annotations_url, headers=safe_headers, json=invalid, timeout=30), 400)
            meta = check(requests.get(f"{base}/jobs/{current.pk}/data/meta", headers=headers[person], timeout=30), 200).json()
            assert set(meta["included_frames"]) == expected, meta
        task_url = f"{base}/tasks/{task.pk}/annotations"
        check(requests.put(task_url, headers=headers[0], json={"shapes": shapes, "tags": [], "tracks": []}, timeout=30), 200)
        for current, expected in [(job, {0, 1, 2, 5}), (child, {3, 4})]:
            result = check(requests.get(f"{base}/jobs/{current.pk}/annotations", headers=headers[0], timeout=30), 200).json()
            assert {shape["frame"] for shape in result["shapes"]} == expected
        job.refresh_from_db()
        check(requests.post(transfer_url, headers=headers[0], json={"revision": job.hub_assignment_revision, "assignee_id": users[2].pk}, timeout=30), 409)
        HubAnnotatorCapacity.objects.filter(user=users[2]).update(max_active_images=None)
        database = DatabaseConnector(database_url, 1, 4)
        database._pool.open(wait=True, timeout=30)
        lock = database.try_acquire_dataset_version_lock(dataset)
        assert lock is not None
        try:
            with capacity_transaction():
                assert balance_new_people(database, dataset, {users[2].pk}, [task.pk]) == 1
            job.refresh_from_db()
            assert relative_frames(job) == {0, 1, 2}
            assert sorted(row.segment.frame_count for row in Job.objects.filter(segment__task=task, assignee=users[2]).select_related("segment__task__data")) == [1, 2]
        finally:
            database.release_dataset_version_lock(lock, dataset)
            database.close()
        HubJobProgress.objects.filter(job=job).update(complete=False)
        legacy = check(requests.get(transfer_url, headers=headers[0], timeout=30), 200).json()
        assert legacy["movable_images"] == 0 and legacy["reason"]
        print("PASS: document protection, confirmed/edited pages, quota-limited partition, preserved IDs/HTML, reject history, permission, stale Save, frame membership, metadata, native task import, quota overflow, automatic rebalancing and legacy protection", flush=True)
    finally:
        HubAllocation.objects.filter(dataset_id=dataset).delete()
        HubRejectionCount.objects.filter(dataset_id=dataset).delete()
        with psycopg.connect(database_url) as db:
            db.execute("DELETE FROM workforce_team_drafts WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM dataset_members WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM cvat_tasks WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM image_aliases WHERE dataset_id=%s", (dataset,))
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

    with workforce_quota(active=True):
        test_transfer()
