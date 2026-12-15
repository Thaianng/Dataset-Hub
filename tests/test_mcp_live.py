"""MCP label-review endpoint against the hubtest databases: protocol, job lookup, labels, rendering, access control."""
import base64
import hashlib
import io
import os
import secrets
from uuid import uuid4

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
import django
django.setup()

from django.contrib.auth import get_user_model
from fastapi.testclient import TestClient
from PIL import Image as PillowImage
from rest_framework.test import APIClient

from cvat.apps.engine.models import Data, Image, Job, Label, Segment, Task
from storage_api import label_review_render as render
from storage_api.app import app
from storage_api.cvat_sync import checkpoint_cvat
from test_acceptance_desk_live import storage_context

BLOCK = (120, 30, 170, 70)  # red block drawn into the page, x0 y0 x1 y1


def test_render_follows_exif_and_hub_orientation():
    upright = PillowImage.new("RGB", (300, 200), "white")
    upright.paste((255, 0, 0), (200, 40, 260, 80))
    exif = PillowImage.Exif()
    exif[0x0112] = 6  # stored rotated; EXIF 6 turns it back 90 degrees clockwise
    stored = io.BytesIO()
    upright.transpose(PillowImage.Transpose.ROTATE_90).save(stored, "JPEG", quality=95, exif=exif)
    shown = render.upright(stored.getvalue(), 3)  # then the Hub correction rotates 180 degrees
    assert shown.size == (300, 200)
    assert shown.getpixel((70, 140))[0] > 200 and shown.getpixel((70, 140))[1] < 80
    region, box = render.crop(shown, render.shape(1, {"bbox": [40, 120, 60, 40], "category_name": "red"}).box)
    assert max(region.size) == render.MIN_CROP_SIDE
    middle = region.getpixel((round((box[0] + box[2]) / 2), round((box[1] + box[3]) / 2)))
    assert middle[0] > 200 and middle[1] < 80


def rpc(client, key, method, params=None, identifier=1):
    response = client.post("/v1/mcp", headers={"X-API-Key": key},
        json={"jsonrpc": "2.0", "id": identifier, "method": method, "params": params or {}})
    assert response.status_code == 200, response.text
    body = response.json()
    assert "error" not in body, body
    return body["result"]


def tool(client, key, name, arguments):
    return rpc(client, key, "tools/call", {"name": name, "arguments": arguments})


