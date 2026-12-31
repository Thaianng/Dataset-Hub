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
    readers = {"find_datasets", "get_job", "list_images", "search_labels", "get_labels", "view_image", "list_rework",
               "get_frame", "count_acceptance"}
    assert {item["name"] for item in tools} == readers | {"accept_job", "return_job", "save_labels"}
    assert all(item["annotations"]["readOnlyHint"] == (item["name"] in readers) for item in tools)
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

    # Every answered call left one row naming the job and frame; refused and invalid calls left none.
    def calls():
        with database.comparison_connection() as db:
            return db.execute("SELECT action, dataset_id, detail FROM audit_log WHERE actor_id=%s ORDER BY audit_id", (owner,)).fetchall()
    logged = calls()
    assert [row[0] for row in logged] == ["mcp.get_job", "mcp.get_labels", "mcp.view_image", "mcp.view_image", "mcp.get_labels"]
    assert all(row[1] == dataset and row[2]["job_id"] == job.pk and row[2]["user_agent"] for row in logged), logged
    assert [(row[2].get("frame"), row[2].get("image"), row[2].get("crop_annotation")) for row in logged] == [
        (None, None, None), (1, None, None), (1, True, None), (1, True, 1), (0, None, None)]
    framed = tool(client, owner_key, "get_frame", {"job_id": job.pk, "frame": 0})
    assert not framed["isError"], framed
    assert not tool(client, owner_key, "get_frame", {"job_id": job.pk, "frame": 0, "view": False})["isError"]
    picture, bare = calls()[len(logged):]
    assert picture[2]["content_sha256"] == bare[2]["content_sha256"] == hashes[0]
    assert picture[2]["image"] is True and "image" not in bare[2]
    from storage_api import mcp_audit
    assert mcp_audit.images_viewed(storage, owner, job.pk) == 2  # frame 1 twice, frame 0 once with its picture
    from cvat.apps.dataset_hub.audit_views import Filters, Scope, hub_rows
    from datetime import datetime, timedelta, timezone
    window = {"start": datetime.now(timezone.utc) - timedelta(hours=1), "end": datetime.now(timezone.utc) + timedelta(hours=1)}
    shown = hub_rows(Scope(everything=True, sensitive=True), Filters(**window, job=job.pk, category="data"))
    assert len(shown) == 7 and all(row.user_agent and "user_agent" not in row.detail for row in shown), shown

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
    assert len(calls()) == 7


