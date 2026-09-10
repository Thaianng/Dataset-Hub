"""Exercise native shapes through Save, S3 checkpoint, freeze and native restore."""

import io
import os
import secrets
import time
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image

from test_cvat_integration import Credentials, login, require_status, wait_for_sync


@pytest.mark.skipif(not os.environ.get("CVAT_INTEGRATION_ADMIN"), reason="Requires live isolated CVAT dataset")
def test_native_shapes_save_checkpoint_and_restore() -> None:
    url = os.environ["CVAT_INTEGRATION_URL"].rstrip("/")
    admin = login(url, Credentials.model_validate_json(Path(os.environ["CVAT_INTEGRATION_ADMIN"]).read_bytes()))
    hub = f"{url}/api/dataset-hub/v1"
    dataset_id = str(uuid4())
    slug = f"shape-roundtrip-{dataset_id}"
    dataset = f"{hub}/datasets/{dataset_id}"
    require_status(admin.post(f"{hub}/datasets", json={"dataset_id": dataset_id, "slug": slug,
        "pretty_name": "Native shape integration"}, timeout=30), 201)
    task_id: int | None = None
    try:
        buffer = io.BytesIO()
        Image.new("RGB", (100, 100), tuple(secrets.token_bytes(3))).save(buffer, format="PNG")
        uploaded = require_status(admin.post(f"{hub}/uploads/direct", data={"dataset_id": dataset_id,
            "source_system": "shape-test"}, files=[("files", ("page.png", buffer.getvalue(), "image/png"))], timeout=60), 200).json()
        ingested = require_status(admin.post(f"{hub}/ingest/commit", json={"dataset_id": dataset_id,
            "batch_id": str(uuid4()), "source_system": "shape-test", "items": [{"landing_key": item["landing_key"],
            "original_name": item["original_name"]} for item in uploaded["items"]]}, timeout=60), 200).json()
        digest = ingested["items"][0]["content_sha256"]
        tasks = require_status(admin.post(f"{dataset}/cvat/provision", json={"task": "object-detection",
            "labels": ["object"], "capacity": 10}, timeout=120), 201).json()
        task_id = tasks[0]["task_id"]
        label = require_status(admin.get(f"{url}/api/labels", params={"task_id": task_id}, timeout=30), 200).json()["results"][0]
        job = require_status(admin.get(f"{url}/api/jobs", params={"task_id": task_id}, timeout=30), 200).json()["results"][0]
        annotation_url = f"{url}/api/jobs/{job['id']}/annotations"
        kinds = [
            ("cuboid", [10, 10, 10, 40, 40, 10, 40, 40, 20, 20, 20, 50, 50, 20, 50, 50]),
            ("ellipse", [30, 30, 45, 20]), ("polyline", [10, 10, 20, 10]), ("points", [10, 10]),
            ("mask", [0, 9, 10, 10, 12, 12]), ("rectangle", [10, 10, 40, 40]),
            ("polygon", [10, 10, 40, 10, 40, 40]),
        ]
        shapes = [{"type": kind, "points": points, "frame": 0, "label_id": label["id"],
                   "rotation": 15 if kind in {"rectangle", "ellipse"} else 0, "group": 7,
                   "occluded": True, "outside": False, "z_order": 2, "attributes": [], "source": "manual"}
                  for kind, points in kinds]
        initial = require_status(admin.get(annotation_url, timeout=30), 200).json()
        saved = require_status(admin.put(annotation_url, json={"version": initial["version"],
            "shapes": shapes, "tags": [], "tracks": []}, timeout=30), 200).json()
        assert len(saved["shapes"]) == len(kinds)
        wait_for_sync(admin, url, task_id)
        workspace = f"{dataset}/workspace/images/{digest}"
        selection = {"version": None, "revision": None, "history_cursor": None}
        working = require_status(admin.post(workspace, json=selection, timeout=30), 200).json()
        objects = [item for entry in working["labels"] for item in entry["label"]["annotations"]]
        assert sorted(item["cvat_geometry"][0]["type"] for item in objects) == sorted(kind for kind, _ in kinds)
        require_status(admin.post(f"{hub}/versions", json={"dataset_id": dataset_id, "dataset_name": slug,
            "dataset_version": "shapes-v1", "created_by": "test", "selector": {"dataset_id": dataset_id}}, timeout=120), 201)
        latest = require_status(admin.get(annotation_url, timeout=30), 200).json()
        require_status(admin.put(annotation_url, json={"version": latest["version"], "shapes": [],
            "tags": [], "tracks": []}, timeout=30), 200)
        wait_for_sync(admin, url, task_id)
        frozen = require_status(admin.post(workspace, json={**selection, "version": "shapes-v1"}, timeout=30), 200).json()
        assert len([item for entry in frozen["labels"] for item in entry["label"]["annotations"]]) == len(kinds)
        state = require_status(admin.get(f"{dataset}/working-state", timeout=30), 200).json()
        require_status(admin.post(f"{dataset}/versions/shapes-v1/revert", json={
            "confirm_version": "shapes-v1", "expected_generation": state["generation"]}, timeout=120), 200)
        restored = require_status(admin.get(annotation_url, timeout=30), 200).json()["shapes"]
        fields = ("type", "points", "rotation", "group", "occluded", "outside", "z_order", "label_id", "attributes")
        assert sorted(({key: shape[key] for key in fields} for shape in restored), key=lambda shape: shape["type"]) == sorted(
            ({key: shape[key] for key in fields} for shape in saved["shapes"]), key=lambda shape: shape["type"])
        wait_for_sync(admin, url, task_id)
    finally:
        for attempt in range(10):
            response = admin.delete(dataset, timeout=60)
            if response.status_code == 409 and "active annotation or version operation" in response.text:
                print(f"Dataset cleanup waits for sync lock: attempt={attempt + 1}, status=409")
                time.sleep(1)
                continue
            require_status(response, 204)
            break
        else:
            raise AssertionError(f"Dataset cleanup failed: dataset_id={dataset_id}, response={response.text}")
