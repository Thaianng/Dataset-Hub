"""Run inside cvat_server against real Hub, S3 and CVAT.

Prelabels sometimes name a class after a table column or a numbered paragraph. Once a dataset's CVAT project
has its classes, such stray names must not become new classes: provisioning refuses them until the dataset
maps each one to an existing class (or to none), and every Hub-to-CVAT conversion then follows that map."""

import hashlib
import io
import json
import os
import time
from uuid import uuid4

from test_cvat_orientation_live import checked  # runs django.setup()

import pytest
import requests
from PIL import Image, ImageDraw

BASE = "http://cvat-server:8080/api"
HUB = BASE + "/dataset-hub/v1"


def upload_page(api: requests.Session, dataset: str, index: int, categories: list[str]) -> str:
    page = Image.new("RGB", (400, 300), "white")
    ImageDraw.Draw(page).text((20, 20), f"{dataset}: page {index}", fill="black")
    output = io.BytesIO()
    page.save(output, format="PNG")
    content = output.getvalue()
    digest = hashlib.sha256(content).hexdigest()
    name = f"page-{index}.png"
    item = checked(api.post(HUB + "/uploads/direct", data={"dataset_id": dataset, "source_system": "aliases",
        "expand_archives": "false"}, files={"files": (name, content, "image/png")}, timeout=30), 200).json()["items"][0]
    checked(api.post(HUB + "/ingest/commit", json={"dataset_id": dataset, "batch_id": str(uuid4()), "source_system": "aliases",
        "items": [{"landing_key": item["landing_key"], "original_name": item["original_name"]}]}, timeout=30), 200)
    coco = {"images": [{"id": 1, "file_name": name, "width": 400, "height": 300}],
        "categories": [{"id": i + 1, "name": category} for i, category in enumerate(categories)],
        "annotations": [{"id": i + 1, "image_id": 1, "category_id": i + 1, "bbox": [10 + 60 * i, 10, 50, 40], "area": 2000,
            "iscrowd": 0, "text": f"<p>{category}</p>"} for i, category in enumerate(categories)]}
    prelabel = checked(api.post(HUB + "/uploads/direct", data={"dataset_id": dataset, "source_system": "aliases",
        "expand_archives": "false"}, files={"files": (f"prelabel-{index}.json", json.dumps(coco).encode(), "application/json")},
        timeout=30), 200).json()["items"][0]
    checked(api.post(HUB + "/annotations/commit", json={"annotation_set_id": str(uuid4()), "dataset_id": dataset,
        "task": "object-detection", "annotation_format": "coco", "media_type": "application/json", "source_system": "aliases",
        "original_name": f"prelabel-{index}.json", "landing_key": prelabel["landing_key"], "created_by": "test",
        "assets": [digest], "metadata": {}}, timeout=60), 201)
    return digest


def task_labels(api: requests.Session, task: int) -> dict[int, str]:
    return {label["id"]: label["name"] for label in checked(api.get(BASE + f"/labels?task_id={task}&page_size=100", timeout=30),
        200).json()["results"]}


@pytest.mark.usefixtures("active_workforce_quota")
def test_stray_prelabel_classes_need_an_alias() -> None:
    token = os.environ["CVAT_ACCESS_TOKEN"]
    api = requests.Session()
    api.headers["Authorization"] = ("Bearer " if "." in token else "Token ") + token
    dataset = str(uuid4())
    root = HUB + "/datasets/" + dataset
    provision = {"task": "object-detection", "labels": [], "capacity": 10}
    checked(api.post(HUB + "/datasets", json={"dataset_id": dataset, "slug": "aliases-" + dataset,
        "pretty_name": "Label aliases", "task_categories": ["object-detection"]}, timeout=30), 201)
    try:
        upload_page(api, dataset, 0, ["Paragraph", "Table"])
        first = checked(api.post(root + "/cvat/provision", json=provision, timeout=180), 201).json()
        assert sorted(task_labels(api, first[0]["task_id"]).values()) == ["Paragraph", "Table"]
        print("PASS 1: the first batch takes its classes from the prelabels", flush=True)

        second = upload_page(api, dataset, 1, ["Paragraph 7", "Cuối năm", "Table"])
        refused = api.post(root + "/cvat/provision", json=provision, timeout=180)
        assert refused.status_code == 422, (refused.status_code, refused.text)
        assert "'Cuối năm'" in refused.text and "'Paragraph 7'" in refused.text, refused.text
        assert len(checked(api.get(root + "/cvat/tasks", timeout=30), 200).json()) == 1
        print("PASS 2: stray prelabel classes stop provisioning and are named in the error", flush=True)

        aliases = root + "/cvat/label-aliases"
        for bad in ({"Paragraph 7": "Paragraf"}, {"Paragraph 7": "Paragraph", "Paragraph": "Table"}, {" x": "Table"}):
            code = api.put(aliases, json={"aliases": bad}, timeout=30).status_code
            assert code == 422, (bad, code)
        mapping = {"Paragraph 7": "Paragraph", "Cuối năm": None}
        assert checked(api.put(aliases, json={"aliases": mapping}, timeout=30), 200).json() == {"aliases": mapping}
        assert checked(api.get(aliases, timeout=30), 200).json() == {"aliases": mapping}
        print("PASS 3: aliases must point at an existing class and are stored per dataset", flush=True)

        tasks = checked(api.post(root + "/cvat/provision", json=provision, timeout=180), 201).json()
        task = next(row["task_id"] for row in tasks if row["task_id"] != first[0]["task_id"])
        names = task_labels(api, task)
        assert sorted(names.values()) == ["Paragraph", "Table"], names
        shapes = checked(api.get(BASE + f"/tasks/{task}/annotations", timeout=30), 200).json()["shapes"]
        assert sorted(names[shape["label_id"]] for shape in shapes) == ["Paragraph", "Table"], shapes
        job = checked(api.get(BASE + f"/jobs?task_id={task}", timeout=30), 200).json()["results"][0]["id"]
        meta = checked(api.get(BASE + f"/tasks/{task}/data/meta", timeout=30), 200).json()["frames"]
        frame_name = next(frame["name"] for frame in meta if second in frame["name"])
        handoff = checked(api.get(HUB + f"/cvat/jobs/{job}/handoff-shapes", params={"name": frame_name}, timeout=60), 200).json()
        assert sorted(names[shape["label_id"]] for shape in handoff["shapes"]) == ["Paragraph", "Table"], handoff
        print("PASS 4: after aliasing, 'Paragraph 7' arrives as Paragraph, 'Cuối năm' is left out, "
              "no class is added, and the hand-off comparison follows the same map", flush=True)
    finally:
        for attempt in range(5):
            response = api.delete(root, timeout=120)
            if response.status_code != 409 or attempt == 4:
                checked(response, 204)
                break
            time.sleep(2)