def test_mcp_accept_and_return_jobs():
    import json

    from rest_framework.test import APIRequestFactory, force_authenticate

    from cvat.apps.dataset_hub import acceptance_desk as views
    from cvat.apps.dataset_hub.frame_review_views import frame_review
    from cvat.apps.dataset_hub.partner_views import engagements, manage_engagement, partners
    from cvat.apps.engine.models import HubAcceptanceAssignment, HubAuditEvent, HubFrameReview, HubWorkNotification

    storage = storage_context()
    app.state.storage = storage
    database = storage.database
    # 0 superuser, 1 holder administrator, 2 other administrator, 3 annotator, 4 partner reviewer.
    roles = ["super", "admin", "admin", "annotator", "annotator"]
    users = [get_user_model().objects.create_user(username=f"mcp-decide-{role}-{uuid4().hex[:8]}",
        is_superuser=role == "super", is_staff=role == "super") for role in roles]
    keys = {index: f"dh_{secrets.token_urlsafe(24)}" for index in (1, 2)}
    unlinked_key = f"dh_{secrets.token_urlsafe(24)}"
    dataset = uuid4()
    with database.comparison_connection() as db:
        for index, (user, role) in enumerate(zip(users, roles)):
            key = keys.get(index)
            db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,%s,%s,%s)",
                (uuid4(), user.username, user.pk, role in {"super", "admin"}, role == "annotator",
                 hashlib.sha256(key.encode()).digest() if key else None))
        db.execute("INSERT INTO users(user_id,display_name,api_key_hash,is_admin) VALUES(%s,%s,%s,true)",
            (uuid4(), f"mcp-unlinked-{uuid4().hex[:8]}", hashlib.sha256(unlinked_key.encode()).digest()))
        owner = db.execute("SELECT user_id FROM users WHERE cvat_user_id=%s", (users[0].pk,)).fetchone()[0]
        db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'MCP decisions',%s)",
            (dataset, str(dataset), owner))
    from storage_api.ingest import run_batch
    from storage_api.models import CommitItem, IngestCommitRequest
    items = []
    for page in range(4):
        output = io.BytesIO()
        PillowImage.new("RGB", (64, 48), (page * 50, 120, 90)).save(output, format="PNG")
        key = f"{storage.s3.raw_root}test/{uuid4().hex}.png"
        storage.s3.put_landing(key, output.getvalue(), "image/png")
        items.append(CommitItem(landing_key=key, original_name=f"decide-{page}.png"))
    report = run_batch(storage.s3, database, IngestCommitRequest(batch_id=uuid4().hex, dataset_id=dataset,
        source_system="test", items=items), 1, 1000000)
    hashes = [item.content_sha256 for item in report.items]
    data = Data.objects.create(size=4, stop_frame=3, image_quality=100, chunk_size=2)
    Image.objects.bulk_create([Image(data=data, path=f"{digest}.png", frame=i, width=64, height=48) for i, digest in enumerate(hashes)])
    task = Task.objects.create(name="MCP decisions", owner=users[0], data=data, mode="annotation", media_type="image")
    jobs = [Job.objects.create(segment=Segment.objects.create(task=task, start_frame=2 * i, stop_frame=2 * i + 1),
        type="annotation", stage="annotation", state="new") for i in range(2)]
    with database.comparison_connection() as db:
        db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','fixture','test',true)",
            (task.pk, dataset))
        for digest in hashes:
            db.execute("INSERT INTO cvat_task_assets(task_id,content_sha256) VALUES(%s,%s)", (task.pk, bytes.fromhex(digest)))
    label = Label.objects.create(task=task, name="paragraph", type="rectangle")
    factory = APIRequestFactory()

    def call(view, actor, method, body, status, **kwargs):
        request = getattr(factory, method)("/", body, format="json")
        force_authenticate(request, user=users[actor])
        response = view(request, **kwargs)
        assert response.status_code == status, (view.__name__, response.status_code, response.data)
        return response.data

    def as_user(actor):
        client = APIClient()
        client.force_authenticate(user=users[actor])
        return client

    partner_name = str(uuid4())
    partner = next(item for item in call(partners, 0, "post", {"name": partner_name, "members": [
        {"user_id": users[4].pk, "reviewer": True}, {"user_id": users[3].pk, "reviewer": False}]}, 200) if item["name"] == partner_name)
    page = call(engagements, 0, "post", {"dataset_id": str(dataset), "partner_id": partner["id"], "max_active_jobs": 5, "max_rejections": 3}, 200)
    engagement = next(item for item in page["items"] if item["dataset_id"] == str(dataset))["id"]
    call(views.acceptance, 0, "put", {"reviewers": [users[1].pk, users[2].pk], "auto_assign": False}, 200, engagement_id=engagement)
    for job in jobs:
        call(manage_engagement, 0, "post", {"job_id": job.pk, "user_id": users[3].pk}, 200, engagement_id=engagement)
        shape = {"type": "rectangle", "frame": job.segment.start_frame, "label_id": label.pk, "points": [2, 2, 20, 20],
            "occluded": False, "outside": False, "z_order": 0, "rotation": 0, "group": 0, "attributes": []}
        response = as_user(3).patch(f"/api/jobs/{job.pk}/annotations?action=create",
            {"version": 0, "tags": [], "shapes": [shape], "tracks": []}, format="json")
        assert response.status_code == 200, response.content
        assert as_user(3).patch(f"/api/jobs/{job.pk}", {"stage": "validation", "state": "new"}, format="json").status_code == 200
        for frame in (job.segment.start_frame, job.segment.stop_frame):
            review = call(frame_review, 4, "get", {}, 200, job_id=job.pk, frame=frame)
            call(frame_review, 4, "post", {"revision": review["revision"], "action": "accepted", "reason": ""}, 200, job_id=job.pk, frame=frame)
        assert as_user(4).patch(f"/api/jobs/{job.pk}", {"stage": "acceptance", "state": "new"}, format="json").status_code == 200
    call(views.distribute, 0, "post", {"mode": "counts", "counts": [{"user_id": users[1].pk, "jobs": 2}]}, 200, engagement_id=engagement)
    assert set(HubAcceptanceAssignment.objects.filter(job__in=jobs).values_list("reviewer_id", flat=True)) == {users[1].pk}

    client = TestClient(app)
    tools = {item["name"]: item for item in rpc(client, keys[1], "tools/list")["tools"]}
    assert tools["accept_job"]["annotations"]["destructiveHint"] and not tools["accept_job"]["annotations"]["readOnlyHint"]
    assert tools["get_job"]["annotations"]["readOnlyHint"]

    # count_acceptance gives the desk's numbers: both jobs open, held by users[1], none for users[2].
    def counted(key, **args):
        return json.loads(tool(client, key, "count_acceptance", args)["content"][0]["text"])
    held = counted(keys[1], dataset_id=str(dataset))
    [entry] = held["datasets"]
    assert (held["open_jobs"], held["open_images"], held["accepted_images"]) == (2, 4, 0), held
    assert entry["partner"] == partner_name and entry["dataset_name"] == "MCP decisions"
    assert entry["holders"] == [{"name": users[1].username, "jobs": 2, "images": 4}] and entry["mine"] == {"jobs": 2, "images": 4}
    assert entry["unassigned"] == {"jobs": 0, "images": 0}
    assert counted(keys[2], dataset_id=str(dataset))["datasets"][0]["mine"] == {"jobs": 0, "images": 0}
    everywhere = counted(keys[1])
    assert next(item for item in everywhere["datasets"] if item["dataset_id"] == str(dataset)) == entry
    detail = json.loads(tool(client, keys[1], "get_job", {"job_id": jobs[0].pk})["content"][0]["text"])
    assert detail["stage"] == "acceptance" and detail["acceptance_holder"] == users[1].username and detail["labels_version"]

    # Only the holder decides; an account without a CVAT link cannot decide at all.
    other = tool(client, keys[2], "accept_job", {"job_id": jobs[0].pk, "labels_version": detail["labels_version"]})
    assert other["isError"] and "another administrator" in other["content"][0]["text"], other
    unlinked = tool(client, unlinked_key, "accept_job", {"job_id": jobs[0].pk, "labels_version": detail["labels_version"]})
    assert unlinked["isError"] and "not linked" in unlinked["content"][0]["text"], unlinked

    # Labels edited after the review make the reviewed version stale.
    shape = {"type": "rectangle", "frame": 1, "label_id": label.pk, "points": [5, 5, 30, 30], "occluded": False,
        "outside": False, "z_order": 0, "rotation": 0, "group": 0, "attributes": []}
    assert as_user(0).patch(f"/api/jobs/{jobs[0].pk}/annotations?action=create",
        {"version": 0, "tags": [], "shapes": [shape], "tracks": []}, format="json").status_code == 200
    stale = tool(client, keys[1], "accept_job", {"job_id": jobs[0].pk, "labels_version": detail["labels_version"]})
    assert stale["isError"] and "Labels changed" in stale["content"][0]["text"], stale
    fresh = json.loads(tool(client, keys[1], "get_job", {"job_id": jobs[0].pk})["content"][0]["text"])["labels_version"]
    assert fresh != detail["labels_version"]
    seen = tool(client, keys[1], "view_image", {"dataset_id": str(dataset), "content_sha256": hashes[1]})
    assert not seen["isError"], seen
    accepted = tool(client, keys[1], "accept_job", {"job_id": jobs[0].pk, "labels_version": fresh, "note": "checked by Claude"})
    assert not accepted["isError"], accepted
    jobs[0].refresh_from_db()
    assert (jobs[0].stage, jobs[0].state) == ("acceptance", "completed")
    again = tool(client, keys[1], "accept_job", {"job_id": jobs[0].pk, "labels_version": fresh})
    assert again["isError"] and "not waiting for acceptance" in again["content"][0]["text"]
    assert HubAuditEvent.objects.filter(action="job.accepted", job_id=jobs[0].pk, actor_id=users[1].pk, detail__via="mcp").exists()

    # The accepted list says how many of the job's images the acceptor opened; the partner's row does not.
    done = call(views.accepted, 1, "get", {}, 200, engagement_id=engagement)["jobs"]
    assert [(row["id"], row["via"], row["images"], row["viewed"]) for row in done] == [(jobs[0].pk, "mcp", 2, 1)], done
    assert "images_viewed" not in HubAuditEvent.objects.get(action="job.accepted", job_id=jobs[0].pk).detail
    from storage_api import mcp_audit
    with database.comparison_connection() as db:
        holder = db.execute("SELECT user_id FROM users WHERE cvat_user_id=%s", (users[1].pk,)).fetchone()[0]
    assert mcp_audit.images_viewed(storage, holder, jobs[0].pk) == 0  # the decision starts a new round

    # Return: frames must belong to the job; the rejection notes reach the frames and the validator.
    outside = tool(client, keys[1], "return_job", {"job_id": jobs[1].pk, "problems": [{"frame": 0, "note": "wrong frame"}]})
    assert outside["isError"] and "not in job" in outside["content"][0]["text"], outside
    jobs[1].refresh_from_db()
    assert jobs[1].stage == "acceptance"
    returned = tool(client, keys[1], "return_job", {"job_id": jobs[1].pk, "problems": [
        {"frame": 2, "note": "Box misses the stamp"}, {"frame": 2, "note": "Wrong category"}, {"frame": 3, "note": "Missing total"}]})
    assert not returned["isError"], returned
    jobs[1].refresh_from_db()
    assert (jobs[1].stage, jobs[1].state) == ("validation", "new")
    reasons = dict(HubFrameReview.objects.filter(job=jobs[1]).values_list("frame", "reason"))
    assert reasons[2] == "Nghiệm thu: Box misses the stamp; Wrong category" and reasons[3] == "Nghiệm thu: Missing total"
    notice = HubWorkNotification.objects.filter(job=jobs[1], recipient_id=users[4].pk, kind=HubWorkNotification.Kind.FRAME_REJECTED).latest("pk")
    assert "frame 3: Missing total" in notice.message
    assert HubAuditEvent.objects.filter(action="acceptance.returned", job_id=jobs[1].pk, detail__via="mcp").exists()
    with database.comparison_connection() as db:
        [sent] = db.execute("SELECT detail FROM audit_log WHERE actor_id=%s AND action='mcp.return_job'", (holder,)).fetchone()
    assert (sent["job_id"], sent["images"], sent["images_viewed"]) == (jobs[1].pk, 2, 0) and "problems" not in sent
    after = counted(keys[1], dataset_id=str(dataset))
    assert (after["open_images"], after["accepted_jobs"], after["accepted_images"]) == (0, 1, 2), after

    # list_rework shows the same rejected images the partner page counts, and who must act on them.
    from cvat.apps.dataset_hub.partner_statistics import engagement_image_statistics
    from cvat.apps.dataset_hub.partner_views import engagement_jobs
    from cvat.apps.engine.models import HubDatasetEngagement
    current = HubDatasetEngagement.objects.get(pk=engagement)
    page_stats = engagement_image_statistics(current, list(engagement_jobs(current)),
        database.working_state(dataset).generation, 4)[0]
    from cvat.apps.engine.models import HubPartnerGroup, HubPartnerMember
    group = HubPartnerGroup.objects.create(partner_id=partner["id"], name=f"Nhóm {uuid4().hex[:6]}")
    group.reviewers.add(HubPartnerMember.objects.get(partner_id=partner["id"], user=users[4]))
    Job.objects.filter(pk=jobs[1].pk).update(hub_group=group)
    rework = json.loads(tool(client, keys[1], "list_rework", {"dataset_id": str(dataset)})["content"][0]["text"])
    assert rework["rejected_images"] == page_stats.rejected == 2, (rework, page_stats)
    assert rework["by_waiting_for"] == {"reviewer": {"jobs": 1, "images": 2}}
    [entry] = rework["jobs"]
    assert entry["job_id"] == jobs[1].pk and entry["waiting_for"] == "reviewer" and entry["annotator"] == users[3].username
    assert entry["group"] == group.name and entry["waiting_people"] == [users[4].username]
    assert [(image["frame"], image["reason"], image["rejected_by"]) for image in entry["images"]] == [
        (2, "Nghiệm thu: Box misses the stamp; Wrong category", users[1].username), (3, "Nghiệm thu: Missing total", users[1].username)]
    assert entry["images"][1]["content_sha256"] == hashes[3] and entry["images"][1]["cvat_url"].endswith(f"/jobs/{jobs[1].pk}?frame=3")
    only_first = json.loads(tool(client, keys[1], "list_rework", {"dataset_id": str(dataset), "job_ids": [jobs[0].pk]})["content"][0]["text"])
    assert only_first["rejected_images"] == 0 and only_first["jobs"] == []
    stranger = tool(client, keys[2], "list_rework", {"dataset_id": str(uuid4())})
    assert stranger["isError"]
