"""Dataset editors in the acceptance pool: who may join, what the desk lets them do, CVAT and MCP decisions, revocation."""
import hashlib
import io
import json
import secrets
from uuid import uuid4

from test_acceptance_desk_live import storage_context  # sets up Django first

from django.contrib.auth import get_user_model
from fastapi.testclient import TestClient
from PIL import Image as PillowImage
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from cvat.apps.dataset_hub import acceptance_desk as views
from cvat.apps.dataset_hub.frame_review_views import frame_review
from cvat.apps.dataset_hub.progress_views import progress
from cvat.apps.dataset_hub.partner_views import engagements, manage_engagement, partners
from cvat.apps.engine.models import (
    Data,
    HubAcceptanceAssignment,
    HubFrameReview,
    HubWorkNotification,
    Image,
    Job,
    Label,
    Segment,
    Task,
)
from storage_api.app import app


def test_dataset_editor_in_acceptance_pool(monkeypatch):
    storage = storage_context()
    app.state.storage = storage
    database = storage.database
    # 0 superuser, 1 Hub admin, 2 dataset editor, 3 annotator, 4 partner reviewer, 5 dataset viewer, 6 editor elsewhere.
    roles = ["super", "admin", "editor", "annotator", "annotator", "viewer", "other"]
    users = [get_user_model().objects.create_user(username=f"acc-ed-{role}-{uuid4().hex[:8]}",
        is_superuser=role == "super", is_staff=role == "super") for role in roles]
    editor_key = f"dh_{secrets.token_urlsafe(24)}"
    dataset, elsewhere = uuid4(), uuid4()
    hub_ids = {}
    with database.comparison_connection() as db:
        for index, (user, role) in enumerate(zip(users, roles)):
            hub_ids[index] = uuid4()
            db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,%s,%s,%s)",
                (hub_ids[index], user.username, user.pk, role in {"super", "admin"}, role == "annotator",
                 hashlib.sha256(editor_key.encode()).digest() if role == "editor" else None))
        for target in (dataset, elsewhere):
            db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Editors fixture',%s)",
                (target, str(target), hub_ids[0]))
        for index, target, role in ((2, dataset, "editor"), (5, dataset, "viewer"), (6, elsewhere, "editor")):
            db.execute("INSERT INTO dataset_members(dataset_id,user_id,role,added_by) VALUES(%s,%s,%s,%s)",
                (target, hub_ids[index], role, hub_ids[0]))
    from storage_api.ingest import run_batch
    from storage_api.models import CommitItem, IngestCommitRequest
    items = []
    for page in range(6):
        output = io.BytesIO()
        PillowImage.new("RGB", (40, 30), (page * 40, 60, 160)).save(output, format="PNG")
        key = f"{storage.s3.raw_root}test/{uuid4().hex}.png"
        storage.s3.put_landing(key, output.getvalue(), "image/png")
        items.append(CommitItem(landing_key=key, original_name=f"editor-{page}.png"))
    report = run_batch(storage.s3, database, IngestCommitRequest(batch_id=uuid4().hex, dataset_id=dataset,
        source_system="test", items=items), 1, 1000000)
    hashes = [item.content_sha256 for item in report.items]
    data = Data.objects.create(size=6, stop_frame=5, image_quality=100, chunk_size=2)
    Image.objects.bulk_create([Image(data=data, path=f"{digest}.png", frame=i, width=40, height=30) for i, digest in enumerate(hashes)])
    task = Task.objects.create(name="Editors fixture", owner=users[0], data=data, mode="annotation", media_type="image")
    jobs = [Job.objects.create(segment=Segment.objects.create(task=task, start_frame=2 * i, stop_frame=2 * i + 1),
        type="annotation", stage="annotation", state="new") for i in range(3)]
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
        assert response.status_code == status, (view.__name__, actor, response.status_code, response.data)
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
    desk = lambda actor, status=200: call(views.acceptance, actor, "get", {}, status, engagement_id=engagement)

    # Candidates: administrators plus this dataset's editors; not viewers, not editors of other datasets.
    offered = {row["id"]: row["role"] for row in desk(1)["candidates"]}
    assert offered[users[2].pk] == "editor" and offered[users[1].pk] == "admin"
    assert users[5].pk not in offered and users[6].pk not in offered and users[3].pk not in offered
    call(views.acceptance, 1, "put", {"reviewers": [users[1].pk, users[5].pk], "auto_assign": False}, 400, engagement_id=engagement)
    desk(2, 403)
    assert call(views.my_desks, 2, "get", {}, 200)["items"] == []
    state = call(views.acceptance, 1, "put", {"reviewers": [users[1].pk, users[2].pk], "auto_assign": False}, 200, engagement_id=engagement)
    assert state["can_manage"] is True

    # The editor works the desk but does not manage it.
    mine = desk(2)
    assert mine["can_manage"] is False
    assert [row["id"] for row in call(views.my_desks, 2, "get", {}, 200)["items"]] == [engagement]
    assert engagement in [row["id"] for row in call(views.my_desks, 1, "get", {}, 200)["items"]]
    desk(5, 403)
    call(views.acceptance, 2, "put", {"reviewers": [users[2].pk], "auto_assign": False}, 403, engagement_id=engagement)
    call(views.distribute, 2, "post", {"mode": "equal"}, 403, engagement_id=engagement)

    for job in jobs:
        call(manage_engagement, 0, "post", {"job_id": job.pk, "user_id": users[3].pk}, 200, engagement_id=engagement)
        shape = {"type": "rectangle", "frame": job.segment.start_frame, "label_id": label.pk, "points": [1, 1, 9, 9],
            "occluded": False, "outside": False, "z_order": 0, "rotation": 0, "group": 0, "attributes": []}
        assert as_user(3).patch(f"/api/jobs/{job.pk}/annotations?action=create",
            {"version": 0, "tags": [], "shapes": [shape], "tracks": []}, format="json").status_code == 200
        assert as_user(3).patch(f"/api/jobs/{job.pk}", {"stage": "validation", "state": "new"}, format="json").status_code == 200
        for frame in (job.segment.start_frame, job.segment.stop_frame):
            review = call(frame_review, 4, "get", {}, 200, job_id=job.pk, frame=frame)
            call(frame_review, 4, "post", {"revision": review["revision"], "action": "accepted", "reason": ""}, 200, job_id=job.pk, frame=frame)
        assert as_user(4).patch(f"/api/jobs/{job.pk}", {"stage": "acceptance", "state": "new"}, format="json").status_code == 200
    call(views.distribute, 1, "post", {"mode": "counts", "counts": [{"user_id": users[2].pk, "jobs": 2},
        {"user_id": users[1].pk, "jobs": 1}]}, 200, engagement_id=engagement)
    holder = dict(HubAcceptanceAssignment.objects.filter(job__in=jobs).values_list("job_id", "reviewer_id"))
    editor_jobs = [job for job in jobs if holder[job.pk] == users[2].pk]
    admin_job = next(job for job in jobs if holder[job.pk] == users[1].pk)

    # Guide email: administrators only, pool members only, everyone addressed, one personal message each.
    state = desk(1)
    assert {row["id"]: row["role"] for row in state["reviewers"]} == {users[1].pk: "admin", users[2].pk: "editor"}
    assert not any(row["has_email"] for row in state["reviewers"])
    guide = lambda actor, body, status: call(views.send_guide, actor, "post", body, status, engagement_id=engagement)
    guide(2, {"recipient_ids": [users[2].pk]}, 403)
    guide(1, {"recipient_ids": [users[5].pk]}, 400)
    preview = guide(1, {"recipient_ids": [users[2].pk, users[1].pk], "preview": True}, 200)
    assert preview["subject"] == "[Dataset Hub] Hướng dẫn nghiệm thu Editors fixture"
    assert f"/acceptance?engagement={engagement}" in preview["html"] and "/v1/mcp" in preview["html"]
    assert f"Review job {editor_jobs[0].pk}" in preview["html"] and "X-API-Key: &lt;token MCP của bạn&gt;" in preview["html"] and "--scope user" in preview["html"]
    assert len(preview["missing_email"]) == 2
    assert "Chưa có email" in str(guide(1, {"recipient_ids": [users[2].pk]}, 400))
    for index in (1, 2):
        users[index].email = f"{users[index].username}@example.test"
        users[index].save(update_fields=["email"])
    monkeypatch.delenv("SMTP_HOST", raising=False)
    assert "SMTP_HOST" in str(guide(1, {"recipient_ids": [users[2].pk]}, 400))
    from django.core import mail
    from django.core.mail import get_connection
    monkeypatch.setenv("MAIL_FROM", "hub@datahub.example.test")
    monkeypatch.setattr("cvat.apps.dataset_hub.daily_report.mail_connection",
        lambda: get_connection("django.core.mail.backends.locmem.EmailBackend"))
    mail.outbox = []
    sent = guide(1, {"recipient_ids": [users[2].pk, users[1].pk]}, 200)
    assert [row["id"] for row in sent["sent"]] == [users[2].pk, users[1].pk] and sent["failed"] == []
    assert [message.to for message in mail.outbox] == [[users[2].email], [users[1].email]]
    editor_mail = mail.outbox[0]
    assert editor_mail.from_email == "hub@datahub.example.test"
    assert f"đang giữ {len(editor_jobs)} job" in editor_mail.body and f"Review job {editor_jobs[0].pk}" in editor_mail.body
    assert f"Review job {admin_job.pk}" in mail.outbox[1].body
    assert "dh_" not in editor_mail.body and editor_mail.alternatives[0][1] == "text/html"
    assert desk(1)["reviewers"][0]["has_email"] is True

    # The review panel of the job page opens for the pool: deciding is offered only on an open job they hold.
    def panel(actor, job, status=200):
        at = {"job_id": job.pk, "frame": job.segment.start_frame}
        shown = call(frame_review, actor, "get", {}, status, **at)
        call(progress, actor, "get", {}, status, **at)
        assert status != 200 or shown["partner"] is True
        return (shown["can_review"], shown["can_accept"]) if status == 200 else None
    assert panel(2, editor_jobs[1]) == (False, True)
    assert panel(2, admin_job) == (False, False)
    panel(5, editor_jobs[1], 403)
    panel(6, editor_jobs[1], 403)
    review = call(frame_review, 2, "get", {}, 200, job_id=editor_jobs[1].pk, frame=editor_jobs[1].segment.start_frame)
    call(frame_review, 2, "post", {"revision": review["revision"], "action": "reject_all", "reason": "x"}, 403,
        job_id=editor_jobs[1].pk, frame=editor_jobs[1].segment.start_frame)

    # The editor fixes labels of an acceptance job they hold, as an administrator would; the job stays at acceptance.
    def save_shape(actor, job):
        job.refresh_from_db()
        shape = {"type": "rectangle", "frame": job.segment.start_frame, "label_id": label.pk, "points": [2, 2, 12, 12],
            "occluded": False, "outside": False, "z_order": 0, "rotation": 0, "group": 0, "attributes": []}
        return as_user(actor).patch(f"/api/jobs/{job.pk}/annotations?action=create",
            {"version": 0, "tags": [], "shapes": [shape], "tracks": []}, format="json",
            HTTP_X_HUB_ASSIGNMENT=str(job.hub_assignment_revision or ""))
    fixed = save_shape(2, editor_jobs[1])
    assert fixed.status_code == 200, fixed.content
    editor_jobs[1].refresh_from_db()
    assert (editor_jobs[1].stage, editor_jobs[1].state) == ("acceptance", "new")
    refused = save_shape(2, admin_job)
    assert refused.status_code == 403 and "locked for this review stage" in str(refused.content), refused.content

    # The editor may not touch the administrator's job, in CVAT or on the desk.
    assert as_user(2).patch(f"/api/jobs/{admin_job.pk}", {"state": "completed"}, format="json").status_code == 403
    call(views.transfer, 2, "post", {"job_ids": [admin_job.pk], "user_id": users[2].pk}, 403, engagement_id=engagement)

    # Sample-based acceptance on the desk.
    sample = call(views.create_sample, 2, "post", {"percent": 100, "minimum": 1, "job_ids": [editor_jobs[0].pk]}, 200,
        engagement_id=engagement)["sample"]
    for item in sample["items"]:
        call(views.sample, 2, "patch", {"item": item["index"], "verdict": "passed", "note": ""}, 200,
            engagement_id=engagement, sample_id=sample["id"])
    results = call(views.accept_sample, 2, "post", {"job_ids": [editor_jobs[0].pk]}, 200,
        engagement_id=engagement, sample_id=sample["id"])["results"]
    assert results == [{"job": editor_jobs[0].pk, "ok": True, "error": None}], results
    editor_jobs[0].refresh_from_db()
    assert (editor_jobs[0].stage, editor_jobs[0].state) == ("acceptance", "completed")
    assert save_shape(2, editor_jobs[0]).status_code == 403  # accepted: no longer the holder's to change
    assert panel(2, editor_jobs[0]) == (False, False)

    # Return through MCP with the editor's own API key.
    client = TestClient(app)

    def tool(name, arguments):
        response = client.post("/v1/mcp", headers={"X-API-Key": editor_key}, json={"jsonrpc": "2.0", "id": 1,
            "method": "tools/call", "params": {"name": name, "arguments": arguments}})
        assert response.status_code == 200, response.text
        return response.json()["result"]
    foreign = tool("accept_job", {"job_id": admin_job.pk, "labels_version": "0" * 32})
    assert foreign["isError"] and "another administrator" in foreign["content"][0]["text"], foreign
    # Reporting in CVAT: issues are notes while the holder decides, so they can still fix labels and note more errors.
    frame = editor_jobs[1].segment.start_frame

    def report(actor, job, number, status):
        response = as_user(actor).post("/api/issues", {"job": job.pk, "frame": number, "position": [0, 0, 5, 5],
            "message": f"Wrong text on {number}"}, format="json")
        assert response.status_code == status, (status, response.status_code, response.content)
        return response.json().get("id") if status == 201 else None
    report(2, admin_job, admin_job.segment.start_frame, 403)
    report(5, editor_jobs[1], frame, 403)
    reviewed = lambda: list(HubWorkNotification.objects.filter(job=editor_jobs[1], recipient=users[4],
        issue__isnull=False).order_by("pk").values_list("kind", "issue_id", "message"))
    told_annotator = lambda: HubWorkNotification.objects.filter(job=editor_jobs[1], recipient=users[3], issue__isnull=False).exists()
    noted = report(2, editor_jobs[1], frame, 201)
    editor_jobs[1].refresh_from_db()
    assert (editor_jobs[1].stage, editor_jobs[1].state) == ("acceptance", "new")
    assert reviewed() == [] and not told_annotator()
    finish = lambda status: as_user(2).patch(f"/api/jobs/{editor_jobs[1].pk}", {"state": "completed"}, format="json").status_code == status
    assert finish(409), "an open issue blocks acceptance"
    fixed = save_shape(2, editor_jobs[1])
    assert fixed.status_code == 200, fixed.content
    assert as_user(2).patch(f"/api/issues/{noted}", {"resolved": True}, format="json").status_code == 200
    editor_jobs[1].refresh_from_db()
    assert (editor_jobs[1].stage, editor_jobs[1].state) == ("acceptance", "new")
    assert HubFrameReview.objects.filter(job=editor_jobs[1], decision="accepted").count() == 2, "approvals survive the note"
    issues = [report(2, editor_jobs[1], number, 201) for number in (frame, editor_jobs[1].segment.stop_frame)]
    assert as_user(2).patch(f"/api/jobs/{editor_jobs[1].pk}", {"stage": "validation", "state": "new"}, format="json").status_code == 200
    editor_jobs[1].refresh_from_db()
    assert (editor_jobs[1].stage, editor_jobs[1].state) == ("validation", "new")
    assert reviewed() == [("issue_opened", issues[0], f"Wrong text on {frame}"),
        ("issue_opened", issues[1], f"Wrong text on {editor_jobs[1].segment.stop_frame}")]
    assert save_shape(2, editor_jobs[1]).status_code == 403
    issues.append(report(2, editor_jobs[1], frame, 201))  # after returning the job its holder may still add errors
    comment = as_user(2).post("/api/comments", {"issue": issues[0], "message": "See the last column"}, format="json")
    assert comment.status_code == 201, comment.content
    for issue in issues:
        response = as_user(2).patch(f"/api/issues/{issue}", {"resolved": True}, format="json")
        assert response.status_code == 200, response.content
    for again in (frame, editor_jobs[1].segment.stop_frame):
        review = call(frame_review, 4, "get", {}, 200, job_id=editor_jobs[1].pk, frame=again)
        call(frame_review, 4, "post", {"revision": review["revision"], "action": "accepted", "reason": ""}, 200,
            job_id=editor_jobs[1].pk, frame=again)
    assert as_user(4).patch(f"/api/jobs/{editor_jobs[1].pk}", {"stage": "acceptance", "state": "new"}, format="json").status_code == 200

    returned = tool("return_job", {"job_id": editor_jobs[1].pk, "problems": [{"frame": frame, "note": "Box too loose"}]})
    assert not returned["isError"], returned
    editor_jobs[1].refresh_from_db()
    assert (editor_jobs[1].stage, editor_jobs[1].state) == ("validation", "new")

    # While the partner relabels, the acceptance holder no longer adds issues.
    Job.objects.filter(pk=editor_jobs[1].pk).update(stage="annotation", state="rejected")
    report(2, editor_jobs[1], frame, 403)
    Job.objects.filter(pk=editor_jobs[1].pk).update(stage="validation", state="new")

    # The job comes back to acceptance; the editor accepts it straight from CVAT.
    for again in (frame, editor_jobs[1].segment.stop_frame):
        review = call(frame_review, 4, "get", {}, 200, job_id=editor_jobs[1].pk, frame=again)
        call(frame_review, 4, "post", {"revision": review["revision"], "action": "accepted", "reason": ""}, 200,
            job_id=editor_jobs[1].pk, frame=again)
    assert as_user(4).patch(f"/api/jobs/{editor_jobs[1].pk}", {"stage": "acceptance", "state": "new"}, format="json").status_code == 200
    assert HubAcceptanceAssignment.objects.get(job=editor_jobs[1]).reviewer_id == users[2].pk
    response = as_user(2).patch(f"/api/jobs/{editor_jobs[1].pk}", {"state": "completed"}, format="json")
    assert response.status_code == 200, response.content
    detail = json.loads(tool("get_job", {"job_id": editor_jobs[1].pk})["content"][0]["text"])
    assert detail["state"] == "completed"

    # Withdrawing the dataset grant removes the editor from the pool at once.
    with database.comparison_connection() as db:
        db.execute("DELETE FROM dataset_members WHERE dataset_id=%s AND user_id=%s", (dataset, hub_ids[2]))
    desk(2, 403)
    panel(2, admin_job, 403)
    assert call(views.my_desks, 2, "get", {}, 200)["items"] == []
    assert users[2].pk not in [row["id"] for row in desk(1)["reviewers"]]
    revoked = tool("accept_job", {"job_id": admin_job.pk, "labels_version": "0" * 32})
    assert revoked["isError"]