@pytest.mark.usefixtures("active_workforce_quota")
def test_merge_stray_classes_keeps_review_and_comparison() -> None:
    from cvat.apps.dataset_hub.merge_cvat_labels import hub_storage, merge_labels
    from cvat.apps.engine.models import HubFrameReview, Job
    from django.utils import timezone

    token = os.environ["CVAT_ACCESS_TOKEN"]
    api = requests.Session()
    api.headers["Authorization"] = ("Bearer " if "." in token else "Token ") + token
    dataset = str(uuid4())
    root = HUB + "/datasets/" + dataset
    checked(api.post(HUB + "/datasets", json={"dataset_id": dataset, "slug": "merge-" + dataset,
        "pretty_name": "Merge stray classes", "task_categories": ["object-detection"]}, timeout=30), 201)
    try:
        digest = upload_page(api, dataset, 0, ["Paragraph", "Paragraph 7", "Cuối năm", "Table"])
        task = checked(api.post(root + "/cvat/provision", json={"task": "object-detection", "labels": [], "capacity": 10},
            timeout=180), 201).json()[0]["task_id"]
        assert sorted(task_labels(api, task).values()) == ["Cuối năm", "Paragraph", "Paragraph 7", "Table"]
        job = Job.objects.get(segment__task_id=task)
        meta = checked(api.get(BASE + f"/tasks/{task}/data/meta", timeout=30), 200).json()["frames"]
        frame = next(index for index, item in enumerate(meta) if digest in item["name"])
        storage = hub_storage()
        from cvat.apps.dataset_hub.frame_review import annotation_fingerprints
        HubFrameReview.objects.create(job=job, frame=frame, fingerprint=annotation_fingerprints(job)[frame], decision="accepted",
            reason="", workspace_generation=storage.database.working_state(dataset).generation, actor_id=1, annotator_id=None,
            reviewed_at=timezone.now())
        revision = job.hub_assignment_revision
        mapping = {"Paragraph 7": "Paragraph", "Cuối năm": None, "Line": None}

        dry = merge_labels(storage, dataset, mapping, "test", apply=False)
        assert (dict(dry.moved), dict(dry.deleted), dry.absent, dry.applied) == \
            ({"Paragraph 7": 1}, {"Cuối năm": 1}, ["Line"], False), dry
        assert sorted(task_labels(api, task).values()) == ["Cuối năm", "Paragraph", "Paragraph 7", "Table"]
        print("PASS 1: the dry run reports what would move and changes nothing", flush=True)

        done = merge_labels(storage, dataset, mapping, "test", apply=True)
        assert done.applied and done.decisions_kept == 1, done
        names = task_labels(api, task)
        assert sorted(names.values()) == ["Paragraph", "Table"], names
        shapes = checked(api.get(BASE + f"/tasks/{task}/annotations", timeout=30), 200).json()["shapes"]
        assert sorted(names[shape["label_id"]] for shape in shapes) == ["Paragraph", "Paragraph", "Table"], shapes
        contents = sorted(attribute["value"] for shape in shapes for attribute in shape["attributes"])
        assert contents == ["<p>Paragraph 7</p>", "<p>Paragraph</p>", "<p>Table</p>"], contents
        job.refresh_from_db()
        assert job.hub_assignment_revision == revision + 1
        decision = HubFrameReview.objects.get(job=job, frame=frame)
        assert decision.fingerprint == annotation_fingerprints(job)[frame], "the accepted image stays accepted"
        assert checked(api.get(root + "/cvat/label-aliases", timeout=30), 200).json()["aliases"] == mapping
        handoff = checked(api.get(HUB + f"/cvat/jobs/{job.pk}/handoff-shapes", params={"name": meta[frame]["name"]},
            timeout=60), 200).json()
        assert sorted(names[shape["label_id"]] for shape in handoff["shapes"]) == ["Paragraph", "Paragraph", "Table"], handoff
        print("PASS 2: boxes moved with their content, the stray box and classes are gone, the image stays accepted, "
              "open editors must reload, and the hand-off comparison still opens", flush=True)
    finally:
        for attempt in range(5):
            response = api.delete(root, timeout=120)
            if response.status_code != 409 or attempt == 4:
                checked(response, 204)
                break
            time.sleep(2)
