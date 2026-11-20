"""Run inside cvat_server against real Hub, S3 and CVAT.

A custom attribute created in CVAT survives review, versions, a fresh task, the Viewer and version diff."""

import hashlib
import io
import os
import time
from uuid import UUID, uuid4

from test_cvat_orientation_live import accept_job, checked  # runs django.setup()

import psycopg
import pytest
import requests
from PIL import Image, ImageDraw
from rest_framework.authtoken.models import Token

from cvat.apps.engine.models import Job
from storage_api.cvat_annotations import frame_hash
from storage_api.settings import load_settings

BASE = "http://cvat-server:8080/api"
HUB = BASE + "/dataset-hub/v1"
QUALITY = {"name": "quality", "mutable": True, "input_type": "select", "default_value": "clear", "values": ["clear", "blurry"]}


def only_job(api: requests.Session, task: int) -> int:
    jobs = checked(api.get(BASE + f"/jobs?task_id={task}", timeout=30), 200).json()["results"]
    assert len(jobs) == 1, jobs
    return jobs[0]["id"]


def frames_by_hash(api: requests.Session, task: int) -> dict[str, int]:
    meta = checked(api.get(BASE + f"/tasks/{task}/data/meta", timeout=30), 200).json()
    return {frame_hash(frame["name"]): index for index, frame in enumerate(meta["frames"])}


def save_shapes(api: requests.Session, job: int, shapes: list[dict]) -> None:
    url = BASE + f"/jobs/{job}/annotations"
    for _ in range(10):
        loaded = checked(api.get(url, timeout=30), 200)
        guards = {"X-Hub-Generation": loaded.headers["X-Hub-Generation"], "X-Hub-Assignment": loaded.headers["X-Hub-Assignment"]}
        saved = api.put(url, headers=guards, json={"version": 0, "tags": [], "tracks": [], "shapes": shapes}, timeout=30)
        if saved.status_code != 409:
            checked(saved, 200)
            return
        time.sleep(2)  # the allocator may assign the job between load and save
    checked(saved, 200)


def box(frame: int, label: int, spec: int, value: str) -> dict:
    return {"type": "rectangle", "frame": frame, "label_id": label, "points": [20, 30, 120, 180], "occluded": False,
            "outside": False, "z_order": 0, "rotation": 0, "group": 0, "attributes": [{"spec_id": spec, "value": value}]}


def viewer_attributes(api: requests.Session, root: str, digest: str, version: str | None) -> dict:
    image = checked(api.post(root + f"/workspace/images/{digest}", json={"version": version, "revision": None,
        "history_cursor": None}, timeout=30), 200).json()
    assert len(image["labels"]) == 1, image["labels"]
    label = image["labels"][0]["label"]
    assert image["labels"][0]["attribute_definitions"] == {"paragraph": [QUALITY]}, image["labels"][0]
    return label["annotations"][0]["attributes"]


def accept_again(api: requests.Session, job: int, frames: int, annotator, reviewer) -> None:
    Job.objects.filter(pk=job).exclude(assignee=annotator).update(assignee=annotator)
    sessions = {}
    for role, user in (("annotator", annotator), ("reviewer", reviewer)):
        session = requests.Session()
        session.headers["Authorization"] = "Token " + Token.objects.get_or_create(user=user)[0].key
        sessions[role] = session
    url = BASE + f"/jobs/{job}"
    checked(sessions["annotator"].patch(url, json={"stage": "validation", "state": "new"}, timeout=30), 200)
    for frame in range(frames):
        review = BASE + f"/dataset-hub/v1/cvat/jobs/{job}/frames/{frame}/review"
        current = checked(sessions["reviewer"].get(review, timeout=30), 200).json()
        checked(sessions["reviewer"].post(review, json={"revision": current["revision"], "action": "accepted", "reason": ""}, timeout=30), 200)
    checked(sessions["reviewer"].patch(url, json={"stage": "acceptance", "state": "new"}, timeout=30), 200)
    checked(api.patch(url, json={"state": "completed"}, timeout=30), 200)


def freeze(api: requests.Session, dataset: str, slug: str, name: str) -> dict:
    return checked(api.post(HUB + "/versions", json={"dataset_id": dataset, "dataset_name": slug, "dataset_version": name,
        "created_by": "roundtrip", "selector": {"dataset_id": dataset}}, timeout=180), 201).json()