def test_mcp_review_flow():
    from django.conf import settings as django_settings
    assert django_settings.DATABASES["default"]["NAME"] == "partner_review_cvat_test"
    storage = storage_context()
    app.state.storage = storage
    database = storage.database
    owner_key, outsider_key = (f"dh_{secrets.token_urlsafe(24)}" for _ in range(2))
    cvat_owner = get_user_model().objects.create_user(username=f"mcp-owner-{uuid4().hex[:10]}", is_superuser=True, is_staff=True)
    dataset = uuid4()
    with database.comparison_connection() as db:
        owner = uuid4()
        db.execute("INSERT INTO users(user_id,display_name,api_key_hash,cvat_user_id,is_admin) VALUES(%s,%s,%s,%s,false)",
            (owner, cvat_owner.username, hashlib.sha256(owner_key.encode()).digest(), cvat_owner.pk))
        db.execute("INSERT INTO users(user_id,display_name,api_key_hash,is_admin) VALUES(%s,%s,%s,false)",
            (uuid4(), f"mcp-outsider-{uuid4().hex[:10]}", hashlib.sha256(outsider_key.encode()).digest()))
        db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'MCP fixture',%s)",
            (dataset, str(dataset), owner))
    from storage_api.ingest import run_batch
    from storage_api.models import CommitItem, IngestCommitRequest
    items = []
    for page in range(2):
        picture = PillowImage.new("RGB", (300, 200), (250, 250, 245 - page))
        picture.paste((255, 0, 0), BLOCK)
        output = io.BytesIO()
        picture.save(output, format="PNG")
        key = f"{storage.s3.raw_root}test/{uuid4().hex}.png"
        storage.s3.put_landing(key, output.getvalue(), "image/png")
        items.append(CommitItem(landing_key=key, original_name=f"mcp-page-{page}.png"))
    report = run_batch(storage.s3, database, IngestCommitRequest(batch_id=uuid4().hex, dataset_id=dataset,
        source_system="test", items=items), 1, 1000000)
    hashes = [item.content_sha256 for item in report.items]
    assert all(hashes) and len(set(hashes)) == 2, report
    data = Data.objects.create(size=2, stop_frame=1, image_quality=100, chunk_size=2)
    Image.objects.bulk_create([Image(data=data, path=f"{digest}.png", frame=i, width=300, height=200)
        for i, digest in enumerate(hashes)])
    task = Task.objects.create(name="MCP fixture", owner=cvat_owner, data=data, mode="annotation", media_type="image")
    job = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=1),
        type="annotation", stage="annotation", state="new")
    with database.comparison_connection() as db:
        db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','fixture','test',true)",
            (task.pk, dataset))
        for digest in hashes:
            db.execute("INSERT INTO cvat_task_assets(task_id,content_sha256) VALUES(%s,%s)", (task.pk, bytes.fromhex(digest)))
    label = Label.objects.create(task=task, name="stamp", type="rectangle")
    writer = APIClient()
    writer.force_authenticate(user=cvat_owner)
    shape = {"type": "rectangle", "frame": 1, "label_id": label.pk, "points": list(BLOCK), "occluded": False,
        "outside": False, "z_order": 0, "rotation": 0, "group": 0, "attributes": []}
    response = writer.patch(f"/api/jobs/{job.pk}/annotations?action=create",
        {"version": 0, "tags": [], "shapes": [shape], "tracks": []}, format="json")
    assert response.status_code == 200, response.content
    checkpoint_cvat(storage, dataset, "mcp-test")

    client = TestClient(app)
    assert client.post("/v1/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 401
    assert client.get("/v1/mcp", headers={"X-API-Key": owner_key}).status_code == 405
    assert client.post("/v1/mcp", headers={"X-API-Key": owner_key},
        json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
    hello = rpc(client, owner_key, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"}})
    assert hello["protocolVersion"] == "2025-03-26" and "tools" in hello["capabilities"]
    tools = rpc(client, owner_key, "tools/list")["tools"]
    assert {item["name"] for item in tools} == {"find_datasets", "get_job", "list_images", "search_labels", "get_labels", "view_image"}
    assert all(item["annotations"]["readOnlyHint"] for item in tools)
    prompt = rpc(client, owner_key, "prompts/get", {"name": "review_job", "arguments": {"job_id": str(job.pk)}})
    assert str(job.pk) in prompt["messages"][0]["content"]["text"]

    import json
    found = tool(client, owner_key, "get_job", {"job_id": job.pk})
    assert not found["isError"], found
    detail = json.loads(found["content"][0]["text"])
    assert detail["dataset_id"] == str(dataset) and detail["stage"] == "annotation"
    assert [(row["frame"], row["content_sha256"]) for row in detail["images"]] == [(0, hashes[0]), (1, hashes[1])]
    assert detail["images"][1]["cvat_url"].endswith(f"/tasks/{task.pk}/jobs/{job.pk}?frame=1")

    labels = tool(client, owner_key, "get_labels", {"dataset_id": str(dataset), "content_sha256": hashes[1]})
    assert not labels["isError"], labels
    annotations = json.loads(labels["content"][0]["text"])["annotations"]
    assert [(row["n"], row["category"]) for row in annotations] == [(1, "stamp")]
    x, y, width, height = annotations[0]["bbox"]
    assert (round(x), round(y), round(x + width), round(y + height)) == BLOCK

    view = tool(client, owner_key, "view_image", {"dataset_id": str(dataset), "content_sha256": hashes[1]})
    assert not view["isError"], view
    assert view["content"][0]["type"] == "image" and view["content"][0]["mimeType"] == "image/jpeg"
    drawn = PillowImage.open(io.BytesIO(base64.b64decode(view["content"][0]["data"]))).convert("RGB")
    assert drawn.size == (300, 200)
    zoom = tool(client, owner_key, "view_image", {"dataset_id": str(dataset), "content_sha256": hashes[1], "crop_annotation": 1})
    region = PillowImage.open(io.BytesIO(base64.b64decode(zoom["content"][0]["data"]))).convert("RGB")
    centre = region.getpixel((region.width // 2, region.height // 2))
    assert centre[0] > 200 and centre[1] < 60, centre
    missing = tool(client, owner_key, "view_image", {"dataset_id": str(dataset), "content_sha256": hashes[1], "crop_annotation": 9})
    assert missing["isError"] and "valid numbers are 1..1" in missing["content"][0]["text"]
    unlabeled = json.loads(tool(client, owner_key, "get_labels", {"dataset_id": str(dataset), "content_sha256": hashes[0]})["content"][0]["text"])
    assert unlabeled["annotations"] == []

    denied = tool(client, outsider_key, "get_job", {"job_id": job.pk})
    assert denied["isError"] and "cannot read its dataset" in denied["content"][0]["text"]
    blocked = tool(client, outsider_key, "view_image", {"dataset_id": str(dataset), "content_sha256": hashes[1]})
    assert blocked["isError"] and all(item["type"] == "text" for item in blocked["content"])
    listed = json.loads(tool(client, outsider_key, "find_datasets", {"query": str(dataset)})["content"][0]["text"])
    assert listed["items"] == []
    invalid = tool(client, owner_key, "get_labels", {"dataset_id": str(dataset)})
    assert invalid["isError"] and "content_sha256" in invalid["content"][0]["text"]
    unknown = client.post("/v1/mcp", headers={"X-API-Key": owner_key},
        json={"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "delete_everything"}}).json()
    assert unknown["error"]["code"] == -32602
