"""Live CVAT/Hub checks against an isolated dataset.

Set CVAT_INTEGRATION_ADMIN and CVAT_INTEGRATION_DATASET to JSON credential
files, CVAT_INTEGRATION_URL to CVAT, and CVAT_INTEGRATION_HUB_URL to Hub.
The dataset file contains username, password and dataset_id. The test creates
and disables a temporary account, and removes its membership on completion.
"""

import os
import io
import json
import secrets
import time
from pathlib import Path
from uuid import uuid4

import pytest
import requests
from PIL import Image
from pydantic import BaseModel, ConfigDict


class Credentials(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    username: str
    password: str


class DatasetCredentials(Credentials):
    dataset_id: str


def login(url: str, credentials: Credentials) -> requests.Session:
    session = requests.Session()
    response = session.post(f"{url}/api/auth/login", json=credentials.model_dump(include={"username", "password"}), timeout=30)
    response.raise_for_status()
    session.headers["X-CSRFToken"] = session.cookies["csrftoken"]
    return session


def require_status(response: requests.Response, expected: int) -> requests.Response:
    assert response.status_code == expected, f"{response.request.method} {response.url}: status={response.status_code}, body={response.text}"
    return response


def wait_for_sync(session: requests.Session, url: str, task_id: int) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        state = require_status(session.get(f"{url}/api/dataset-hub/v1/cvat/tasks/{task_id}/sync", timeout=30), 200).json()
        if state["state"] == "synced":
            return
        time.sleep(1)
    raise AssertionError(f"CVAT task {task_id} did not synchronize within 60 seconds: {state}")


@pytest.mark.skipif(not os.environ.get("CVAT_INTEGRATION_ADMIN"), reason="Requires isolated live CVAT and Hub")
def test_live_membership_account_lifecycle_and_api_token() -> None:
    url = os.environ["CVAT_INTEGRATION_URL"].rstrip("/")
    hub_url = os.environ["CVAT_INTEGRATION_HUB_URL"].rstrip("/")
    admin = login(url, Credentials.model_validate_json(Path(os.environ["CVAT_INTEGRATION_ADMIN"]).read_bytes()))
    dataset = DatasetCredentials.model_validate_json(Path(os.environ["CVAT_INTEGRATION_DATASET"]).read_bytes())
    owner = login(url, dataset)
    hub = f"{url}/api/dataset-hub/v1"
    dataset_url = f"{hub}/datasets/{dataset.dataset_id}"
    tasks = require_status(owner.get(f"{dataset_url}/cvat/tasks", timeout=30), 200).json()
    task_url = f"{url}/api/tasks/{tasks[0]['task_id']}"
    account = Credentials(username=f"cvat-access-{uuid4().hex[:12]}", password=secrets.token_urlsafe(24))
    created = require_status(admin.post(f"{hub}/admin/users", json={
        "display_name": account.username, "is_admin": False,
    }, timeout=60), 201).json()
    token_identity_before = require_status(requests.get(f"{hub_url}/v1/me", headers={"X-API-Key": created["api_key"]}, timeout=30), 200).json()
    require_status(owner.put(f"{dataset_url}/members", json={"display_name": account.username, "role": "viewer"}, timeout=30), 200)
    setup_url = f"{hub}/admin/users/{created['user_id']}/password-login"
    require_status(owner.post(setup_url, json={**account.model_dump(), "email": ""}, timeout=30), 403)
    require_status(admin.post(setup_url, json={**account.model_dump(), "email": ""}, timeout=30), 204)
    require_status(admin.post(setup_url, json={**account.model_dump(), "email": ""}, timeout=30), 409)
    user = login(url, account)
    try:
        identity = require_status(user.get(f"{hub}/me", timeout=30), 200).json()
        assert identity == token_identity_before
        require_status(user.get(task_url, timeout=30), 200)
        require_status(owner.delete(f"{dataset_url}/members/{created['user_id']}", timeout=30), 204)
        token_identity = require_status(requests.get(f"{hub_url}/v1/me", headers={"X-API-Key": created["api_key"]}, timeout=30), 200).json()
        assert identity == token_identity
        linked = require_status(user.post(f"{hub}/me/cvat-link", headers={"X-API-Key": created["api_key"]}, timeout=30), 200).json()
        assert linked == token_identity
        require_status(user.post(f"{hub}/admin/users", json={"display_name": "denied"}, timeout=30), 403)
        require_status(user.post(f"{url}/api/dataset-hub/accounts", json={}, timeout=30), 403)
        require_status(user.post(f"{url}/api/auth/register", json={}, timeout=30), 404)
        require_status(user.get(f"{hub}/admin/users", headers={"X-CVAT-User-ID": "1", "X-CVAT-Proxy-Secret": "forged"}, timeout=30), 403)
        require_status(user.post(f"{hub}/datasets", json={}, headers={"X-CSRFToken": ""}, timeout=30), 403)
        require_status(user.get(task_url, timeout=30), 403)
        require_status(owner.put(f"{dataset_url}/members", json={"display_name": account.username, "role": "viewer"}, timeout=30), 200)
        require_status(user.get(task_url, timeout=30), 200)
        task_id = tasks[0]["task_id"]
        jobs = require_status(user.get(f"{url}/api/jobs", params={"task_id": task_id}, timeout=30), 200).json()["results"]
        assert jobs
        job_url = f"{url}/api/jobs/{jobs[0]['id']}"
        require_status(user.get(job_url, timeout=30), 200)
        require_status(user.get(f"{url}/api/labels", params={"task_id": task_id}, timeout=30), 200)
        annotations = require_status(user.get(f"{task_url}/annotations", timeout=30), 200).json()
        require_status(user.patch(f"{task_url}/annotations", params={"action": "update"}, json=annotations, timeout=30), 403)
        require_status(user.patch(job_url, json={"state": "completed"}, timeout=30), 403)
        require_status(owner.put(f"{dataset_url}/members", json={"display_name": account.username, "role": "editor"}, timeout=30), 200)
        require_status(user.patch(f"{task_url}/annotations", params={"action": "update"}, json=annotations, timeout=30), 200)
        require_status(user.patch(job_url, json={"state": "completed"}, timeout=30), 200)
        require_status(user.delete(task_url, timeout=30), 403)
        require_status(owner.delete(f"{dataset_url}/members/{created['user_id']}", timeout=30), 204)
        require_status(user.get(job_url, timeout=30), 403)
        require_status(admin.patch(f"{hub}/admin/users/{created['user_id']}", json={"is_admin": True}, timeout=30), 200)
        assert require_status(user.get(f"{url}/api/users/self", timeout=30), 200).json()["is_staff"]
        require_status(admin.patch(f"{hub}/admin/users/{created['user_id']}", json={"is_admin": False}, timeout=30), 200)
        assert not require_status(user.get(f"{url}/api/users/self", timeout=30), 200).json()["is_staff"]
    finally:
        members = require_status(owner.get(f"{dataset_url}/members", timeout=30), 200).json()
        if any(member["user_id"] == created["user_id"] for member in members):
            require_status(owner.delete(f"{dataset_url}/members/{created['user_id']}", timeout=30), 204)
        require_status(admin.delete(f"{hub}/admin/users/{created['user_id']}", timeout=30), 204)
    require_status(user.get(f"{hub}/me", timeout=30), 401)
    require_status(requests.get(f"{hub_url}/v1/me", headers={"X-API-Key": created["api_key"]}, timeout=30), 401)
    require_status(requests.post(f"{url}/api/auth/login", json=account.model_dump(), timeout=30), 400)


@pytest.mark.skipif(not os.environ.get("CVAT_INTEGRATION_ADMIN"), reason="Requires isolated live CVAT and Hub")
def test_live_prelabels_checkpoint_immutable_versions_and_delete() -> None:
    url = os.environ["CVAT_INTEGRATION_URL"].rstrip("/")
    admin = login(url, Credentials.model_validate_json(Path(os.environ["CVAT_INTEGRATION_ADMIN"]).read_bytes()))
    hub = f"{url}/api/dataset-hub/v1"
    dataset_id = str(uuid4())
    dataset_url = f"{hub}/datasets/{dataset_id}"
    dataset_name = f"cvat-roundtrip-{dataset_id}"
    require_status(admin.post(f"{hub}/datasets", json={
        "dataset_id": dataset_id, "slug": dataset_name, "pretty_name": "CVAT roundtrip test",
        "task_categories": ["image-segmentation"],
    }, timeout=30), 201)
    task_ids: list[int] = []
    try:
        files: list[tuple[str, tuple[str, bytes, str]]] = []
        for index in range(2):
            image = io.BytesIO()
            Image.new("RGB", (80 + index, 60), tuple(secrets.token_bytes(3))).save(image, format="PNG")
            files.append(("files", (f"page-{index}.png", image.getvalue(), "image/png")))
        uploaded = require_status(admin.post(f"{hub}/uploads/direct", data={
            "dataset_id": dataset_id, "source_system": "cvat-test", "expand_archives": "false",
        }, files=files, timeout=60), 200).json()
        ingested = require_status(admin.post(f"{hub}/ingest/commit", json={
            "batch_id": uuid4().hex, "dataset_id": dataset_id, "source_system": "cvat-test",
            "items": [{"landing_key": item["landing_key"], "original_name": item["original_name"]} for item in uploaded["items"]],
        }, timeout=60), 200).json()
        hashes = [item["content_sha256"] for item in ingested["items"]]
        summary_url = f"{dataset_url}/workspace/summary"
        image_url = f"{dataset_url}/workspace/images/{hashes[0]}"
        image_selection = {"version": None, "revision": None, "history_cursor": None}
        empty_summary = require_status(admin.post(summary_url, json={"hashes": hashes, "version": None}, timeout=30), 200).json()
        assert all(item["status"] == "unlabeled" and item["label_count"] == 0 for item in empty_summary)
        require_status(admin.post(summary_url, json={"hashes": ["0" * 64], "version": None}, timeout=30), 404)

        polygons = [[1, 1, 5, 1, 5, 5, 1, 5], [10, 10, 12, 10, 12, 12, 10, 12]]
        coco = json.dumps({
            "images": [{"id": index, "file_name": f"label-export/page-{index}.png", "width": 80 + index, "height": 60} for index in range(2)],
            "categories": [{"id": 1, "name": "region"}],
            "annotations": [{"id": 1, "image_id": 0, "category_id": 1, "bbox": [1, 1, 11, 11], "segmentation": polygons, "area": 20, "iscrowd": 0}],
        }).encode()
        valid_document = json.loads(coco)
        for invalid_document in (
            {**valid_document, "annotations": [{**valid_document["annotations"][0], "bbox": [1, 1, -2, 3]}]},
            {**valid_document, "images": [{"id": 0, "file_name": "not-in-this-dataset.png"}]},
        ):
            invalid_upload = require_status(admin.post(f"{hub}/uploads/direct", data={
                "dataset_id": dataset_id, "source_system": "cvat-test", "expand_archives": "false",
            }, files=[("files", ("invalid.json", json.dumps(invalid_document).encode(), "application/json"))], timeout=60), 200).json()
            rejected_id = str(uuid4())
            require_status(admin.post(f"{hub}/annotations/commit", json={
                "annotation_set_id": rejected_id, "dataset_id": dataset_id, "task": "image-segmentation",
                "annotation_format": "coco", "media_type": "application/json", "source_system": "cvat-test",
                "original_name": "invalid.json", "landing_key": invalid_upload["items"][0]["landing_key"],
                "created_by": "test", "assets": hashes, "metadata": {},
            }, timeout=60), 422)
            require_status(admin.get(f"{hub}/annotation-sets/{rejected_id}", timeout=30), 404)
        uploaded_coco = require_status(admin.post(f"{hub}/uploads/direct", data={
            "dataset_id": dataset_id, "source_system": "cvat-test", "expand_archives": "false",
        }, files=[("files", ("prelabels.json", coco, "application/json"))], timeout=60), 200).json()
        require_status(admin.post(f"{hub}/annotations/commit", json={
            "annotation_set_id": str(uuid4()), "dataset_id": dataset_id, "task": "image-segmentation",
            "annotation_format": "coco", "media_type": "application/json", "source_system": "cvat-test",
            "original_name": "prelabels.json", "landing_key": uploaded_coco["items"][0]["landing_key"],
            "created_by": "test", "assets": hashes[:1], "metadata": {},
        }, timeout=60), 422)
        require_status(admin.post(f"{hub}/annotations/commit", json={
            "annotation_set_id": str(uuid4()), "dataset_id": dataset_id, "task": "image-segmentation",
            "annotation_format": "coco", "media_type": "application/json", "source_system": "cvat-test",
            "original_name": "prelabels.json", "landing_key": uploaded_coco["items"][0]["landing_key"],
            "created_by": "test", "assets": hashes, "metadata": {},
        }, timeout=60), 201)
        imported_labels = require_status(admin.post(image_url, json=image_selection, timeout=30), 200).json()
        assert imported_labels["labels"][0]["label"]["annotations"][0]["segmentation"] == polygons
        imported_summary = require_status(admin.post(summary_url, json={"hashes": hashes, "version": None}, timeout=30), 200).json()
        assert sorted(item["label_count"] for item in imported_summary) == [0, 1]
        require_status(admin.post(f"{hub}/versions", json={"dataset_id": dataset_id, "dataset_name": dataset_name,
            "dataset_version": "imported-v0", "created_by": "test", "selector": {"dataset_id": dataset_id}}, timeout=120), 201)
        imported_frozen = require_status(admin.post(image_url, json={**image_selection, "version": "imported-v0"}, timeout=30), 200).json()
        assert imported_frozen["labels"] == imported_labels["labels"] and not imported_frozen["can_edit"]
        provision = {"task": "image-segmentation", "labels": [], "capacity": 500}
        tasks = require_status(admin.post(f"{dataset_url}/cvat/provision", json=provision, timeout=650), 201).json()
        task_ids = [task["task_id"] for task in tasks]
        assert len(task_ids) == 1
        assert tasks[0]["ready"]
        task_url = f"{url}/api/tasks/{task_ids[0]}"
        task_detail = require_status(admin.get(task_url, timeout=30), 200).json()
        project_id = task_detail["project_id"]
        assert project_id == tasks[0]["project_id"]
        project_url = f"{url}/api/projects/{project_id}"
        assert require_status(admin.get(project_url, timeout=30), 200).json()["name"] == dataset_name
        storage_id = task_detail["data_cloud_storage_id"]
        assert isinstance(storage_id, int)
        binding = require_status(admin.post(f"{url}/api/dataset-hub/storage", timeout=30), 200).json()
        assert storage_id == binding["id"]
        require_status(admin.post(f"{url}/api/cloudstorages", json={}, timeout=30), 405)
        require_status(admin.patch(f"{url}/api/cloudstorages/{storage_id}", json={"resource": "changed"}, timeout=30), 405)
        require_status(admin.delete(f"{url}/api/cloudstorages/{storage_id}", timeout=30), 405)
        frame = require_status(admin.get(f"{task_url}/data", params={"type": "frame", "number": 0, "quality": "original"}, timeout=60), 200)
        assert frame.content in [item[1][1] for item in files]
        viewer_credentials = Credentials(username=f"cloud-viewer-{uuid4().hex[:12]}", password=secrets.token_urlsafe(24))
        viewer_account = require_status(admin.post(f"{hub}/admin/users", json={
            "display_name": viewer_credentials.username, "is_admin": False,
            **viewer_credentials.model_dump(), "email": "",
        }, timeout=60), 201).json()
        try:
            viewer = login(url, viewer_credentials)
            require_status(viewer.post(f"{url}/api/dataset-hub/storage", timeout=30), 403)
            require_status(viewer.get(project_url, timeout=30), 403)
            require_status(viewer.post(summary_url, json={"hashes": hashes, "version": None}, timeout=30), 403)
            require_status(viewer.post(image_url, json=image_selection, timeout=30), 403)
            require_status(viewer.get(f"{task_url}/data", params={"type": "frame", "number": 0, "quality": "original"}, timeout=30), 403)
            require_status(admin.put(f"{dataset_url}/members", json={"display_name": viewer_credentials.username, "role": "viewer"}, timeout=30), 200)
            inspection = require_status(viewer.post(image_url, json=image_selection, timeout=30), 200).json()
            assert not inspection["can_edit"] and inspection["edit_targets"] == []
            visible = require_status(viewer.get(f"{task_url}/data", params={"type": "frame", "number": 0, "quality": "original"}, timeout=60), 200)
            assert visible.content == frame.content
            require_status(viewer.post(f"{dataset_url}/versions/v1/review", json={
                "status": "approved", "expected_status": "pending", "note": "Not an admin",
            }, timeout=30), 403)
            require_status(viewer.get(project_url, timeout=30), 200)
            projects = require_status(viewer.get(f"{url}/api/projects", params={"id": project_id}, timeout=30), 200).json()
            assert any(project["id"] == project_id for project in projects["results"])
            require_status(viewer.get(f"{url}/api/labels", params={"project_id": project_id}, timeout=30), 200)
            require_status(viewer.patch(project_url, json={"name": "forbidden"}, timeout=30), 403)
            native_annotations = require_status(admin.get(f"{task_url}/annotations", timeout=30), 200).json()
            require_status(viewer.patch(f"{task_url}/annotations", params={"action": "update"}, json=native_annotations, timeout=30), 403)
            require_status(admin.put(f"{dataset_url}/members", json={"display_name": viewer_credentials.username, "role": "editor"}, timeout=30), 200)
            require_status(viewer.patch(f"{task_url}/annotations", params={"action": "update"}, json=native_annotations, timeout=30), 200)
            require_status(viewer.post(f"{dataset_url}/versions/imported-v0/revert", json={"confirm_version": "imported-v0", "expected_generation": 0}, timeout=30), 403)
            require_status(viewer.post(f"{dataset_url}/versions/diff", json={"before": "imported-v0", "after": "imported-v0", "offset": 0, "limit": 60}, timeout=30), 200)
            require_status(viewer.delete(task_url, timeout=30), 403)
            inspection = require_status(viewer.post(image_url, json=image_selection, timeout=30), 200).json()
            assert inspection["can_edit"] and len(inspection["edit_targets"]) == 1
            target = inspection["edit_targets"][0]
            meta = require_status(admin.get(f"{task_url}/data/meta", timeout=30), 200).json()
            assert Path(meta["frames"][target["frame"]]["name"]).stem == hashes[0]
            assert target["url"] == f"/tasks/{task_ids[0]}/jobs/{target['job_id']}?frame={target['frame']}"


            require_status(admin.delete(f"{dataset_url}/members/{viewer_account['user_id']}", timeout=30), 204)
            require_status(viewer.get(project_url, timeout=30), 403)
            require_status(viewer.get(f"{task_url}/data", params={"type": "frame", "number": 0, "quality": "original"}, timeout=30), 403)
        finally:
            require_status(admin.delete(f"{hub}/admin/users/{viewer_account['user_id']}", timeout=30), 204)
        annotations = require_status(admin.get(f"{task_url}/annotations", timeout=30), 200).json()
        assert len(annotations["shapes"]) == 2
        assert annotations["shapes"][0]["group"] == annotations["shapes"][1]["group"] != 0
        assert [shape["points"] for shape in annotations["shapes"]] == polygons
        freeze = {"dataset_id": dataset_id, "dataset_name": dataset_name, "dataset_version": "v1", "created_by": "test", "selector": {"dataset_id": dataset_id}}
        wait_for_sync(admin, url, task_ids[0])
        draft = require_status(admin.post(f"{hub}/versions", json={**freeze, "dataset_version": "draft-v0"}, timeout=120), 201).json()
        assert draft["pending_annotation_sets"] > 0
        assert draft["release_status"] == "pending"
        draft_manifest = require_status(admin.get(f"{dataset_url}/versions/draft-v0/manifest", timeout=60), 200).json()
        assert all(entry["source_system"] == "cvat" and entry["review_status"] == "pending"
                   for entry in draft_manifest["annotation_sets_snapshot"].values())
        draft_annotations = draft_manifest["annotation_sets_snapshot"]
        assert draft_annotations

        frozen_image = require_status(admin.post(image_url, json={**image_selection, "version": "draft-v0"}, timeout=30), 200).json()
        assert not frozen_image["can_edit"] and frozen_image["edit_targets"] == []
        assert len(frozen_image["labels"]) == 1
        frozen_object = frozen_image["labels"][0]["label"]["annotations"][0]
        assert frozen_object["segmentation"] == polygons and len(frozen_object["cvat_shape_ids"]) == 2
        frozen_summary = require_status(admin.post(summary_url, json={"hashes": hashes, "version": "draft-v0"}, timeout=30), 200).json()
        assert sorted(item["label_count"] for item in frozen_summary) == [0, 1]
        assert all(item["status"] == "in_progress" for item in frozen_summary)
        require_status(admin.get(f"{dataset_url}/versions/draft-v0/release", timeout=30), 409)
        jobs = require_status(admin.get(f"{url}/api/jobs", params={"task_id": task_ids[0]}, timeout=30), 200).json()["results"]
        assert all(job["state"] != "completed" for job in jobs)
        for job in jobs:
            require_status(admin.patch(f"{url}/api/jobs/{job['id']}", json={"stage": "acceptance", "state": "completed"}, timeout=30), 200)
        wait_for_sync(admin, url, task_ids[0])
        version = require_status(admin.post(f"{hub}/versions", json=freeze, timeout=120), 201).json()
        assert version["release_status"] == "pending"
        assert version["pending_annotation_sets"] == 0
        queue_url = f"{hub}/admin/version-reviews?offset=0&limit=100"
        queue = require_status(admin.get(queue_url, timeout=30), 200).json()
        assert any(item["dataset_id"] == dataset_id and item["dataset_version"] == "v1" for item in queue["items"])
        page = require_status(admin.get(f"{hub}/admin/version-reviews?offset=0&limit=1", timeout=30), 200).json()
        assert page["total"] == queue["total"] and len(page["items"]) == 1
        require_status(admin.get(f"{hub}/admin/version-reviews?offset=-1&limit=1", timeout=30), 422)
        release_url = f"{dataset_url}/versions/v1/release"
        review_url = f"{dataset_url}/versions/v1/review"
        require_status(admin.get(release_url, timeout=30), 409)
        approved = require_status(admin.post(review_url, json={
            "status": "approved", "expected_status": "pending", "note": "Ready for training",
        }, timeout=30), 200).json()
        reviewed_queue = require_status(admin.get(queue_url, timeout=30), 200).json()
        assert reviewed_queue["total"] == queue["total"] - 1
        assert not any(item["dataset_id"] == dataset_id and item["dataset_version"] == "v1" for item in reviewed_queue["items"])
        assert approved["content_digest"] == version["content_digest"]
        assert approved["members_snapshot_id"] == version["members_snapshot_id"]
        require_status(admin.post(f"{hub}/versions", json={**freeze, "dataset_name": dataset_name + "-renamed"}, timeout=120), 409)
        release = require_status(admin.get(release_url, timeout=30), 200).json()
        assert release["version"]["release_status"] == "approved"
        api_key = json.loads(Path(os.environ["CVAT_INTEGRATION_ADMIN"]).read_bytes()).get("api_key")
        if api_key is not None:
            from tempfile import TemporaryDirectory
            from storage_client.dataset_downloader import load_dataset
            require_status(requests.get(f"{url}/v1/datasets/{dataset_id}/versions/v1/release", headers={"X-API-Key": api_key}, timeout=30), 200)
            with TemporaryDirectory(prefix="hub-release-download-") as download_dir:
                downloaded = load_dataset(dataset_id, api_key=api_key, output_dir=download_dir,
                                          api_url=url, dataset_version="v1")
                assert downloaded.n_images == 2

        require_status(admin.post(review_url, json={
            "status": "rejected", "expected_status": "pending", "note": "Stale decision",
        }, timeout=30), 409)
        active_sets = require_status(admin.post(f"{hub}/annotation-sets/search", json={
            "dataset_id": dataset_id, "active_only": True, "limit": 500,
        }, timeout=30), 200).json()["items"]
        assert not any(item["source_system"] == "cvat" and item["review_status"] == "pending" for item in active_sets)
        assert version["member_count"] == 2
        first_members = require_status(admin.get(f"{dataset_url}/versions/v1/members", timeout=60), 200).json()
        first_annotation_ids = {item for member in first_members["items"] for item in member["annotation_set_ids"]}
        assert first_annotation_ids
        checkpoint_id = require_status(admin.get(f"{dataset_url}/cvat/tasks", timeout=30), 200).json()[0]["last_annotation_set_id"]
        checkpoint = require_status(admin.get(f"{hub}/annotation-sets/{checkpoint_id}", timeout=30), 200).json()
        checkpoint_data = require_status(requests.get(checkpoint["url"], timeout=30), 200).json()
        assert len(checkpoint_data["annotations"]) == 1
        assert checkpoint_data["annotations"][0]["segmentation"] == polygons
        updated_shapes = [{**shape, "points": [value + 1 for value in shape["points"]]} for shape in annotations["shapes"]]
        require_status(admin.patch(f"{task_url}/annotations", params={"action": "update"}, json={**annotations, "shapes": updated_shapes}, timeout=30), 200)
        wait_for_sync(admin, url, task_ids[0])
        for job in jobs:
            changed = require_status(admin.get(f"{url}/api/jobs/{job['id']}", timeout=30), 200).json()
            assert changed["state"] == "in progress"
        current_image = require_status(admin.post(image_url, json=image_selection, timeout=30), 200).json()
        assert len(current_image["labels"]) == 1
        current_object = current_image["labels"][0]["label"]["annotations"][0]
        assert current_object["bbox"] == [2, 2, 11, 11]
        assert current_object["cvat_shape_ids"] == frozen_object["cvat_shape_ids"]
        assert require_status(admin.post(image_url, json={**image_selection, "version": "draft-v0"}, timeout=30), 200).json() == frozen_image
        old_revision = frozen_image["labels"][0]["annotation_set_id"]
        historical = require_status(admin.post(image_url, json={**image_selection, "revision": old_revision}, timeout=30), 200).json()
        assert not historical["can_edit"] and historical["labels"][0]["label"] == frozen_image["labels"][0]["label"]
        assert len(current_image["history"]) >= 3
        require_status(admin.post(image_url, json={**image_selection, "revision": str(uuid4())}, timeout=30), 404)
        require_status(admin.post(image_url, json={**image_selection, "revision": old_revision, "version": "draft-v0"}, timeout=30), 422)
        partial = require_status(admin.post(f"{hub}/versions", json={**freeze, "dataset_version": "partial-v2"}, timeout=120), 201).json()
        assert partial["pending_annotation_sets"] > 0
        assert require_status(admin.get(f"{dataset_url}/versions/draft-v0/manifest", timeout=60), 200).json()["annotation_sets_snapshot"] == draft_annotations
        for job in jobs:
            require_status(admin.patch(f"{url}/api/jobs/{job['id']}", json={"stage": "acceptance", "state": "completed"}, timeout=30), 200)
        wait_for_sync(admin, url, task_ids[0])
        second = require_status(admin.post(f"{hub}/versions", json={**freeze, "dataset_version": "v2"}, timeout=120), 201).json()
        assert second["release_status"] == "pending"
        assert require_status(admin.get(release_url, timeout=30), 200).json()["version"]["content_digest"] == version["content_digest"]
        diff_url = f"{dataset_url}/versions/diff"
        diff = require_status(admin.post(diff_url, json={"before": "v1", "after": "v2", "offset": 0, "limit": 60}, timeout=60), 200).json()
        assert len(diff["items"]) == 1 and diff["next_offset"] is None
        pages = [require_status(admin.post(diff_url, json={"before": "v1", "after": "v2", "offset": offset, "limit": 1}, timeout=60), 200).json() for offset in (0, 1)]
        assert pages[0]["next_offset"] is None and pages[1]["next_offset"] is None
        assert pages[1]["items"] == []
        assert [item["image"]["content_sha256"] for page in pages for item in page["items"]] == [hashes[0]]
        change = diff["items"][0]
        assert change["image"]["content_sha256"] == hashes[0] and change["kind"] == "modified"
        assert change["labels_before"][0]["label"]["annotations"][0]["bbox"] == [1, 1, 11, 11]
        assert change["labels_after"][0]["label"]["annotations"][0]["bbox"] == [2, 2, 11, 11]
        assert require_status(admin.post(diff_url, json={"before": "draft-v0", "after": "v1", "offset": 0, "limit": 60}, timeout=60), 200).json()["items"] == []
        reverse = require_status(admin.post(diff_url, json={"before": "v2", "after": "v1", "offset": 0, "limit": 60}, timeout=60), 200).json()["items"][0]
        assert reverse["labels_before"] == change["labels_after"]
        frozen_before_revert = require_status(admin.post(image_url, json={**image_selection, "version": "v2"}, timeout=30), 200).json()
        state = require_status(admin.get(f"{dataset_url}/working-state", timeout=30), 200).json()
        revert_body = {"expected_generation": state["generation"], "confirm_version": "v1"}
        require_status(admin.post(f"{dataset_url}/versions/v1/restore", json={}, timeout=30), 404)
        require_status(admin.post(f"{dataset_url}/versions/v1/revert", json={**revert_body, "confirm_version": "wrong"}, timeout=30), 422)
        restored = require_status(admin.post(f"{dataset_url}/versions/v1/revert", json=revert_body, timeout=120), 200).json()
        assert restored == {"base_version": "v1", "reverting_to": None, "generation": state["generation"] + 1}
        live_members = require_status(admin.post(f"{hub}/assets/search", json={"dataset_id": dataset_id, "limit": 60}, timeout=30), 200).json()["items"]
        assert {item["content_sha256"]: item["attrs"]["split"] for item in live_members} == {item["content_sha256"]: item["split"] for item in first_members["items"]}
        require_status(admin.post(f"{hub}/versions", json={**freeze, "dataset_version": "reverted-v1"}, timeout=120), 201)
        assert require_status(admin.post(diff_url, json={"before": "v1", "after": "reverted-v1", "offset": 0, "limit": 60}, timeout=60), 200).json()["items"] == []
        reverted_annotations_response = require_status(admin.get(f"{task_url}/annotations", timeout=30), 200)
        generation_headers = {"X-Hub-Generation": reverted_annotations_response.headers["X-Hub-Generation"]}
        reverted_annotations = reverted_annotations_response.json()
        assert [shape["points"] for shape in reverted_annotations["shapes"]] == polygons
        assert require_status(admin.post(image_url, json=image_selection, timeout=30), 200).json()["labels"][0]["label"]["annotations"][0]["bbox"] == [1, 1, 11, 11]
        require_status(admin.patch(f"{task_url}/annotations", params={"action": "update"}, headers={"X-Hub-Generation": str(state["generation"])}, json={**annotations, "shapes": updated_shapes}, timeout=30), 409)
        require_status(admin.post(f"{dataset_url}/versions/v1/revert", json=revert_body, timeout=30), 409)
        assert require_status(admin.post(image_url, json={**image_selection, "version": "v2"}, timeout=30), 200).json() == frozen_before_revert
        # The normal editor/save/freeze flow must work again after a revert, without duplicate labels.
        require_status(admin.patch(f"{task_url}/annotations", params={"action": "update"}, headers=generation_headers,
            json={**reverted_annotations, "shapes": [{**shape, "points": [value + 2 for value in shape["points"]]} for shape in reverted_annotations["shapes"]]}, timeout=30), 200)
        wait_for_sync(admin, url, task_ids[0])
        edited = require_status(admin.post(image_url, json=image_selection, timeout=30), 200).json()
        assert len(edited["labels"]) == 1 and edited["labels"][0]["label"]["annotations"][0]["bbox"] == [3, 3, 11, 11]
        require_status(admin.post(f"{hub}/versions", json={**freeze, "dataset_version": "after-revert"}, timeout=120), 201)
        state = require_status(admin.get(f"{dataset_url}/working-state", timeout=30), 200).json()
        require_status(admin.post(f"{dataset_url}/versions/imported-v0/revert", json={"expected_generation": state["generation"], "confirm_version": "imported-v0"}, timeout=120), 200)
        for task_id in task_ids:
            wait_for_sync(admin, url, task_id)
        assert require_status(admin.post(image_url, json=image_selection, timeout=30), 200).json()["labels"][0]["label"]["annotations"][0]["bbox"] == [1, 1, 11, 11]
        require_status(admin.post(review_url, json={
            "status": "rejected", "expected_status": "approved", "note": " ",
        }, timeout=30), 422)
        require_status(admin.post(review_url, json={
            "status": "rejected", "expected_status": "approved", "note": "Withdraw test release",
        }, timeout=30), 200)
        require_status(admin.get(release_url, timeout=30), 409)
        review_audit = require_status(admin.get(f"{dataset_url}/audit-log", timeout=30), 200).json()["items"]
        decisions = [entry for entry in review_audit if entry["action"] == "version.reviewed"]
        assert len(decisions) == 2
        assert {entry["detail"]["after"] for entry in decisions} == {"approved", "rejected"}
        assert all(entry["detail"]["content_digest"] == version["content_digest"] for entry in decisions)
        assert second["members_snapshot_id"] != version["members_snapshot_id"]
        unchanged = require_status(admin.get(f"{dataset_url}/versions/v1/members", timeout=60), 200).json()
        assert {item for member in unchanged["items"] for item in member["annotation_set_ids"]} == first_annotation_ids
        assert [task["task_id"] for task in require_status(admin.post(f"{dataset_url}/cvat/provision", json=provision, timeout=30), 201).json()] == task_ids
    finally:
        require_status(admin.delete(dataset_url, timeout=120), 204)
    for task_id in task_ids:
        require_status(admin.get(f"{url}/api/tasks/{task_id}", timeout=30), 404)
    require_status(admin.get(project_url, timeout=30), 404)
    queue = require_status(admin.get(f"{hub}/admin/version-reviews?offset=0&limit=100", timeout=30), 200).json()
    assert not any(item["dataset_id"] == dataset_id for item in queue["items"])


@pytest.mark.skipif(not os.environ.get("CVAT_INTEGRATION_ADMIN"), reason="Requires live CVAT and Viettel S3")
def test_live_dataset_project_groups_split_tasks_and_isolates_datasets() -> None:
    url = os.environ["CVAT_INTEGRATION_URL"].rstrip("/")
    admin = login(url, Credentials.model_validate_json(Path(os.environ["CVAT_INTEGRATION_ADMIN"]).read_bytes()))
    hub = f"{url}/api/dataset-hub/v1"
    datasets: list[str] = []
    projects: list[int] = []
    try:
        for index in range(2):
            dataset_id = str(uuid4())
            dataset_url = f"{hub}/datasets/{dataset_id}"
            require_status(admin.post(f"{hub}/datasets", json={
                "dataset_id": dataset_id, "slug": f"project-test-{dataset_id}",
                "pretty_name": "Dataset project integration",
            }, timeout=30), 201)
            datasets.append(dataset_url)
            project = require_status(admin.post(f"{dataset_url}/cvat/project", timeout=60), 200).json()
            projects.append(project["project_id"])
            assert require_status(admin.post(f"{dataset_url}/cvat/project", timeout=60), 200).json() == project
            if index == 1:
                continue
            files: list[tuple[str, tuple[str, bytes, str]]] = []
            for image_index in range(2):
                image = io.BytesIO()
                Image.new("RGB", (80 + image_index, 60), tuple(secrets.token_bytes(3))).save(image, format="PNG")
                files.append(("files", (f"page-{image_index}.png", image.getvalue(), "image/png")))
            uploaded = require_status(admin.post(f"{hub}/uploads/direct", data={
                "dataset_id": dataset_id, "source_system": "project-test", "expand_archives": "false",
            }, files=files, timeout=60), 200).json()
            require_status(admin.post(f"{hub}/ingest/commit", json={
                "batch_id": uuid4().hex, "dataset_id": dataset_id, "source_system": "project-test",
                "items": [{"landing_key": item["landing_key"], "original_name": item["original_name"]} for item in uploaded["items"]],
            }, timeout=60), 200)
            for count in (1, 2):
                tasks = require_status(admin.post(f"{dataset_url}/cvat/provision", json={
                    "task": "object-detection", "labels": [f"class-{count}"], "capacity": 1,
                }, timeout=650), 201).json()
                assert len(tasks) == count
                assert all(task["ready"] and task["project_id"] == project["project_id"] for task in tasks)
                for task in tasks:
                    wait_for_sync(admin, url, task["task_id"])
            children = require_status(admin.get(f"{url}/api/tasks", params={"project_id": project["project_id"]}, timeout=30), 200).json()
            assert {task["id"] for task in children["results"]} == {task["task_id"] for task in tasks}
            frames: list[str] = []
            for task in tasks:
                meta = require_status(admin.get(f"{url}/api/tasks/{task['task_id']}/data/meta", timeout=30), 200).json()
                assert len(meta["frames"]) == 1
                frames.append(meta["frames"][0]["name"])
            assert len(set(frames)) == 2
            labels = require_status(admin.get(f"{url}/api/labels", params={"project_id": project["project_id"]}, timeout=30), 200).json()
            assert {label["name"] for label in labels["results"]} == {"class-1", "class-2"}
            repeated = require_status(admin.post(f"{dataset_url}/cvat/provision", json={
                "task": "object-detection", "labels": ["class-2"], "capacity": 1,
            }, timeout=60), 201).json()
            assert [task["task_id"] for task in repeated] == [task["task_id"] for task in tasks]
            for task in tasks:
                wait_for_sync(admin, url, task["task_id"])
            first_task = tasks[0]["task_id"]
            jobs = require_status(admin.get(f"{url}/api/jobs", params={"task_id": first_task}, timeout=30), 200).json()["results"]
            job_url = f"{url}/api/jobs/{jobs[0]['id']}"
            label_id = labels["results"][0]["id"]
            require_status(admin.patch(f"{job_url}/annotations", params={"action": "create"}, json={
                "version": 0, "shapes": [{"type": "rectangle", "frame": 0, "label_id": label_id,
                    "points": [1, 1, 20, 20], "attributes": [], "occluded": False, "outside": False}],
                "tags": [], "tracks": [],
            }, timeout=30), 200)
            wait_for_sync(admin, url, first_task)
            mapped = require_status(admin.get(f"{dataset_url}/cvat/tasks", timeout=30), 200).json()[0]
            saved = require_status(admin.get(f"{hub}/annotation-sets/{mapped['last_annotation_set_id']}", timeout=30), 200).json()
            assert saved["review_status"] == "pending"
            require_status(admin.patch(f"{hub}/annotation-sets/{mapped['last_annotation_set_id']}/review",
                json={"decision": "accepted"}, timeout=30), 409)
            saved_content = require_status(requests.get(saved["url"], timeout=30), 200).json()
            assert len(saved_content["annotations"]) == 1
            current_annotations = require_status(admin.get(f"{job_url}/annotations", timeout=30), 200).json()
            require_status(admin.patch(f"{job_url}/annotations", params={"action": "update"}, json={
                **current_annotations, "shapes": [{**shape, "rotation": 15} for shape in current_annotations["shapes"]],
            }, timeout=30), 200)
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                failure = require_status(admin.get(f"{hub}/cvat/tasks/{first_task}/sync", timeout=30), 200).json()
                if failure["state"] == "error":
                    break
                time.sleep(1)
            assert failure["state"] == "error" and "rotation" in failure["error"]
            require_status(admin.patch(f"{job_url}/annotations", params={"action": "update"}, json=current_annotations, timeout=30), 200)
            wait_for_sync(admin, url, first_task)
            summary = require_status(admin.get(f"{dataset_url}/cvat/review-summary", timeout=30), 200).json()
            assert summary["reviewed_images"] == 0
            require_status(admin.patch(job_url, json={"stage": "acceptance", "state": "completed"}, timeout=30), 200)
            wait_for_sync(admin, url, first_task)
            summary = require_status(admin.get(f"{dataset_url}/cvat/review-summary", timeout=30), 200).json()
            assert (summary["total_images"], summary["reviewed_images"], summary["pending_images"]) == (2, 1, 1)
            freeze = {"dataset_id": dataset_id, "dataset_name": f"project-test-{dataset_id}",
                "dataset_version": "v1", "created_by": "test", "selector": {"dataset_id": dataset_id}}
            version = require_status(admin.post(f"{hub}/versions", json=freeze, timeout=120), 201).json()
            assert version["member_count"] == 2
            assert version["pending_annotation_sets"] == 1
            members_before = require_status(admin.get(f"{dataset_url}/versions/v1/members", timeout=30), 200).json()
            require_status(admin.delete(f"{job_url}/annotations", timeout=30), 204)
            wait_for_sync(admin, url, first_task)
            assert require_status(admin.get(job_url, timeout=30), 200).json()["state"] == "in progress"
            summary = require_status(admin.get(f"{dataset_url}/cvat/review-summary", timeout=30), 200).json()
            assert summary["reviewed_images"] == 0
            require_status(admin.patch(job_url, json={"stage": "acceptance", "state": "completed"}, timeout=30), 200)
            wait_for_sync(admin, url, first_task)
            negative_version = require_status(admin.post(f"{hub}/versions", json={**freeze, "dataset_version": "v2"}, timeout=120), 201).json()
            assert negative_version["member_count"] == 2
            assert negative_version["pending_annotation_sets"] == 1
            mapped = require_status(admin.get(f"{dataset_url}/cvat/tasks", timeout=30), 200).json()[0]
            negative = require_status(admin.get(f"{hub}/annotation-sets/{mapped['last_annotation_set_id']}", timeout=30), 200).json()
            assert require_status(requests.get(negative["url"], timeout=30), 200).json()["annotations"] == []
            members_after = require_status(admin.get(f"{dataset_url}/versions/v1/members", timeout=30), 200).json()
            assert [(item["content_sha256"], item["annotation_set_ids"], item["split"]) for item in members_after["items"]] == [
                (item["content_sha256"], item["annotation_set_ids"], item["split"]) for item in members_before["items"]]
            subset = require_status(admin.post(f"{hub}/versions", json={**freeze, "dataset_version": "one-image",
                "selector": {"dataset_id": dataset_id, "min_width": 81}}, timeout=120), 201).json()
            assert subset["member_count"] == 1
            diff = require_status(admin.post(f"{dataset_url}/versions/diff", json={"before": "v2", "after": "one-image", "offset": 0, "limit": 1}, timeout=60), 200).json()
            assert len(diff["items"]) == 1 and diff["items"][0]["kind"] == "removed"
            state = require_status(admin.get(f"{dataset_url}/working-state", timeout=30), 200).json()
            require_status(admin.post(f"{dataset_url}/versions/one-image/revert", json={"expected_generation": state["generation"], "confirm_version": "one-image"}, timeout=120), 200)
            live = require_status(admin.post(f"{hub}/assets/search", json={"dataset_id": dataset_id, "limit": 60}, timeout=30), 200).json()
            assert len(live["items"]) == 1 and live["items"][0]["width"] == 81
            kept_tasks = require_status(admin.get(f"{dataset_url}/cvat/tasks", timeout=30), 200).json()
            assert len(kept_tasks) == 1
            removed_tasks = {task["task_id"] for task in tasks} - {task["task_id"] for task in kept_tasks}
            for task_id in removed_tasks:
                require_status(admin.patch(f"{url}/api/tasks/{task_id}/annotations", params={"action": "create"}, json={"version": 0, "shapes": [], "tags": [], "tracks": []}, timeout=30), 403)
                assert require_status(admin.get(f"{url}/api/tasks/{task_id}/data/meta", timeout=30), 200).json()["deleted_frames"] == [0]
            restored_freeze = require_status(admin.post(f"{hub}/versions", json={**freeze, "dataset_version": "one-image-check"}, timeout=120), 201).json()
            assert restored_freeze["member_count"] == 1
            state = require_status(admin.get(f"{dataset_url}/working-state", timeout=30), 200).json()
            require_status(admin.post(f"{dataset_url}/versions/v1/revert", json={"expected_generation": state["generation"], "confirm_version": "v1"}, timeout=120), 200)
            assert len(require_status(admin.get(f"{dataset_url}/cvat/tasks", timeout=30), 200).json()) == 2
            assert len(require_status(admin.post(f"{hub}/assets/search", json={"dataset_id": dataset_id, "limit": 60}, timeout=30), 200).json()["items"]) == 2
            for task in tasks:
                assert require_status(admin.get(f"{url}/api/tasks/{task['task_id']}/data/meta", timeout=30), 200).json()["deleted_frames"] == []
                wait_for_sync(admin, url, task["task_id"])
            assert require_status(admin.get(f"{dataset_url}/cvat/review-summary", timeout=30), 200).json()["reviewed_images"] == 1
        assert len(set(projects)) == 2
    finally:
        for dataset_url in reversed(datasets):
            require_status(admin.delete(dataset_url, timeout=120), 204)
    for project_id in projects:
        require_status(admin.get(f"{url}/api/projects/{project_id}", timeout=30), 404)


@pytest.mark.skipif(not os.environ.get("CVAT_INTEGRATION_PUBLIC_ORIGIN"), reason="Requires the deployed HTTPS UI origin")
def test_live_https_proxy_origin_preserves_csrf_checks() -> None:
    url = os.environ["CVAT_INTEGRATION_URL"].rstrip("/")
    origin = os.environ["CVAT_INTEGRATION_PUBLIC_ORIGIN"]
    admin = login(url, Credentials.model_validate_json(Path(os.environ["CVAT_INTEGRATION_ADMIN"]).read_bytes()))
    endpoint = f"{url}/api/dataset-hub/v1/datasets/search"
    require_status(admin.post(endpoint, headers={"Origin": origin}, json={"limit": 20}, timeout=30), 200)
    require_status(admin.post(endpoint, headers={"Origin": "https://untrusted.example"}, json={"limit": 20}, timeout=30), 403)
    require_status(admin.post(endpoint, headers={"Origin": origin, "X-CSRFToken": ""}, json={"limit": 20}, timeout=30), 403)


@pytest.mark.skipif(not os.environ.get("CVAT_INTEGRATION_ADMIN"), reason="Requires live CVAT and Viettel S3")
def test_live_s3_upload_dedup_and_download() -> None:
    import hashlib
    from urllib.parse import urlsplit

    url = os.environ["CVAT_INTEGRATION_URL"].rstrip("/")
    admin = login(url, Credentials.model_validate_json(Path(os.environ["CVAT_INTEGRATION_ADMIN"]).read_bytes()))
    hub = f"{url}/api/dataset-hub/v1"
    dataset_id = str(uuid4())
    require_status(admin.post(f"{hub}/datasets", json={
        "dataset_id": dataset_id, "slug": f"s3-roundtrip-{dataset_id}", "pretty_name": "S3 integrity test",
    }, timeout=30), 201)
    image = io.BytesIO()
    Image.frombytes("RGB", (80, 60), secrets.token_bytes(80 * 60 * 3)).save(image, format="PNG")
    content = image.getvalue()
    digest = hashlib.sha256(content).hexdigest()
    try:
        for expected in (["new", "duplicate_in_batch"], ["duplicate_in_lake", "duplicate_in_lake"]):
            uploaded = require_status(admin.post(f"{hub}/uploads/direct", data={
                "dataset_id": dataset_id, "source_system": "s3-test", "expand_archives": "false",
            }, files=[("files", (name, content, "image/png")) for name in ("original.png", "copy.png")], timeout=60), 200).json()
            report = require_status(admin.post(f"{hub}/ingest/commit", json={
                "batch_id": uuid4().hex, "dataset_id": dataset_id, "source_system": "s3-test",
                "items": [{"landing_key": item["landing_key"], "original_name": item["original_name"]} for item in uploaded["items"]],
            }, timeout=60), 200).json()
            assert [item["status"] for item in report["items"]] == expected, report
            assert {item["content_sha256"] for item in report["items"]} == {digest}
        assets = require_status(admin.post(f"{hub}/assets/search", json={"dataset_id": dataset_id, "limit": 10}, timeout=30), 200).json()["items"]
        assert len(assets) == 2
        assert len({urlsplit(item["url"]).path for item in assets}) == 1
        for asset in assets:
            assert urlsplit(asset["url"]).hostname == "os-north-1.viettelcloud.vn"
            downloaded = requests.get(asset["url"], timeout=60)
            assert downloaded.status_code == 200
            assert downloaded.content == content
            assert hashlib.sha256(downloaded.content).hexdigest() == digest
    finally:
        require_status(admin.delete(f"{hub}/datasets/{dataset_id}", timeout=120), 204)


@pytest.mark.skipif(not os.environ.get("CVAT_INTEGRATION_ADMIN"), reason="Requires live CVAT and Hub")
def test_live_publish_approval_and_metadata_audit() -> None:
    url = os.environ["CVAT_INTEGRATION_URL"].rstrip("/")
    admin = login(url, Credentials.model_validate_json(Path(os.environ["CVAT_INTEGRATION_ADMIN"]).read_bytes()))
    hub = f"{url}/api/dataset-hub/v1"
    dataset_id = str(uuid4())
    dataset_url = f"{hub}/datasets/{dataset_id}"
    payload = {"dataset_id": dataset_id, "slug": f"governance-{dataset_id}", "pretty_name": "Governance test"}
    require_status(admin.post(f"{hub}/datasets", json={**payload, "status": "published"}, timeout=30), 403)
    require_status(admin.get(dataset_url, timeout=30), 404)
    require_status(admin.post(f"{hub}/datasets", json=payload, timeout=30), 201)
    try:
        require_status(admin.patch(dataset_url, json={"status": "published"}, timeout=30), 403)
        require_status(admin.patch(dataset_url, json={"description": "Verified metadata"}, timeout=30), 200)
        require_status(admin.patch(dataset_url, json={"description": "Verified metadata"}, timeout=30), 200)
        audit = require_status(admin.get(f"{dataset_url}/audit-log", timeout=30), 200).json()
        edits = [entry for entry in audit["items"] if entry["action"] == "dataset.updated"]
        assert len(edits) == 1
        assert edits[0]["actor"]
        assert edits[0]["detail"]["changes"] == {"description": {"before": "", "after": "Verified metadata"}}
        require_status(admin.post(f"{dataset_url}/publish-requests", timeout=30), 410)
        assert require_status(admin.get(dataset_url, timeout=30), 200).json()["status"] == "draft"
    finally:
        require_status(admin.delete(dataset_url, timeout=120), 204)


@pytest.mark.skipif(not os.environ.get("CVAT_INTEGRATION_ADMIN"), reason="Requires live CVAT and Hub")
def test_live_account_creation_conflicts_and_role_sync() -> None:
    url = os.environ["CVAT_INTEGRATION_URL"].rstrip("/")
    admin = login(url, Credentials.model_validate_json(Path(os.environ["CVAT_INTEGRATION_ADMIN"]).read_bytes()))
    hub = f"{url}/api/dataset-hub/v1"
    name = f"account-sync-{uuid4().hex[:12]}"
    account = Credentials(username=name, password=secrets.token_urlsafe(24))
    payload = {**account.model_dump(), "display_name": name, "email": "", "is_admin": False}
    created_ids: list[str] = []
    try:
        require_status(admin.post(f"{hub}/admin/users", json={**payload, "password": "12345678"}, timeout=30), 422)
        created = require_status(admin.post(f"{hub}/admin/users", json=payload, timeout=30), 201).json()
        created_ids.append(created["user_id"])
        user = login(url, account)
        hub_identity = require_status(user.get(f"{hub}/me", timeout=30), 200).json()
        token_identity = require_status(requests.get(f"{url}/v1/me", headers={"X-API-Key": created["api_key"]}, timeout=30), 200).json()
        assert token_identity == hub_identity
        native = require_status(user.get(f"{url}/api/users/self", timeout=30), 200).json()
        assert native["username"] == name and not native["is_staff"]
        require_status(user.get(f"{hub}/admin/version-reviews?offset=0&limit=20", timeout=30), 403)
        require_status(user.post(f"{hub}/admin/users", json=payload, timeout=30), 403)
        require_status(user.post(f"{url}/api/dataset-hub/accounts", json=payload, timeout=30), 403)
        require_status(user.post(f"{url}/api/auth/register", json={}, timeout=30), 404)
        require_status(admin.post(f"{hub}/admin/users", json={**payload, "username": name + "-retry"}, timeout=30), 409)
        second = require_status(admin.post(f"{hub}/admin/users", json={
            **payload, "display_name": name + "-retry", "username": name + "-retry",
        }, timeout=30), 201).json()
        created_ids.append(second["user_id"])
        require_status(admin.post(f"{hub}/admin/users", json={**payload, "display_name": name + "-duplicate-login"}, timeout=30), 422)
        directory = require_status(admin.get(f"{hub}/admin/users", timeout=30), 200).json()
        assert not any(entry["display_name"] == name + "-duplicate-login" for entry in directory)
        for is_admin in (True, False):
            require_status(admin.patch(f"{hub}/admin/users/{created['user_id']}", json={"is_admin": is_admin}, timeout=30), 200)
            assert require_status(user.get(f"{url}/api/users/self", timeout=30), 200).json()["is_staff"] == is_admin
            assert require_status(user.get(f"{hub}/me", timeout=30), 200).json()["is_admin"] == is_admin
            queue_url = f"{hub}/admin/version-reviews?offset=0&limit=20"
            if is_admin:
                assert require_status(user.get(queue_url, timeout=30), 200).json() == require_status(admin.get(queue_url, timeout=30), 200).json()
            else:
                require_status(user.get(queue_url, timeout=30), 403)
            assert require_status(requests.get(f"{url}/v1/me", headers={"X-API-Key": created["api_key"]}, timeout=30), 200).json()["is_admin"] == is_admin
        require_status(admin.delete(f"{hub}/admin/users/{created['user_id']}", timeout=30), 204)
        created_ids.remove(created["user_id"])
        require_status(user.get(f"{hub}/me", timeout=30), 401)
        require_status(requests.get(f"{url}/v1/me", headers={"X-API-Key": created["api_key"]}, timeout=30), 401)
        require_status(requests.post(f"{url}/api/auth/login", json=account.model_dump(), timeout=30), 400)
    finally:
        for user_id in created_ids:
            require_status(admin.delete(f"{hub}/admin/users/{user_id}", timeout=30), 204)


@pytest.mark.skipif(not os.environ.get("CVAT_INTEGRATION_ADMIN"), reason="Requires isolated live CVAT and Hub")
def test_working_images_labels_cli_diff_and_revert(tmp_path: Path) -> None:
    """Replace an image, append another, relabel an existing CVAT frame, and restore both sides."""
    import subprocess
    import sys
    from PIL import Image
    from io import BytesIO

    url = os.environ["CVAT_INTEGRATION_URL"].rstrip("/")
    credentials = json.loads(Path(os.environ["CVAT_INTEGRATION_ADMIN"]).read_text())
    admin = login(url, Credentials.model_validate(credentials))
    hub = f"{url}/api/dataset-hub/v1"
    dataset_id = str(uuid4())
    dataset = f"{hub}/datasets/{dataset_id}"
    require_status(admin.post(f"{hub}/datasets", json={"dataset_id": dataset_id, "slug": f"working-{dataset_id}", "pretty_name": "Working update integration"}, timeout=30), 201)
    try:
        files: list[tuple[str, tuple[str, bytes, str]]] = []
        for name, color in [("a.png", "red"), ("b.png", "green")]:
            buffer = BytesIO()
            Image.new("RGB", (80, 60), color).save(buffer, format="PNG")
            files.append(("files", (name, buffer.getvalue(), "image/png")))
        landing = require_status(admin.post(f"{hub}/uploads/direct", data={"dataset_id": dataset_id, "source_system": "working-test"}, files=files, timeout=30), 200).json()
        ingested = require_status(admin.post(f"{hub}/ingest/commit", json={"batch_id": str(uuid4()), "dataset_id": dataset_id, "source_system": "working-test",
            "items": [{"landing_key": item["landing_key"], "original_name": item["original_name"]} for item in landing["items"]]}, timeout=60), 200).json()
        hashes = {item["original_name"]: item["content_sha256"] for item in ingested["items"]}
        tasks = require_status(admin.post(f"{dataset}/cvat/provision", json={"task": "object-detection", "labels": ["object"], "capacity": 10}, timeout=120), 201).json()
        task_id = tasks[0]["task_id"]
        label_id = require_status(admin.get(f"{url}/api/labels?task_id={task_id}", timeout=30), 200).json()["results"][0]["id"]
        meta = require_status(admin.get(f"{url}/api/tasks/{task_id}/data/meta", timeout=30), 200).json()
        require_status(admin.patch(f"{url}/api/tasks/{task_id}/annotations?action=create", json={"version": 0, "tags": [], "tracks": [],
            "shapes": [{"type": "rectangle", "frame": index, "label_id": label_id, "points": [5, 5, 25, 25],
                "attributes": [], "occluded": False, "outside": False, "z_order": 0, "rotation": 0, "group": 0} for index in range(2)]}, timeout=30), 200)
        require_status(admin.post(f"{hub}/versions", json={"dataset_id": dataset_id, "dataset_name": f"working-{dataset_id}",
            "dataset_version": "v1", "created_by": "test", "selector": {"dataset_id": dataset_id}}, timeout=120), 201)
        images = tmp_path / "images"
        images.mkdir()
        Image.new("RGB", (80, 60), "blue").save(images / "a.png")
        Image.new("RGB", (80, 60), "yellow").save(images / "c.png")
        labels = tmp_path / "labels.json"
        labels.write_text(json.dumps({"images": [{"id": index, "file_name": name, "width": 80, "height": 60}
            for index, name in enumerate(["a.png", "b.png", "c.png"])],
            "categories": [{"id": 1, "name": "object"}],
            "annotations": [{"id": index, "image_id": index, "category_id": 1, "bbox": [10, 10, 20, 20], "area": 400, "iscrowd": 0}
                for index in range(2)]}))
        command = [sys.executable, "-m", "dataset_hub_tools.update_dataset", "--api-url", url, "--dataset-id", dataset_id]
        result = subprocess.run([*command, "update", "--images", str(images), "--labels", str(labels)],
            env={**os.environ, "DATASET_HUB_API_KEY": credentials["api_key"]}, capture_output=True, text=True, timeout=180)
        assert result.returncode == 0, result.stderr + result.stdout
        assert (tmp_path / f".workspace-{dataset_id}.sqlite").is_file()
        state = require_status(admin.get(f"{dataset}/working-state", timeout=30), 200).json()
        assert state["generation"] == 1
        difference = require_status(admin.post(f"{dataset}/versions/diff", json={"before": "v1", "after": None, "offset": 0, "limit": 60}, timeout=60), 200).json()
        assert (difference["images_before"], difference["images_after"], difference["added_count"], difference["removed_count"], difference["replaced_count"]) == (2, 3, 1, 0, 1)
        changes = {item["image"]["original_name"]: item for item in difference["items"]}
        assert changes["a.png"]["kind"] == "modified" and changes["a.png"]["image_changed"]
        assert changes["a.png"]["image_before"]["content_sha256"] == hashes["a.png"]
        assert changes["a.png"]["image_after"]["content_sha256"] != hashes["a.png"]
        assert changes["b.png"]["labels_changed"] and not changes["b.png"]["image_changed"]
        assert changes["c.png"]["kind"] == "added"
        native = require_status(admin.get(f"{url}/api/tasks/{task_id}/annotations", timeout=30), 200).json()
        assert len(native["shapes"]) == 1
        assert native["shapes"][0]["points"] == [10, 10, 30, 30]
        old_frame = next(index for index, frame in enumerate(meta["frames"]) if hashes["a.png"] in frame["name"])
        assert old_frame in require_status(admin.get(f"{url}/api/tasks/{task_id}/data/meta", timeout=30), 200).json()["deleted_frames"]
        # A partial uploaded file must not overwrite later CVAT edits on other images.
        changed = {**native, "shapes": [{**shape, "points": [14, 14, 34, 34]} for shape in native["shapes"]]}
        require_status(admin.patch(f"{url}/api/tasks/{task_id}/annotations?action=update", json=changed, timeout=30), 200)
        labels.write_text(json.dumps({"images": [{"id": 0, "file_name": "a.png", "width": 80, "height": 60}],
            "categories": [{"id": 1, "name": "object"}],
            "annotations": [{"id": 0, "image_id": 0, "category_id": 1, "bbox": [16, 16, 20, 20], "area": 400, "iscrowd": 0}]}))
        partial = subprocess.run([*command, "update", "--labels", str(labels)],
            env={**os.environ, "DATASET_HUB_API_KEY": credentials["api_key"]}, capture_output=True, text=True, timeout=180)
        assert partial.returncode == 0, partial.stderr + partial.stdout
        preserved = require_status(admin.get(f"{url}/api/tasks/{task_id}/annotations", timeout=30), 200).json()
        assert len(preserved["shapes"]) == 1 and preserved["shapes"][0]["points"] == [14, 14, 34, 34]
        require_status(admin.post(f"{hub}/versions", json={"dataset_id": dataset_id, "dataset_name": f"working-{dataset_id}",
            "dataset_version": "v2", "created_by": "test", "selector": {"dataset_id": dataset_id}}, timeout=120), 201)
        clean = require_status(admin.post(f"{dataset}/versions/diff", json={"before": "v2", "after": None, "offset": 0, "limit": 60}, timeout=60), 200).json()
        assert clean["items"] == []
        frozen = require_status(admin.post(f"{dataset}/versions/diff", json={"before": "v1", "after": "v2", "offset": 0, "limit": 60}, timeout=60), 200).json()
        assert frozen["replaced_count"] == 1 and frozen["added_count"] == 1
        require_status(admin.post(f"{dataset}/versions/v1/revert", json={"expected_generation": 2, "confirm_version": "v1"}, timeout=120), 200)
        restored = require_status(admin.get(f"{url}/api/tasks/{task_id}/annotations", timeout=30), 200).json()
        assert len(restored["shapes"]) == 2
        assert all(shape["points"] == [5, 5, 25, 25] for shape in restored["shapes"])
        assert require_status(admin.get(f"{url}/api/tasks/{task_id}/data/meta", timeout=30), 200).json()["deleted_frames"] == []
        unchanged = require_status(admin.post(f"{dataset}/versions/diff", json={"before": "v1", "after": None, "offset": 0, "limit": 60}, timeout=60), 200).json()
        assert unchanged["items"] == []
        result = subprocess.run([*command, "update", "--remove", hashes["b.png"]], env={**os.environ, "DATASET_HUB_API_KEY": credentials["api_key"]},
            capture_output=True, text=True, timeout=180)
        assert result.returncode == 0, result.stderr + result.stdout
        removed = require_status(admin.post(f"{dataset}/versions/diff", json={"before": "v1", "after": None, "offset": 0, "limit": 60}, timeout=60), 200).json()
        assert removed["removed_count"] == 1 and removed["images_after"] == 1
        still_frozen = require_status(admin.post(f"{dataset}/versions/diff", json={"before": "v1", "after": "v2", "offset": 0, "limit": 60}, timeout=60), 200).json()
        assert still_frozen["replaced_count"] == 1 and still_frozen["added_count"] == 1
        wait_for_sync(admin, url, task_id)
    finally:
        require_status(admin.delete(dataset, timeout=60), 204)


@pytest.mark.skipif(not os.environ.get("CVAT_INTEGRATION_ADMIN"), reason="Requires live CVAT and Viettel S3")
def test_custom_cli_content_roundtrip_and_restore(tmp_path: Path) -> None:
    import subprocess
    import sys

    url = os.environ["CVAT_INTEGRATION_URL"].rstrip("/")
    credentials = json.loads(Path(os.environ["CVAT_INTEGRATION_ADMIN"]).read_text())
    admin = login(url, Credentials.model_validate(credentials))
    hub = f"{url}/api/dataset-hub/v1"
    dataset_id = str(uuid4())
    dataset = f"{hub}/datasets/{dataset_id}"
    images, labels = tmp_path / "images", tmp_path / "labels"
    images.mkdir()
    labels.mkdir()
    Image.new("RGB", (120, 160), "#378a91").save(images / "page.png")
    original = "<table><tr><td>Nội dung gốc</td></tr></table>"
    (labels / "page.labels.json").write_text(json.dumps({"pages": {"0": {"boxes": [
        {"bbox": [100, 200, 900, 950], "label": "Table", "content": original}]}}}), encoding="utf-8")
    environment = {**os.environ, "DATASET_HUB_API_KEY": credentials["api_key"]}
    register = subprocess.run([sys.executable, "-m", "dataset_hub_tools.register_dataset", "--api-url", url,
        "--api-key", credentials["api_key"], "--dataset-id", dataset_id, "--slug", f"custom-{dataset_id}",
        "--pretty-name", "Custom CLI integration", "--max-attempts", "3"], env=environment, capture_output=True, text=True, timeout=60)
    assert register.returncode == 0, register.stderr
    try:
        command = [sys.executable, "-m", "dataset_hub_tools.update_dataset", "--api-url", url, "--dataset-id", dataset_id,
            "update", "--images", str(images), "--labels", str(labels), "--label-format", "custom"]
        dry = subprocess.run([*command, "--dry-run"], env=environment, capture_output=True, text=True, timeout=60)
        assert dry.returncode == 0, dry.stderr
        assert json.loads(dry.stdout)["boxes"] == 1
        uploaded = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=180)
        assert uploaded.returncode == 0, uploaded.stderr
        require_status(admin.post(f"{hub}/versions", json={"dataset_id": dataset_id, "dataset_name": f"custom-{dataset_id}",
            "dataset_version": "v1", "created_by": "test", "selector": {"dataset_id": dataset_id}}, timeout=120), 201)
        tasks = require_status(admin.post(f"{dataset}/cvat/provision", json={"task": "object-detection", "labels": ["Table"], "capacity": 10}, timeout=120), 201).json()
        task_id = tasks[0]["task_id"]
        native = require_status(admin.get(f"{url}/api/tasks/{task_id}/annotations", timeout=30), 200).json()
        shape = native["shapes"][0]
        assert shape["points"] == [12, 32, 108, 152]
        assert shape["attributes"][0]["value"] == original
        edited = {**shape, "attributes": [{**shape["attributes"][0], "value": "Đã sửa nội dung"}]}
        require_status(admin.patch(f"{url}/api/tasks/{task_id}/annotations?action=update", json={**native, "shapes": [edited]}, timeout=30), 200)
        wait_for_sync(admin, url, task_id)
        require_status(admin.post(f"{hub}/versions", json={"dataset_id": dataset_id, "dataset_name": f"custom-{dataset_id}",
            "dataset_version": "v2", "created_by": "test", "selector": {"dataset_id": dataset_id}}, timeout=120), 201)
        difference = require_status(admin.post(f"{dataset}/versions/diff", json={"before": "v1", "after": "v2", "offset": 0, "limit": 60}, timeout=60), 200).json()
        assert len(difference["items"]) == 1 and difference["items"][0]["labels_changed"]
        assert difference["items"][0]["labels_after"][0]["label"]["annotations"][0]["text"] == "Đã sửa nội dung"
        require_status(admin.post(f"{dataset}/versions/v1/revert", json={"expected_generation": 1, "confirm_version": "v1"}, timeout=120), 200)
        restored = require_status(admin.get(f"{url}/api/tasks/{task_id}/annotations", timeout=30), 200).json()
        assert restored["shapes"][0]["attributes"][0]["value"] == original
        assert restored["shapes"][0]["points"] == [12, 32, 108, 152]
        wait_for_sync(admin, url, task_id)
    finally:
        require_status(admin.delete(dataset, timeout=60), 204)
