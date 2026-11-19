"""Exercise real native Save and frame confirmation APIs with disposable records.

Run inside cvat_server; no deployed quota or existing labels are changed.
"""

import os
import secrets
from uuid import uuid4
from typing import Literal

import django
import psycopg
import requests
from pydantic import BaseModel

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.authtoken.models import Token
from cvat.apps.engine.models import AttributeSpec, Data, HubAllocation, HubFrameProgress, HubJobProgress, Job, Label, Segment, Task
from storage_api.auth import hash_api_key
from storage_api.settings import load_settings


class FrameState(BaseModel):
    status: Literal["untouched", "edited", "confirmed", "unknown"]
    fingerprint: str
    generation: int
    can_confirm: bool


def test_progress() -> None:
    root = "http://cvat-server:8080/api"
    dataset = uuid4()
    identities = [uuid4() for _ in range(3)]
    users, tasks, data_rows = [], [], []
    database_url = load_settings().database_url
    try:
        for index, identity in enumerate(identities):
            user = get_user_model().objects.create_user(username="frame-progress-" + identity.hex,
                password=secrets.token_urlsafe(24), is_superuser=index == 0, is_staff=index == 0)
            users.append(user)
            with psycopg.connect(database_url) as db:
                db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,%s,%s,%s)",
                    (identity, user.username, user.pk, index == 0, index != 0, hash_api_key("dh_" + secrets.token_urlsafe(32))))
        headers = [{"Authorization": "Token " + Token.objects.create(user=user).key} for user in users]
        with psycopg.connect(database_url) as db:
            db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,%s,%s)",
                (dataset, "frame-progress-" + dataset.hex, "Frame progress fixture", identities[0]))
        data = Data.objects.create(size=4, stop_frame=3, image_quality=100, chunk_size=4)
        data_rows.append(data)
        task = Task.objects.create(name="Frame progress fixture", owner=users[0], data=data, mode="annotation")
        tasks.append(task)
        with psycopg.connect(database_url) as db:
            db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection',%s,%s,false)",
                (task.pk, dataset, task.name, users[0].username))
        response = requests.put(f"{root}/dataset-hub/v1/datasets/{dataset}/workforce/planning/team", headers=headers[0],
            json={"revision": 0, "manager_id": str(identities[0]), "reviewer_ids": [str(identities[0])],
                "annotator_ids": [str(identity) for identity in identities[1:]]}, timeout=20)
        assert response.status_code == 200, response.text
        job = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=2),
            type="annotation", stage="annotation", state="new", assignee=users[1])
        legacy = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=3, stop_frame=3),
            type="annotation", stage="annotation", state="in progress", assignee=users[1], hub_started_at=timezone.now())
        label = Label.objects.create(task=task, name="Table")
        attribute = AttributeSpec.objects.create(label=label, name="content", mutable=False, input_type="text", default_value="", values="")
        annotations_url = f"{root}/jobs/{job.pk}/annotations"
        progress_url = f"{root}/dataset-hub/v1/cvat/jobs/{job.pk}/frames"

        preparation_url = f"{root}/dataset-hub/v1/cvat/jobs/{job.pk}/objects"
        prepared = requests.post(preparation_url, headers=headers[1], timeout=20)
        assert prepared.status_code == 200 and prepared.json() == {"migrated": 0, "task_categories": []}, prepared.text
        with psycopg.connect(database_url) as db:
            db.execute("INSERT INTO dataset_members(dataset_id,user_id,role,added_by) VALUES(%s,%s,'viewer',%s)",
                (dataset, identities[2], identities[0]))
        denied_preparation = requests.post(preparation_url, headers=headers[2], timeout=20)
        assert denied_preparation.status_code == 403, denied_preparation.text
        for method, path in [("GET", f"/cvat/jobs/{job.pk}/objects"), ("POST", f"/cvat/jobs/{job.pk}/objects/extra"),
                             ("GET", "/me"), ("GET", f"/datasets/{dataset}"), ("POST", f"/cvat/tasks/{task.pk}/document-labels")]:
            denied_hub = requests.request(method, f"{root}/dataset-hub/v1{path}", headers=headers[1], timeout=20)
            assert denied_hub.status_code == 403, (method, path, denied_hub.text)

        def read(frame: int) -> FrameState:
            result = requests.get(f"{progress_url}/{frame}/progress", headers=headers[1], timeout=20)
            assert result.status_code == 200, result.text
            return FrameState.model_validate(result.json())

        def confirm(frame: int, state: FrameState) -> requests.Response:
            return requests.post(f"{progress_url}/{frame}/progress", headers=headers[1],
                json=state.model_dump(include={"fingerprint", "generation"}), timeout=20)

        opened = requests.get(annotations_url, headers=headers[1], timeout=20)
        assert opened.status_code == 200, opened.text
        assert HubJobProgress.objects.get(job=job).complete
        assert read(0).status == "untouched"
        denied = requests.get(f"{progress_url}/0/progress", headers=headers[2], timeout=20)
        assert denied.status_code == 403, denied.text
        outside = requests.get(f"{progress_url}/3/progress", headers=headers[1], timeout=20)
        assert outside.status_code == 400, outside.text
        stale = read(1)
        shape = {"type": "rectangle", "frame": 0, "label_id": label.pk, "points": [0, 0, 10, 10],
            "occluded": False, "outside": False, "z_order": 0, "rotation": 0, "group": 0,
            "attributes": [{"spec_id": attribute.pk, "value": "<table><tr><td>A</td></tr></table>"}]}
        created = requests.patch(annotations_url + "?action=create", headers=headers[1],
            json={"shapes": [shape], "tags": [], "tracks": []}, timeout=20)
        assert created.status_code == 200, created.text
        assert read(0).status == "edited" and read(1).status == "untouched"
        rejected = confirm(1, stale)
        assert rejected.status_code == 409, rejected.text
        original = requests.get(annotations_url, headers=headers[1], timeout=20).json()
        original["shapes"] = [{key: value for key, value in item.items() if key != "id"} for item in original["shapes"]]
        previous_time = HubFrameProgress.objects.get(job=job, frame=0).edited_at
        unchanged = requests.put(annotations_url, headers=headers[1], json=original, timeout=20)
        assert unchanged.status_code == 200, unchanged.text
        assert HubFrameProgress.objects.get(job=job, frame=0).edited_at == previous_time
        changed = requests.get(annotations_url, headers=headers[1], timeout=20).json()
        changed["shapes"][0]["attributes"][0]["value"] = "<table><tr><td>B</td></tr></table>"
        html_save = requests.patch(annotations_url + "?action=update", headers=headers[1], json=changed, timeout=20)
        assert html_save.status_code == 200, html_save.text
        assert HubFrameProgress.objects.get(job=job, frame=0).edited_at > previous_time
        reverted = requests.delete(annotations_url, headers=headers[1], timeout=20)
        assert reverted.status_code == 204, reverted.text
        assert read(0).status == "edited"
        checked = confirm(1, read(1))
        assert checked.status_code == 200 and checked.json()["status"] == "confirmed", checked.text
        again = confirm(1, read(1))
        assert again.status_code == 200 and HubFrameProgress.objects.filter(job=job, frame=1).count() == 1
        legacy_state = requests.get(f"{root}/dataset-hub/v1/cvat/jobs/{legacy.pk}/frames/3/progress", headers=headers[1], timeout=20)
        assert legacy_state.status_code == 200 and legacy_state.json()["status"] == "unknown", legacy_state.text
        stats = requests.get(root + "/dataset-hub/v1/admin/workforce/capacity", headers=headers[0], timeout=20)
        assert stats.status_code == 200, stats.text
        row = next(item for item in stats.json()["items"] if item["cvat_id"] == users[1].pk)
        assert (row["edited_images"], row["confirmed_images"], row["untouched_images"], row["unknown_images"]) == (1, 1, 1, 1), row
        moved = requests.patch(f"{root}/jobs/{job.pk}", headers=headers[0], json={"assignee": users[2].pk}, timeout=20)
        assert moved.status_code == 200, moved.text
        blocked = confirm(2, FrameState.model_validate(checked.json()))
        assert blocked.status_code == 403, blocked.text
        assert HubFrameProgress.objects.filter(job=job).count() == 2
        print("PASS: open/no-op Save, edits and HTML, revert protection, unchanged confirmation, stale confirmation, frame bounds, legacy unknown, statistics, handoff permission and durable evidence")
    finally:
        HubAllocation.objects.filter(dataset_id=dataset).delete()
        with psycopg.connect(database_url) as db:
            db.execute("DELETE FROM workforce_team_drafts WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM dataset_members WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM cvat_tasks WHERE dataset_id=%s", (dataset,))
            db.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            db.execute("DELETE FROM audit_log WHERE dataset_id=%s OR actor_id=ANY(%s)", (dataset, identities))
            db.execute("DELETE FROM datasets WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM users WHERE user_id=ANY(%s)", (identities,))
        for task in tasks:
            task.delete()
        for data in data_rows:
            if data.pk is not None:
                data.delete()
        for user in users:
            user.delete()


if __name__ == "__main__":
    test_progress()
