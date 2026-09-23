"""Run against a disposable job fixture after the document-label browser smoke test.

DOCUMENT_FIXTURE names the JSON fixture; it must reference a progress-ui-* dataset.
Exercises real native Save, S3 snapshots, history, version diff and CVAT restore.
"""

import json
import os
import time
from pathlib import Path

import requests


def check(response: requests.Response, status: int) -> dict:
    assert response.status_code == status, (response.status_code, response.text)
    return response.json()


def main() -> None:
    fixture = json.loads(Path(os.environ["DOCUMENT_FIXTURE"]).read_text())
    base = "http://cvat-server:8080/api"
    root = base + "/dataset-hub/v1/datasets/" + fixture["dataset"]
    headers = {"Authorization": "Token " + fixture["admin_token"]}
    dataset = check(requests.get(root, headers=headers, timeout=30), 200)
    assert dataset["slug"].startswith("progress-ui-"), "Only disposable progress-ui fixtures are allowed"
    native_url = base + f'/jobs/{fixture["job"]}/annotations'
    sync_url = base + f'/dataset-hub/v1/cvat/tasks/{fixture["task"]}/sync'

    def synced() -> None:
        for attempt in range(90):
            state = check(requests.get(sync_url, headers=headers, timeout=30), 200)
            if state["state"] == "synced":
                return
            if state["state"] == "error" and "changed during synchronization" not in state["error"]:
                raise RuntimeError(state)
            time.sleep(1)
        raise TimeoutError(f"Document tags did not sync: {state}")

    def freeze(name: str) -> None:
        body = {"dataset_id": fixture["dataset"], "dataset_name": dataset["slug"],
            "dataset_version": name, "created_by": "document-test", "selector": {"dataset_id": fixture["dataset"]}}
        check(requests.post(base + '/dataset-hub/v1/versions', headers=headers, json=body, timeout=120), 201)

    synced()
    meta = check(requests.get(base + f'/tasks/{fixture["task"]}/data/meta', headers=headers, timeout=30), 200)
    digest = Path(meta["frames"][0]["name"]).stem
    image_url = root + "/workspace/images/" + digest
    selection = {"version": None, "revision": None, "history_cursor": None}
    before = check(requests.post(image_url, headers=headers, json=selection, timeout=30), 200)
    records = before["labels"][0]["label"]["annotations"]
    assert len(records) == 4 and all("document_annotation" in item and "bbox" not in item for item in records)
    revision = before["labels"][0]["annotation_set_id"]
    history = check(requests.get(base + f'/dataset-hub/v1/cvat/tasks/{fixture["task"]}/history-shapes',
        params={"name": meta["frames"][0]["name"], "revision": revision}, headers=headers, timeout=30), 200)
    assert len(history["tags"]) == 4 and history["shapes"] == []
    freeze("document-before")
    loaded = requests.get(native_url, headers=headers, timeout=30)
    payload = check(loaded, 200)
    changed = json.loads(payload["tags"][0]["attributes"][0]["value"])
    changed["key"] += " corrected"
    payload["tags"][0]["attributes"][0]["value"] = json.dumps(changed, ensure_ascii=False)
    save_headers = {**headers, "X-Hub-Generation": loaded.headers["X-Hub-Generation"],
        "X-Hub-Assignment": loaded.headers["X-Hub-Assignment"]}
    check(requests.patch(native_url, params={"action": "update"}, headers=save_headers, json=payload, timeout=30), 200)
    synced()
    frozen = check(requests.post(image_url, headers=headers, json={**selection, "version": "document-before"}, timeout=30), 200)
    assert frozen["labels"][0]["label"]["annotations"] == records
    freeze("document-after")
    difference = check(requests.post(root + '/versions/diff', headers=headers,
        json={"before": "document-before", "after": "document-after", "offset": 0, "limit": 60}, timeout=120), 200)
    assert difference["changed_count"] == 1 and difference["labels_before"] == difference["labels_after"] == 4, difference
    state = check(requests.get(root + '/working-state', headers=headers, timeout=30), 200)
    check(requests.post(root + '/versions/document-before/revert', headers=headers,
        json={"expected_generation": state["generation"], "confirm_version": "document-before"}, timeout=120), 200)
    restored = check(requests.get(native_url, headers=headers, timeout=30), 200)
    assert len(restored["tags"]) == 4 and restored["shapes"] == []
    assert all(not json.loads(tag["attributes"][0]["value"])["key"].endswith(" corrected") for tag in restored["tags"])
    stale = requests.patch(native_url, params={"action": "update"}, headers=save_headers, json=payload, timeout=30)
    assert stale.status_code == 409, stale.text
    synced()
    deleted = requests.delete(root + '/cvat/assignment', headers=headers, timeout=120)
    assert deleted.status_code == 200, deleted.text
    after_delete = check(requests.post(image_url, headers=headers, json=selection, timeout=30), 200)
    assert sum(len(entry["label"]["annotations"]) for entry in after_delete["labels"]) == 4, after_delete
    check(requests.post(root + '/cvat/provision-all', headers=headers,
        json={"task": "key-information-extraction", "labels": ["KIE", "QA"]}, timeout=30), 202)
    for attempt in range(90):
        provision = check(requests.get(root + '/cvat/provision-all', headers=headers, timeout=30), 200)
        assert provision["state"] != "failed", provision
        if provision["state"] == "completed":
            break
        time.sleep(2)
    else:
        raise TimeoutError(provision)
    tasks = check(requests.get(root + '/cvat/tasks', headers=headers, timeout=30), 200)
    fixture["task"] = tasks[0]["task_id"]
    jobs = check(requests.get(base + '/jobs', params={"task_id": fixture["task"]}, headers=headers, timeout=30), 200)
    fixture["job"] = jobs["results"][0]["id"]
    Path(os.environ["DOCUMENT_FIXTURE"]).write_text(json.dumps(fixture))
    imported = check(requests.get(base + f'/jobs/{fixture["job"]}/annotations', headers=headers, timeout=30), 200)
    assert len(imported["tags"]) == 4 and not imported["shapes"], imported
    print("PASS: deleting/recreating assignment imports exactly four KIE/QA labels without duplicates", flush=True)
    print("PASS: KIE/QA Save, Hub labels, immutable version, key-only diff, native history, restore and stale-save guard", flush=True)


if __name__ == "__main__":
    main()
