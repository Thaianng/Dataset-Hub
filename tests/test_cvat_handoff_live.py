"""Run inside cvat_server against real Hub, S3 and CVAT.

A reviewer compares a job frame with the labels it was handed to the annotator with. That baseline
must stay fixed while the annotator edits and after the accepted work is synchronized back to the Hub."""

import hashlib
import io
import os
import secrets
import time
from uuid import UUID, uuid4

from test_cvat_orientation_live import accept_job, checked  # runs django.setup()
from test_cvat_attribute_review_live import QUALITY, accept_again, box, frames_by_hash, only_job, save_shapes

import psycopg
import pytest
import requests
from django.contrib.auth import get_user_model
from PIL import Image, ImageDraw
from rest_framework.authtoken.models import Token

from cvat.apps.engine.models import Job
from storage_api.auth import hash_api_key
from storage_api.settings import load_settings

BASE = "http://cvat-server:8080/api"
HUB = BASE + "/dataset-hub/v1"


def frame_names(api: requests.Session, task: int) -> list[str]:
    return [frame["name"] for frame in checked(api.get(BASE + f"/tasks/{task}/data/meta", timeout=30), 200).json()["frames"]]


def handoff(session: requests.Session, job: int, name: str, code: int = 200) -> dict:
    return checked(session.get(HUB + f"/cvat/jobs/{job}/handoff-shapes", params={"name": name}, timeout=60), code).json()


def summary(result: dict) -> list[tuple[list[float], list[str]]]:
    return sorted((shape["points"], [attribute["value"] for attribute in shape["attributes"]]) for shape in result["shapes"])


