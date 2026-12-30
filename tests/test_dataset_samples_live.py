"""Sample routes against the hubtest databases: choice of images, labels, orientation, frozen versions, access."""
import hashlib
import io
import json
import secrets
from uuid import uuid4

from test_acceptance_desk_live import storage_context  # sets up Django first

from fastapi.testclient import TestClient
from PIL import Image as PillowImage

from storage_api.annotation import commit_annotation
from storage_api.app import app
from storage_api.ingest import run_batch
from storage_api.models import AnnotationCommitRequest, CommitItem, IngestCommitRequest


def test_sample_routes():
    storage = storage_context()
    app.state.storage = storage
    database = storage.database
    tag = uuid4().hex[:8]
    keys = {role: f"dh_{secrets.token_urlsafe(24)}" for role in ("owner", "viewer", "outsider", "annotator")}
    people = {role: uuid4() for role in keys}
    dataset = uuid4()
    with database.comparison_connection() as db:
        for role, identity in people.items():
            db.execute("INSERT INTO users(user_id,display_name,api_key_hash,is_admin,is_annotator) VALUES(%s,%s,%s,false,%s)",
                (identity, f"smp-{role}-{tag}", hashlib.sha256(keys[role].encode()).digest(), role == "annotator"))
        db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Samples',%s)",
            (dataset, str(dataset), people["owner"]))
        db.execute("INSERT INTO dataset_members(dataset_id,user_id,role,added_by) VALUES(%s,%s,'viewer',%s)",
            (dataset, people["viewer"], people["owner"]))
    items = []
    for page in range(12):
        output = io.BytesIO()
        PillowImage.new("RGB", (40, 30), (page * 20, 80, int(tag[:2], 16))).save(output, format="PNG")
        key = f"{storage.s3.raw_root}test/{uuid4().hex}.png"
        storage.s3.put_landing(key, output.getvalue(), "image/png")
        items.append(CommitItem(landing_key=key, original_name=f"smp-{tag}-{page}.png"))
    report = run_batch(storage.s3, database, IngestCommitRequest(batch_id=uuid4().hex, dataset_id=dataset, source_system="test",
        items=items), 1, 1000000)
    hashes = [item.content_sha256 for item in report.items]
    # Two label files with clashing ids cover the first eight images; four images stay without labels.
    for start in (0, 4):
        names = [f"smp-{tag}-{page}.png" for page in range(start, start + 4)]
        coco = {"images": [{"id": n, "file_name": name, "width": 40, "height": 30} for n, name in enumerate(names, 1)],
            "categories": [{"id": 1, "name": f"kind-{start}"}],
            "annotations": [{"id": n, "image_id": n, "category_id": 1, "bbox": [n, 2, 5, 6]} for n in range(1, 5)]}
        key = f"{storage.s3.raw_root}test/{uuid4().hex}.json"
        storage.s3.put_landing(key, json.dumps(coco).encode(), "application/json")
        commit_annotation(storage.s3, database, AnnotationCommitRequest(annotation_set_id=uuid4(), dataset_id=dataset,
            task="object-detection", annotation_format="coco", media_type="application/json", source_system="test",
            original_name=f"boxes-{start}.json", landing_key=key, created_by="test", assets=hashes[start:start + 4], metadata={}),
            storage.settings.max_annotation_bytes, "accepted")
    client = TestClient(app)

    def post(path, body, role="viewer", expected=200):
        response = client.post(f"/v1/datasets/{dataset}{path}", headers={"X-API-Key": keys[role]}, json=body)
        assert response.status_code == expected, response.text
        return response.json()

    def digests(page):
        return [item["content_sha256"] for item in page["items"]]

    first = post("/samples", {"count": 5, "seed": 7})
    assert len(set(digests(first))) == 5 and set(digests(first)) <= set(hashes[:8])
    assert digests(post("/samples", {"count": 5, "seed": 7})) == digests(first)
    # A larger sample with the same seed starts with the same images.
    assert digests(post("/samples", {"count": 50, "seed": 7}))[:5] == digests(first)
    assert set(digests(post("/samples", {"count": 50, "seed": 7}))) == set(hashes[:8])
    assert len({tuple(digests(post("/samples", {"count": 5, "seed": seed}))) for seed in range(6)}) > 1
    assert set(digests(post("/samples", {"count": 50, "seed": 7, "labeled_only": False}))) == set(hashes)
    assert "s3_key" not in first["items"][0] and first["items"][0]["url"].startswith("http")

    labels = post("/samples/labels", {"hashes": digests(first), "version": None})
    assert set(digests(labels)) == set(digests(first))
    for item in labels["items"]:
        page = hashes.index(item["content_sha256"])
        (row,) = item["labels"]
        assert row["annotation_format"] == "coco" and row["image_orientation"] == 1
        assert [(a["category_name"], a["bbox"]) for a in row["label"]["annotations"]] == [
            (f"kind-{page // 4 * 4}", [page % 4 + 1, 2, 5, 6])]

    # A frozen version keeps its own images and orientations.
    turned = digests(first)[0]
    database.set_image_orientation(dataset, bytes.fromhex(turned), 6, "test")
    frozen = client.post("/v1/versions", headers={"X-API-Key": keys["owner"]}, json={"dataset_id": str(dataset),
        "dataset_name": str(dataset), "dataset_version": "v1", "created_by": "test", "selector": {"dataset_id": str(dataset)}})
    assert frozen.status_code == 201, frozen.text
    database.set_image_orientation(dataset, bytes.fromhex(turned), 1, "test")
    live, version = (post("/samples", {"count": 5, "seed": 7, "version": name}) for name in (None, "v1"))
    assert digests(version) == digests(live) == digests(first)
    assert {item["content_sha256"]: item["orientation"] for item in version["items"]} == {
        digest: 6 if digest == turned else 1 for digest in digests(first)}
    assert {item["orientation"] for item in live["items"]} == {1}
    assert {name: item for name, item in version["items"][0].items() if name not in {"url", "orientation"}} == \
        {name: item for name, item in live["items"][0].items() if name not in {"url", "orientation"}}
    assert set(digests(post("/samples", {"count": 50, "seed": 7, "version": "v1", "labeled_only": False}))) == set(hashes)
    saved = post("/samples/labels", {"hashes": digests(first), "version": "v1"})
    assert {item["content_sha256"]: item["labels"][0]["label"]["annotations"] for item in saved["items"]} == \
        {item["content_sha256"]: item["labels"][0]["label"]["annotations"] for item in labels["items"]}
    post("/samples", {"count": 5, "seed": 7, "version": "missing"}, expected=404)

    for body in ({"count": 0, "seed": 1}, {"count": 1001, "seed": 1}, {"count": 5, "seed": -1}):
        post("/samples", body, expected=422)
    for role in ("outsider", "annotator"):
        post("/samples", {"count": 5, "seed": 7}, role, 403)
        post("/samples/labels", {"hashes": digests(first), "version": None}, role, 403)
    with database.comparison_connection() as db:
        actor, details = db.execute("SELECT actor_id, detail FROM audit_log WHERE dataset_id=%s AND action='dataset.samples_downloaded' "
            "ORDER BY at LIMIT 1", (dataset,)).fetchone()
        assert actor == people["viewer"] and details == {"n_images": 5, "dataset_version": None, "seed": 7}
    assert client.post(f"/v1/datasets/{dataset}/trash", headers={"X-API-Key": keys["owner"]}).status_code == 200
    post("/samples", {"count": 5, "seed": 7}, expected=409)
