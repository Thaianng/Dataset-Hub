"""Run inside cvat_server against real Hub, S3, CVAT and immutable versions."""

import hashlib
import io
import os
import secrets
import time
from uuid import UUID, uuid4

import django
import psycopg
import pytest
import requests
from PIL import Image, ImageDraw
from pydantic import TypeAdapter

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token

from cvat.apps.engine.models import Job
from storage_api.auth import hash_api_key

from storage_api.cvat_annotations import CVATAnnotations, CVATDataMeta, frame_hash
from storage_api.cvat_client import CVATJobPage
from storage_api.db.cvat import CVATTaskRow
from storage_api.models import PresignBatchResponse, SearchResponse, VersionResponse
from storage_api.revert_models import WorkingState
from storage_api.settings import load_settings


def checked(response: requests.Response, expected: int) -> requests.Response:
    assert response.status_code == expected, (response.request.method, response.url, response.status_code, response.text)
    return response


def accept_job(api: requests.Session, base: str, root: str, job_id: int, frames: int,
               identities: list[UUID], accounts: list) -> None:
    """Versions take CVAT labels only after acceptance: the annotator submits, a reviewer approves
    every image, and the dataset manager (the admin running this check) completes acceptance."""
    url = load_settings().database_url
    admin = checked(api.get(base + "/users/self", timeout=30), 200).json()["id"]
    with psycopg.connect(url) as db:
        manager = db.execute("SELECT user_id FROM users WHERE cvat_user_id=%s", (admin,)).fetchone()
    assert manager is not None, "The integration credential must belong to a Hub account"
    people: dict[str, tuple[UUID, object, requests.Session]] = {}
    for role in ("annotator", "reviewer"):
        user = get_user_model().objects.create_user(username=f"exif-{role}-{uuid4().hex}", password=secrets.token_urlsafe(24))
        accounts.append(user)
        identity = uuid4()
        identities.append(identity)
        with psycopg.connect(url) as db:
            db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,false,%s,%s)",
                (identity, user.username, user.pk, role == "annotator", hash_api_key("dh_" + secrets.token_urlsafe(32))))
        session = requests.Session()
        session.headers["Authorization"] = "Token " + Token.objects.create(user=user).key
        people[role] = (identity, user, session)
    checked(api.put(root + "/workforce/planning/team", json={"revision": 0, "manager_id": str(manager[0]),
        "reviewer_ids": [str(people["reviewer"][0])], "annotator_ids": [str(people["annotator"][0])]}, timeout=30), 200)
    Job.objects.filter(pk=job_id).update(assignee=people["annotator"][1])
    job_url = base + f"/jobs/{job_id}"
    checked(people["annotator"][2].patch(job_url, json={"stage": "validation", "state": "new"}, timeout=30), 200)
    reviewer = people["reviewer"][2]
    for frame in range(frames):
        review_url = base + f"/dataset-hub/v1/cvat/jobs/{job_id}/frames/{frame}/review"
        current = checked(reviewer.get(review_url, timeout=30), 200).json()
        checked(reviewer.post(review_url, json={"revision": current["revision"], "action": "accepted", "reason": ""}, timeout=30), 200)
    checked(reviewer.patch(job_url, json={"stage": "acceptance", "state": "new"}, timeout=30), 200)
    checked(api.patch(job_url, json={"state": "completed"}, timeout=30), 200)


