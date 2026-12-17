"""Temporary MCP tokens and the MCP label-writing tools against the hubtest databases."""
import hashlib
import io
import json
import os
import secrets
from uuid import uuid4

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
import django
django.setup()

from django.contrib.auth import get_user_model
from fastapi.testclient import TestClient
from PIL import Image as PillowImage

from cvat.apps.engine.models import AttributeSpec, Data, Image, Job, Label, Segment, Task
from storage_api.app import app
from test_acceptance_desk_live import storage_context


def rpc(client, key, method, params=None):
    response = client.post("/v1/mcp", headers={"X-API-Key": key},
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})
    assert response.status_code == 200, response.text
    body = response.json()
    assert "error" not in body, body
    return body["result"]


def call(client, key, name, arguments):
    return rpc(client, key, "tools/call", {"name": name, "arguments": arguments})


def facts(result):
    assert not result["isError"], result
    return json.loads(result["content"][-1]["text"])


def failure(result):
    assert result["isError"], result
    return result["content"][0]["text"]


def test_mcp_tokens_and_label_writes():
    from django.conf import settings as django_settings
    assert django_settings.DATABASES["default"]["NAME"] == "partner_review_cvat_test"
    storage = storage_context()
    app.state.storage = storage
    database = storage.database
    keys = {role: f"dh_{secrets.token_urlsafe(24)}" for role in ("owner", "editor", "viewer", "outsider", "annotator")}
    users = {role: uuid4() for role in keys}
    accounts = {role: get_user_model().objects.create_user(username=f"mcp-tok-{role}-{uuid4().hex[:8]}")
                for role in ("owner", "editor", "viewer")}
    dataset, elsewhere = uuid4(), uuid4()
    with database.comparison_connection() as db:
        for role, key in keys.items():
            db.execute("""INSERT INTO users(user_id,display_name,api_key_hash,cvat_user_id,is_admin,is_annotator)
                VALUES(%s,%s,%s,%s,false,%s)""", (users[role], f"mcp-tok-{role}-{uuid4().hex[:8]}",
                hashlib.sha256(key.encode()).digest(), accounts[role].pk if role in accounts else None, role == "annotator"))
        for target in (dataset, elsewhere):
            db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'MCP token fixture',%s)",
                (target, str(target), users["owner"]))
        for role, target, access in (("editor", dataset, "editor"), ("annotator", dataset, "editor"),
                                     ("viewer", dataset, "viewer"), ("viewer", elsewhere, "editor")):
            db.execute("INSERT INTO dataset_members(dataset_id,user_id,role,added_by) VALUES(%s,%s,%s,%s)",
                (target, users[role], access, users["owner"]))

    from storage_api.ingest import run_batch
    from storage_api.models import CommitItem, IngestCommitRequest
    picture = PillowImage.new("RGB", (300, 200), (240, 240, 230))
    output = io.BytesIO()
    picture.save(output, format="PNG")
    landing = f"{storage.s3.raw_root}test/{uuid4().hex}.png"
    storage.s3.put_landing(landing, output.getvalue(), "image/png")
    report = run_batch(storage.s3, database, IngestCommitRequest(batch_id=uuid4().hex, dataset_id=dataset,
        source_system="test", items=[CommitItem(landing_key=landing, original_name="mcp-token-page.png")]), 1, 1000000)
    digest = report.items[0].content_sha256
    data = Data.objects.create(size=1, stop_frame=0, image_quality=100, chunk_size=1)
    Image.objects.create(data=data, path=f"{digest}.png", frame=0, width=300, height=200)
    task = Task.objects.create(name="MCP token fixture", owner=accounts["owner"], data=data, mode="annotation",
        media_type="image")
    job = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=0),
        type="annotation", stage="annotation", state="new", assignee=accounts["owner"])
    with database.comparison_connection() as db:
        db.execute("""INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready)
            VALUES(%s,%s,'object-detection','fixture','test',true)""", (task.pk, dataset))
        db.execute("INSERT INTO cvat_task_assets(task_id,content_sha256) VALUES(%s,%s)", (task.pk, bytes.fromhex(digest)))
    stamp = Label.objects.create(task=task, name="stamp", type="rectangle")
    AttributeSpec.objects.create(label=stamp, name="kind", mutable=False, input_type="select",
        default_value="round", values="round\nsquare")
    Label.objects.create(task=task, name="seal", type="polygon")

    client = TestClient(app)

    def tokens(role):
        return client.get("/v1/me/mcp-tokens", headers={"X-API-Key": keys[role]})

    def issue(role, label="laptop"):
        return client.post("/v1/me/mcp-tokens", headers={"X-API-Key": keys[role]}, json={"label": label})

    # Who may hold one: the dataset owner and editors, never outsiders or annotator accounts.
    listing = tokens("owner").json()
    assert listing["eligible"] and listing["lifetime_days"] == 7 and listing["tokens"] == []
    assert tokens("outsider").json()["eligible"] is False
    assert issue("outsider").status_code == 403
    assert issue("annotator").status_code in {401, 403}
    created = issue("owner")
    assert created.status_code == 201, created.text
    assert created.headers["cache-control"] == "no-store"
    body = created.json()
    token = body["token"]
    assert token.startswith("dhmcp_") and body["mcp_url"].endswith("/v1/mcp") and body["label"] == "laptop"
    assert [row["token_id"] for row in tokens("owner").json()["tokens"]] == [body["token_id"]]
    with database.comparison_connection() as db:
        stored = db.execute("SELECT token_hash FROM mcp_tokens WHERE token_id=%s", (body["token_id"],)).fetchone()[0]
    assert bytes(stored) != token.encode() and len(bytes(stored)) == 32

    # The token opens /v1/mcp only.
    assert rpc(client, token, "tools/list")["tools"]
    assert client.get(f"/v1/datasets/{dataset}", headers={"X-API-Key": token}).status_code == 403
    assert client.get("/v1/me/mcp-tokens", headers={"X-API-Key": token}).status_code == 403
    assert client.post("/v1/mcp", headers={"X-API-Key": "dhmcp_" + secrets.token_urlsafe(32)},
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 401

    # Reading a frame, then writing labels as the owner's CVAT account.
    frame = facts(call(client, token, "get_frame", {"job_id": job.pk, "frame": 0}))
    assert frame["shapes"] == [] and {row["name"] for row in frame["labels"]} == {"stamp", "seal"}
    kind = next(row for row in frame["labels"] if row["name"] == "stamp")["attributes"][0]
    assert kind["values"] == ["round", "square"] and kind["default"] == "round"
    image = call(client, token, "get_frame", {"job_id": job.pk, "frame": 0})["content"][0]
    assert image["type"] == "image" and image["mimeType"] == "image/jpeg"
    assert "not in job" in failure(call(client, token, "get_frame", {"job_id": job.pk, "frame": 5}))

    assert "Unknown label" in failure(call(client, token, "save_labels", {"job_id": job.pk, "frame": 0,
        "add": [{"label": "ghost", "points": [1, 1, 5, 5]}]}))
    assert "must be one of" in failure(call(client, token, "save_labels", {"job_id": job.pk, "frame": 0,
        "add": [{"label": "stamp", "points": [1, 1, 5, 5], "attributes": {"kind": "oval"}}]}))
    assert "x2 > x1" in failure(call(client, token, "save_labels", {"job_id": job.pk, "frame": 0,
        "add": [{"label": "stamp", "points": [9, 1, 5, 5]}]}))
    assert "Nothing to save" in failure(call(client, token, "save_labels", {"job_id": job.pk, "frame": 0}))

    saved = facts(call(client, token, "save_labels", {"job_id": job.pk, "frame": 0, "add": [
        {"label": "stamp", "points": [10, 20, 60, 70], "attributes": {"kind": "square"}},
        {"label": "seal", "type": "polygon", "points": [100, 100, 150, 100, 125, 140]}]}))["shapes"]
    assert [(row["label"], row["type"], row["source"]) for row in saved] == [
        ("stamp", "rectangle", "auto"), ("seal", "polygon", "auto")]
    assert saved[0]["attributes"] == {"kind": "square"} and saved[0]["points"] == [10, 20, 60, 70]
    first, second = saved[0]["id"], saved[1]["id"]

    updated = facts(call(client, token, "save_labels", {"job_id": job.pk, "frame": 0,
        "update": [{"id": first, "points": [12, 22, 64, 74], "attributes": {"kind": "round"}}],
        "delete": [second]}))["shapes"]
    assert [(row["id"], row["points"], row["attributes"]) for row in updated] == [
        (first, [12, 22, 64, 74], {"kind": "round"})]
    assert "not on frame" in failure(call(client, token, "save_labels", {"job_id": job.pk, "frame": 0,
        "delete": [second]}))
    with database.comparison_connection() as db:
        audits = db.execute("""SELECT detail FROM audit_log WHERE action='labels.saved_via_mcp' AND dataset_id=%s
            ORDER BY audit_id""", (dataset,)).fetchall()
    assert [(row[0]["added"], row[0]["updated"], row[0]["deleted"]) for row in audits] == [(2, 0, 0), (0, 1, 1)]

    # Tokens carry exactly the CVAT rights of their owner: a viewer of this dataset (an editor elsewhere) may read
    # the frame but CVAT refuses the save; an editor of this dataset may change it, as in the CVAT editor.
    viewer_token = issue("viewer").json()["token"]
    assert facts(call(client, viewer_token, "get_frame", {"job_id": job.pk, "frame": 0, "view": False}))["shapes"]
    refused = failure(call(client, viewer_token, "save_labels", {"job_id": job.pk, "frame": 0, "delete": [first]}))
    assert "CVAT refused" in refused and "403" in refused
    assert len(facts(call(client, token, "get_frame", {"job_id": job.pk, "frame": 0, "view": False}))["shapes"]) == 1
    editor_token = issue("editor").json()["token"]
    edited = facts(call(client, editor_token, "save_labels", {"job_id": job.pk, "frame": 0,
        "update": [{"id": first, "label": "stamp", "attributes": {"kind": "square"}}]}))["shapes"]
    assert edited[0]["attributes"] == {"kind": "square"} and edited[0]["points"] == [12, 22, 64, 74]

    # At most five live tokens; expired and revoked ones stop working at once.
    for index in range(4):
        assert issue("owner", f"extra {index}").status_code == 201
    assert issue("owner").status_code == 409
    revoked = client.delete(f"/v1/me/mcp-tokens/{body['token_id']}", headers={"X-API-Key": keys["owner"]})
    assert revoked.status_code == 204
    assert client.post("/v1/mcp", headers={"X-API-Key": token},
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 401
    assert client.delete(f"/v1/me/mcp-tokens/{body['token_id']}", headers={"X-API-Key": keys["owner"]}).status_code == 404
    fresh = issue("owner").json()
    with database.comparison_connection() as db:
        db.execute("UPDATE mcp_tokens SET expires_at=clock_timestamp() - interval '1 second' WHERE token_id=%s",
            (fresh["token_id"],))
    assert client.post("/v1/mcp", headers={"X-API-Key": fresh["token"]},
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 401
    other = issue("editor").json()
    assert client.delete(f"/v1/me/mcp-tokens/{other['token_id']}", headers={"X-API-Key": keys["owner"]}).status_code == 404

    # Losing edit rights ends the token too.
    with database.comparison_connection() as db:
        db.execute("DELETE FROM dataset_members WHERE dataset_id=%s AND user_id=%s", (dataset, users["editor"]))
    assert client.post("/v1/mcp", headers={"X-API-Key": other["token"]},
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"}).status_code == 401