@pytest.mark.usefixtures("active_workforce_quota")
def test_handoff_baseline_survives_edits_and_sync() -> None:
    token = os.environ["CVAT_ACCESS_TOKEN"]
    api = requests.Session()
    api.headers["Authorization"] = ("Bearer " if "." in token else "Token ") + token
    dataset = str(uuid4())
    slug = "handoff-" + dataset
    root = HUB + "/datasets/" + dataset
    identities: list[UUID] = []
    accounts: list = []
    checked(api.post(HUB + "/datasets", json={"dataset_id": dataset, "slug": slug, "pretty_name": "Handoff compare",
        "task_categories": ["object-detection"]}, timeout=30), 201)
    try:
        hashes = []
        for index in range(2):
            page = Image.new("RGB", (400, 300), "white")
            ImageDraw.Draw(page).text((20, 20), f"{dataset}: page {index}", fill="black")
            output = io.BytesIO()
            page.save(output, format="PNG")
            content = output.getvalue()
            hashes.append(hashlib.sha256(content).hexdigest())
            item = checked(api.post(HUB + "/uploads/direct", data={"dataset_id": dataset, "source_system": "handoff",
                "expand_archives": "false"}, files={"files": (f"page-{index}.png", content, "image/png")}, timeout=30), 200).json()["items"][0]
            checked(api.post(HUB + "/ingest/commit", json={"dataset_id": dataset, "batch_id": str(uuid4()), "source_system": "handoff",
                "items": [{"landing_key": item["landing_key"], "original_name": item["original_name"]}]}, timeout=30), 200)
        provision = {"task": "object-detection", "labels": ["paragraph"], "capacity": 10}

        # Round 1: the task starts empty, so its baseline stays empty after its own work is accepted.
        first_task = checked(api.post(root + "/cvat/provision", json=provision, timeout=120), 201).json()[0]["task_id"]
        first_job = only_job(api, first_task)
        label = checked(api.get(BASE + f"/labels?job_id={first_job}", timeout=30), 200).json()["results"][0]
        checked(api.patch(BASE + f"/labels/{label['id']}", json={"attributes": [QUALITY]}, timeout=30), 200)
        label = checked(api.get(BASE + f"/labels?job_id={first_job}", timeout=30), 200).json()["results"][0]
        spec = label["attributes"][0]["id"]
        frames = frames_by_hash(api, first_task)
        save_shapes(api, first_job, [box(frames[hashes[0]], label["id"], spec, "blurry"),
                                     box(frames[hashes[1]], label["id"], spec, "clear")])
        accept_job(api, BASE, root, first_job, 2, identities, accounts)
        first_names = frame_names(api, first_task)
        assert all(handoff(api, first_job, name)["shapes"] == [] for name in first_names)
        print("PASS 1: an empty hand-off stays empty after the job's accepted labels reach the Hub", flush=True)

        # Round 2: a fresh task is handed the accepted labels.
        for _ in range(15):
            deleted = api.delete(root + "/cvat/assignment", timeout=120)
            if deleted.status_code != 409:
                break
            time.sleep(2)
        checked(deleted, 200)
        task = checked(api.post(root + "/cvat/provision", json=provision, timeout=120), 201).json()[0]["task_id"]
        job = only_job(api, task)
        names = frame_names(api, task)
        frames = frames_by_hash(api, task)
        page = names[frames[hashes[0]]]
        expected = handoff(api, job, page)
        assert expected["frame"] == frames[hashes[0]]
        assert summary(expected) == [([20.0, 30.0, 120.0, 180.0], ["blurry"])], expected
        native = checked(api.get(BASE + f"/jobs/{job}/annotations", timeout=30), 200).json()
        imported = [shape for shape in native["shapes"] if shape["frame"] == expected["frame"]]
        assert [(shape["label_id"], shape["points"], shape["attributes"]) for shape in imported] == \
            [(shape["label_id"], shape["points"], shape["attributes"]) for shape in expected["shapes"]], (imported, expected)
        print("PASS 2: the baseline equals what CVAT imported into the new job", flush=True)

        # The annotator corrects page 0 (moves the box, changes the attribute) and adds a box on page 1.
        label = checked(api.get(BASE + f"/labels?job_id={job}", timeout=30), 200).json()["results"][0]
        spec = label["attributes"][0]["id"]
        moved = box(frames[hashes[0]], label["id"], spec, "clear") | {"points": [25, 30, 140, 190]}
        added = box(frames[hashes[1]], label["id"], spec, "blurry") | {"points": [200, 100, 300, 200]}
        save_shapes(api, job, [moved, box(frames[hashes[1]], label["id"], spec, "clear"), added])
        assert summary(handoff(api, job, page)) == summary(expected)
        accept_again(api, job, 2, accounts[-2], accounts[-1])
        deadline = time.monotonic() + 120
        while True:  # the accepted job reaches the Hub through the background synchronizer
            working = checked(api.post(root + f"/workspace/images/{hashes[0]}", json={"version": None, "revision": None,
                "history_cursor": None}, timeout=30), 200).json()["labels"]
            if [entry["label"]["annotations"][0]["attributes"] for entry in working] == [{"quality": "clear"}]:
                break
            assert time.monotonic() < deadline, working
            time.sleep(2)
        assert working[0]["source_system"] == "cvat", working
        after = handoff(api, job, page)
        assert summary(after) == summary(expected) and after["handed_off_at"] == expected["handed_off_at"], after
        second = handoff(api, job, names[frames[hashes[1]]])
        assert summary(second) == [([20.0, 30.0, 120.0, 180.0], ["clear"])], second
        print("PASS 3: after edits and the accepted sync the Hub shows 'clear', the hand-off still shows 'blurry'", flush=True)

        # Access follows the job: its reviewer may compare at any stage, its annotator only while annotating,
        # and another annotator never.
        annotator, reviewer = accounts[-2], accounts[-1]
        stage = Job.objects.get(pk=job).stage
        Job.objects.filter(pk=job).update(assignee=annotator)
        sessions = {}
        for user in (annotator, reviewer):
            sessions[user.pk] = requests.Session()
            sessions[user.pk].headers["Authorization"] = "Token " + Token.objects.get_or_create(user=user)[0].key
        assert stage != "annotation", stage
        assert summary(handoff(sessions[reviewer.pk], job, page)) == summary(expected)
        handoff(sessions[annotator.pk], job, page, 403)
        Job.objects.filter(pk=job).update(stage="annotation")
        assert summary(handoff(sessions[annotator.pk], job, page)) == summary(expected)
        Job.objects.filter(pk=job).update(stage=stage)
        outsider = get_user_model().objects.create_user(username=f"handoff-outsider-{uuid4().hex}",
            password=secrets.token_urlsafe(24))
        accounts.append(outsider)
        identity = uuid4()
        identities.append(identity)
        with psycopg.connect(load_settings().database_url) as db:
            db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,false,true,%s)",
                (identity, outsider.username, outsider.pk, hash_api_key("dh_" + secrets.token_urlsafe(32))))
        stranger = requests.Session()
        stranger.headers["Authorization"] = "Token " + Token.objects.create(user=outsider).key
        stranger_code = stranger.get(HUB + f"/cvat/jobs/{job}/handoff-shapes", params={"name": page}, timeout=30).status_code
        assert stranger_code in {403, 404}, stranger_code
        handoff(api, job, "images/" + "0" * 64 + ".png", 404)
        handoff(api, job, "not-a-hub-frame.png", 422)
        print(f"PASS 4: job reviewer and annotating assignee can compare; another annotator gets {stranger_code}; foreign frames are refused",
              flush=True)
    finally:
        for attempt in range(5):
            response = api.delete(root, timeout=120)
            if response.status_code != 409 or attempt == 4:
                checked(response, 204)
                break
            time.sleep(2)
        with psycopg.connect(load_settings().database_url) as db:
            db.execute("DELETE FROM workforce_team_drafts WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM dataset_members WHERE user_id=ANY(%s)", (identities,))
            db.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            db.execute("DELETE FROM audit_log WHERE actor_id=ANY(%s)", (identities,))
            db.execute("DELETE FROM users WHERE user_id=ANY(%s)", (identities,))
        for account in accounts:
            account.delete()


if __name__ == "__main__":
    from workforce_quota import workforce_quota

    with workforce_quota(active=True):
        test_handoff_baseline_survives_edits_and_sync()