@pytest.mark.usefixtures("active_workforce_quota")
def test_attribute_review_round_trip() -> None:
    token = os.environ["CVAT_ACCESS_TOKEN"]
    api = requests.Session()
    api.headers["Authorization"] = ("Bearer " if "." in token else "Token ") + token
    dataset = str(uuid4())
    slug = "attr-roundtrip-" + dataset
    root = HUB + "/datasets/" + dataset
    identities: list[UUID] = []
    accounts: list = []
    checked(api.post(HUB + "/datasets", json={"dataset_id": dataset, "slug": slug, "pretty_name": "Attribute round trip",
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
            item = checked(api.post(HUB + "/uploads/direct", data={"dataset_id": dataset, "source_system": "roundtrip",
                "expand_archives": "false"}, files={"files": (f"page-{index}.png", content, "image/png")}, timeout=30), 200).json()["items"][0]
            checked(api.post(HUB + "/ingest/commit", json={"dataset_id": dataset, "batch_id": str(uuid4()), "source_system": "roundtrip",
                "items": [{"landing_key": item["landing_key"], "original_name": item["original_name"]}]}, timeout=30), 200)
        provision = {"task": "object-detection", "labels": ["paragraph"], "capacity": 10}
        task = checked(api.post(root + "/cvat/provision", json=provision, timeout=120), 201).json()[0]["task_id"]
        job = only_job(api, task)

        # 1. The attribute is created in CVAT, not uploaded.
        label = checked(api.get(BASE + f"/labels?job_id={job}", timeout=30), 200).json()["results"][0]
        assert label["name"] == "paragraph" and label["attributes"] == [], label
        checked(api.patch(BASE + f"/labels/{label['id']}", json={"attributes": [QUALITY]}, timeout=30), 200)
        label = checked(api.get(BASE + f"/labels?job_id={job}", timeout=30), 200).json()["results"][0]
        spec = label["attributes"][0]["id"]
        frames = frames_by_hash(api, task)
        save_shapes(api, job, [box(frames[hashes[0]], label["id"], spec, "blurry"), box(frames[hashes[1]], label["id"], spec, "clear")])
        print("PASS 1: attribute created on the CVAT label and set on both pages", flush=True)

        # 2. Unreviewed labels stay out of versions; after acceptance they are frozen with the attribute.
        draft = freeze(api, dataset, slug, "attr-draft")
        assert draft["pending_annotation_sets"] == 0, draft
        assert not checked(api.post(root + f"/workspace/images/{hashes[0]}", json={"version": "attr-draft", "revision": None,
            "history_cursor": None}, timeout=30), 200).json()["labels"]
        accept_job(api, BASE, root, job, 2, identities, accounts)
        first = freeze(api, dataset, slug, "attr-v1")
        assert first["member_count"] == 2, first
        assert viewer_attributes(api, root, hashes[0], "attr-v1") == {"quality": "blurry"}
        assert viewer_attributes(api, root, hashes[1], "attr-v1") == {"quality": "clear"}
        print("PASS 2: draft version holds no unreviewed labels; accepted version and Viewer show the CVAT attribute", flush=True)

        # 3. A fresh task recreates the spec from the stored definition and writes the value back.
        for _ in range(15):
            deleted = api.delete(root + "/cvat/assignment", timeout=120)
            if deleted.status_code != 409:
                break
            time.sleep(2)
        checked(deleted, 200)
        task = checked(api.post(root + "/cvat/provision", json=provision, timeout=120), 201).json()[0]["task_id"]
        job = only_job(api, task)
        label = checked(api.get(BASE + f"/labels?job_id={job}", timeout=30), 200).json()["results"][0]
        attribute = label["attributes"][0]
        assert {key: attribute[key] for key in QUALITY} == QUALITY, label
        frames = frames_by_hash(api, task)
        native = checked(api.get(BASE + f"/jobs/{job}/annotations", timeout=30), 200).json()
        values = {shape["frame"]: shape["attributes"][0]["value"] for shape in native["shapes"]}
        assert values == {frames[hashes[0]]: "blurry", frames[hashes[1]]: "clear"}, native["shapes"]
        print("PASS 3: regrouped task recreated the quality spec and restored both values", flush=True)

        # 4. Edit one page, accept again, and compare the two versions.
        save_shapes(api, job, [box(frames[hashes[0]], label["id"], attribute["id"], "clear"),
                               box(frames[hashes[1]], label["id"], attribute["id"], "clear")])
        accept_again(api, job, 2, accounts[-2], accounts[-1])
        second = freeze(api, dataset, slug, "attr-v2")
        assert second["member_count"] == 2, second
        assert viewer_attributes(api, root, hashes[0], "attr-v2") == {"quality": "clear"}
        assert viewer_attributes(api, root, hashes[0], None) == {"quality": "clear"}
        diff = checked(api.post(root + "/versions/diff", json={"before": "attr-v1", "after": "attr-v2", "offset": 0, "limit": 30},
            timeout=60), 200).json()
        changed = {item["image"]["content_sha256"] for item in diff["items"] if item["labels_changed"]}
        assert changed == {hashes[0]} and diff["labels_changed_count"] == 1, diff
        before = diff["items"][0]["labels_before"][0]["label"]["annotations"][0]["attributes"]
        after = diff["items"][0]["labels_after"][0]["label"]["annotations"][0]["attributes"]
        assert (before, after) == ({"quality": "blurry"}, {"quality": "clear"}), diff["items"][0]
        print("PASS 4: version diff lists only the edited page; before/after Viewer reads give blurry -> clear", flush=True)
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
        test_attribute_review_round_trip()