@pytest.mark.usefixtures("active_workforce_quota")
def test_exif_orientation() -> None:
    base = "http://cvat-server:8080/api"
    hub = base + "/dataset-hub/v1"
    token = os.environ["CVAT_ACCESS_TOKEN"]
    api = requests.Session()
    api.headers["Authorization"] = ("Bearer " if "." in token else "Token ") + token
    dataset = str(uuid4())
    slug = "exif-check-" + dataset
    root = hub + "/datasets/" + dataset
    identities: list[UUID] = []
    accounts: list = []
    checked(api.post(hub + "/datasets", json={"dataset_id": dataset, "slug": slug,
        "pretty_name": "EXIF orientation check", "task_categories": ["object-detection"]}, timeout=30), 201)
    try:
        hashes: list[str] = []
        sizes: dict[str, tuple[int, int]] = {}
        for orientation in range(1, 9):
            image = Image.new("RGB", (960, 686), "white")
            ImageDraw.Draw(image).text((20, 20), f"{dataset}: orientation {orientation}", fill="black")
            exif = Image.Exif()
            exif[274] = orientation
            output = io.BytesIO()
            image.save(output, format="JPEG", exif=exif)
            content = output.getvalue()
            digest = hashlib.sha256(content).hexdigest()
            hashes.append(digest)
            sizes[digest] = (686, 960) if orientation in {5, 6, 7, 8} else (960, 686)
            upload = PresignBatchResponse.model_validate(checked(api.post(hub + "/uploads/direct",
                data={"dataset_id": dataset, "source_system": "exif-check", "expand_archives": "false"},
                files={"files": (f"orientation-{orientation}.jpg", content, "image/jpeg")}, timeout=30), 200).json())
            assert len(upload.items) == 1
            item = upload.items[0]
            checked(api.post(hub + "/ingest/commit", json={"dataset_id": dataset, "batch_id": str(uuid4()),
                "source_system": "exif-check", "items": [{"landing_key": item.landing_key, "original_name": item.original_name}]}, timeout=30), 200)
        assignments = TypeAdapter(list[CVATTaskRow]).validate_python(checked(api.post(root + "/cvat/provision",
            json={"task": "object-detection", "labels": ["object"], "capacity": 10}, timeout=120), 201).json())
        assert len(assignments) == 1
        task = assignments[0].task_id
        jobs = CVATJobPage.model_validate(checked(api.get(base + f"/jobs?task_id={task}", timeout=30), 200).json())
        assert len(jobs.results) == 1
        meta = CVATDataMeta.model_validate(checked(api.get(base + f"/tasks/{task}/data/meta", timeout=30), 200).json())
        assert {(frame_hash(frame.name), frame.width, frame.height) for frame in meta.frames} == {
            (digest, *size) for digest, size in sizes.items()}
        labels = checked(api.get(base + f"/labels?job_id={jobs.results[0].id}", timeout=30), 200).json()
        label_id: int = labels["results"][0]["id"]
        native_url = base + f"/jobs/{jobs.results[0].id}/annotations"
        loaded = checked(api.get(native_url, timeout=30), 200)
        guards = {"X-Hub-Generation": loaded.headers["X-Hub-Generation"],
            "X-Hub-Assignment": loaded.headers["X-Hub-Assignment"]}
        checked(api.put(native_url, headers=guards, json={"version": 0, "tracks": [], "tags": [],
            "shapes": [{"type": "rectangle", "frame": index, "label_id": label_id, "points": [20, 30, 120, 180],
                "occluded": False, "outside": False, "z_order": 0, "rotation": 0, "group": 0, "attributes": []}
                for index in range(8)]}, timeout=30), 200)
        accept_job(api, base, root, jobs.results[0].id, 8, identities, accounts)
        version = VersionResponse.model_validate(checked(api.post(hub + "/versions", json={
            "dataset_id": dataset, "dataset_name": slug, "dataset_version": "before-delete",
            "created_by": "exif-check", "selector": {"dataset_id": dataset}}, timeout=120), 201).json())
        assert version.member_count == 8
        assets = SearchResponse.model_validate(checked(api.post(hub + "/assets/search",
            json={"dataset_id": dataset, "limit": 20}, timeout=30), 200).json())
        assert {item.content_sha256: (item.width, item.height) for item in assets.items} == sizes
        with psycopg.connect(load_settings().database_url) as connection:
            raw = connection.execute("SELECT width,height FROM images WHERE content_sha256=ANY(%s)",
                ([bytes.fromhex(digest) for digest in hashes],)).fetchall()
            assert raw == [(960, 686)] * 8
        state = WorkingState.model_validate(checked(api.get(root + "/working-state", timeout=30), 200).json())
        removed = WorkingState.model_validate(checked(api.post(root + "/workspace/updates", json={
            "update_id": str(uuid4()), "expected_generation": state.generation,
            "remove_hashes": [hashes[-1]], "annotation_set_ids": []}, timeout=180), 200).json())
        assert removed.reverting_to is None
        replacements = TypeAdapter(list[CVATTaskRow]).validate_python(checked(api.get(root + "/cvat/tasks", timeout=30), 200).json())
        assert len(replacements) == 1 and replacements[0].task_id != task
        replacement = replacements[0].task_id
        reduced = CVATDataMeta.model_validate(checked(api.get(base + f"/tasks/{replacement}/data/meta", timeout=30), 200).json())
        assert len(reduced.frames) == 7 and reduced.deleted_frames == []
        assert {frame_hash(frame.name) for frame in reduced.frames} == set(hashes[:-1])
        frozen = checked(api.post(root + f"/workspace/images/{hashes[-1]}", json={
            "version": "before-delete", "revision": None, "history_cursor": None}, timeout=30), 200).json()
        assert frozen["labels"][0]["label"]["annotations"][0]["bbox"] == [20, 30, 100, 150]
        restored = WorkingState.model_validate(checked(api.post(root + "/versions/before-delete/revert", json={
            "expected_generation": removed.generation, "confirm_version": "before-delete"}, timeout=180), 200).json())
        assert restored.reverting_to is None
        active = TypeAdapter(list[CVATTaskRow]).validate_python(checked(api.get(root + "/cvat/tasks", timeout=30), 200).json())
        restored_meta = CVATDataMeta.model_validate(checked(api.get(base + f"/tasks/{active[0].task_id}/data/meta", timeout=30), 200).json())
        assert {(frame_hash(frame.name), frame.width, frame.height) for frame in restored_meta.frames} == {
            (digest, *size) for digest, size in sizes.items()}
        restored_jobs = CVATJobPage.model_validate(checked(api.get(base + f"/jobs?task_id={active[0].task_id}", timeout=30), 200).json())
        annotations = CVATAnnotations.model_validate(checked(api.get(
            base + f"/jobs/{restored_jobs.results[0].id}/annotations", timeout=30), 200).json())
        assert len(annotations.shapes) == 8
        assert all(shape.points == [20, 30, 120, 180] for shape in annotations.shapes)
        versions = TypeAdapter(list[VersionResponse]).validate_python(checked(api.get(hub + "/versions/" + slug, timeout=30), 200).json())
        assert versions == [version]
        print("PASS: eight EXIF orientations, native Save, canonical checkpoint, display dimensions, physical deletion, immutable version and revert with unchanged boxes")
    finally:
        for attempt in range(3):
            response = api.delete(root, timeout=120)
            if response.status_code != 409 or attempt == 2:
                checked(response, 204)
                break
            print("WARNING: fixture cleanup waiting for its dataset operation lock")
            time.sleep(1)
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
        test_exif_orientation()
