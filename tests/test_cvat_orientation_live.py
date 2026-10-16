"""Run inside cvat_server against real Hub, S3, CVAT and immutable versions."""

import hashlib
import io
import os
import time
from uuid import uuid4

import requests
import psycopg
from PIL import Image, ImageDraw
from pydantic import TypeAdapter

from storage_api.cvat_annotations import CVATAnnotations, CVATDataMeta, frame_hash
from storage_api.cvat_client import CVATJobPage
from storage_api.db.cvat import CVATTaskRow
from storage_api.models import PresignBatchResponse, SearchResponse, VersionResponse
from storage_api.revert_models import WorkingState
from storage_api.settings import load_settings


def checked(response: requests.Response, expected: int) -> requests.Response:
    assert response.status_code == expected, (response.request.method, response.url, response.status_code, response.text)
    return response


def test_exif_orientation() -> None:
    base = "http://cvat-server:8080/api"
    hub = base + "/dataset-hub/v1"
    token = os.environ["CVAT_ACCESS_TOKEN"]
    api = requests.Session()
    api.headers["Authorization"] = ("Bearer " if "." in token else "Token ") + token
    dataset = str(uuid4())
    slug = "exif-check-" + dataset
    root = hub + "/datasets/" + dataset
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


if __name__ == "__main__":
    test_exif_orientation()
