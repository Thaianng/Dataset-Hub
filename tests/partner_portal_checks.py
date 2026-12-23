"""Real CVAT/metadata checks for tenant isolation, account creation and durable queues."""

import os
import secrets
from threading import Thread
from uuid import uuid4
from wsgiref.simple_server import make_server
from django.core.wsgi import get_wsgi_application
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.authtoken.models import Token
from browser_session import BROWSER
from rest_framework.test import APIClient
from cvat.apps.engine.models import (
    HubDatasetEngagement, HubEngagementQuota, HubFrameProgress, HubFrameReview, HubFrameReviewEvent,
    HubAuditEvent, HubPartnerMember, Task, Job, Segment, Data, Label, Issue, Comment,
)
from cvat.apps.dataset_hub.partner_views import engagement_summary
from partner_release_checks import QuietRequests


def verify_portal(storage, admin, former_reviewer, closed_task):
    assert "partner_review_metadata_test" in storage.settings.database_url
    clients = [APIClient() for _ in range(4)]
    root, first, second, annotator = clients
    root.force_authenticate(user=admin)
    stale = APIClient()
    stale.force_authenticate(user=former_reviewer)
    assert stale.get(f"/api/tasks/{closed_task.pk}").status_code == 403
    token = Token.objects.get_or_create(user=admin)[0].key
    server = make_server("127.0.0.1", 0, get_wsgi_application(), handler_class=QuietRequests)
    os.environ["CVAT_URL"] = f"http://127.0.0.1:{server.server_port}"
    os.environ["CVAT_ACCESS_TOKEN"] = token
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        accounts = []
        for client in (first, second):
            name = "portal-" + uuid4().hex
            account = {"display_name": name, "username": name, "password": secrets.token_urlsafe(36) + "!9", "email": ""}
            result = root.post("/api/dataset-hub/v1/partners/create-account", {"name": name, "account": account}, format="json")
            assert result.status_code == 201, result.content
            native = get_user_model().objects.get(pk=result.data["members"][0]["id"])
            assert not native.is_staff and not native.is_superuser
            assert storage.database.resolve_cvat_user(native.pk).is_admin is False
            client.force_authenticate(user=native)
            assert client.get("/api/users/self").data["partner"]["role"] == "administrator"
            assert client.get("/api/dataset-hub/v1/partner-portal/team").data["members"][0]["id"] == native.pk
            accounts.append((result.data["id"], native))
        name = "member-" + uuid4().hex
        body = {"display_name": name, "username": name, "password": secrets.token_urlsafe(36) + "!9", "email": "", "reviewer": False,
            "is_admin": True, "administrator": True, "partner_id": accounts[1][0]}
        result = first.post("/api/dataset-hub/v1/partner-portal/team", body, format="json")
        assert result.status_code == 200, result.content
        member = next(person for person in result.data["members"] if person["name"] == name)
        assert not member["administrator"] and not member["reviewer"]
        native = get_user_model().objects.get(pk=member["id"])
        assert not native.is_superuser and not native.is_staff
        annotator.force_authenticate(user=native)
        assert annotator.get("/api/dataset-hub/v1/partner-portal/team").data["members"] == []
        assert annotator.post("/api/dataset-hub/v1/partner-portal/team", body, format="json").status_code == 403
        assert first.post("/api/dataset-hub/v1/partners/create-account", {}, format="json").status_code == 403
        assert name not in [entry["name"] for entry in second.get("/api/dataset-hub/v1/partner-portal/team").data["members"]]
        dataset = uuid4()
        with storage.database.comparison_connection() as db:
            db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Portal fixture',%s)",
                (dataset, str(dataset), storage.database.resolve_cvat_user(admin.pk).user_id))
        result = root.post("/api/dataset-hub/v1/engagements", {"dataset_id": str(dataset), "partner_id": accounts[0][0], "max_active_jobs": 2, "max_rejections": 2}, format="json")
        assert result.status_code == 200, result.content
        engagement = next(item for item in result.data["items"] if item["dataset_id"] == str(dataset))
        url = f'/api/dataset-hub/v1/engagements/{engagement["id"]}'
        options = first.get(url + "/label-options")
        assert options.status_code == 200, options.content
        assert options.data["configured_labels"] == [] and not options.data["has_annotation_sources"]
        assert options.data["builtin_labels"]["key-information-extraction"] == [] and options.data["kie_fields"] == []
        assert options.data["builtin_labels"]["visual-question-answering"] == ["QA"]
        assert second.get(url + "/label-options").status_code == 403
        assert annotator.get(url + "/label-options").status_code == 403
        missing = first.post(url + "/provision", {"task": "object-detection", "labels": [], "target_jobs": 2}, format="json")
        assert missing.status_code == 400 and "labels" in missing.data, missing.content
        with storage.database.comparison_connection() as db:
            assert db.execute("SELECT 1 FROM cvat_provision_runs WHERE dataset_id=%s", (dataset,)).fetchone() is None
        plan = {"task": "object-detection", "labels": ["paragraph"], "target_jobs": 2}
        assert second.post(url + "/provision", plan, format="json").status_code == 403
        assert annotator.post(url + "/provision", plan, format="json").status_code == 403
        result = first.post(url + "/provision", plan, format="json")
        assert result.status_code == 202, result.content
        assert first.post(url + "/provision", plan, format="json").status_code == 409
        with storage.database.comparison_connection() as db:
            stored = db.execute("SELECT configuration FROM cvat_provision_runs WHERE dataset_id=%s", (dataset,)).fetchone()[0]
        assert stored["engagement_id"] == engagement["id"] and stored["target_jobs"] == 2
        from partner_provision_checks import verify_provision
        verify_provision(storage, dataset, first, engagement["id"], native.pk)
        task = Task.objects.create(name="Portal boundary", owner=admin, data=Data.objects.create(size=1, stop_frame=0), mode="annotation", media_type="image")
        job = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=0), type="annotation", assignee=native)
        with storage.database.comparison_connection() as db:
            db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','portal','test',true)", (task.pk, dataset))
        assert first.get(f"/api/jobs/{job.pk}").status_code == 200
        prepared = first.post(f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/objects", {}, format="json")
        assert prepared.status_code == 200, prepared.content
        assert annotator.get(f"/api/jobs/{job.pk}").status_code == 200
        assert second.get(f"/api/jobs/{job.pk}").status_code == 403
        assert second.get(f"/api/tasks/{task.pk}").status_code == 403
        assert job.pk not in [row["id"] for row in second.get("/api/jobs").data["results"]]
        # An old assignee does not retain access when the dataset moves to another partner.
        HubDatasetEngagement.objects.filter(pk=engagement["id"]).update(partner_id=accounts[1][0])
        assert annotator.get(f"/api/jobs/{job.pk}").status_code == 403
        assert annotator.post(f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/objects", {}, format="json").status_code == 403
        assert annotator.get(f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/frames/0/review").status_code == 403
        closed = HubDatasetEngagement.objects.get(pk=engagement["id"])
        closed.summary = {**engagement_summary(closed), "closed": True}
        closed.closed_at = timezone.now()
        closed.save(update_fields=["summary", "closed_at"])
        with storage.database.comparison_connection() as db:
            db.execute("UPDATE cvat_provision_runs SET state='queued' WHERE dataset_id=%s", (dataset,))
        from partner_provision_checks import settle
        status, error = settle(storage, dataset)
        assert status == "failed" and "engagement ended" in error, (status, error)
        removal = f"/api/dataset-hub/v1/partner-portal/team/{native.pk}"
        assert first.delete(f"/api/dataset-hub/v1/partner-portal/team/{accounts[0][1].pk}").status_code == 409
        assert second.delete(removal).status_code == 404
        assert annotator.delete(removal).status_code == 403
        closed.partner_id = accounts[0][0]
        closed.closed_at = None
        closed.summary = None
        closed.save(update_fields=["partner_id", "closed_at", "summary"])

        reviewer_name = "removable-reviewer-" + uuid4().hex
        reviewer_password = secrets.token_urlsafe(36) + "!9"
        created = first.post("/api/dataset-hub/v1/partner-portal/team", {"display_name": reviewer_name,
            "username": reviewer_name, "password": reviewer_password, "email": "", "reviewer": True}, format="json")
        assert created.status_code == 200, created.content
        reviewer_id = next(row["id"] for row in created.data["members"] if row["name"] == reviewer_name)
        reviewer_user = get_user_model().objects.get(pk=reviewer_id)
        reviewer_client = APIClient()
        reviewer_client.force_authenticate(user=reviewer_user)
        assert reviewer_client.delete(removal).status_code == 403
        token_client = APIClient()
        token_client.credentials(HTTP_AUTHORIZATION="Token " + Token.objects.create(user=reviewer_user).key)
        session_client = APIClient(HTTP_USER_AGENT=BROWSER)
        assert session_client.login(username=reviewer_name, password=reviewer_password)
        assert token_client.get("/api/users/self").status_code == 403, "partner accounts work in a browser, never with a token"
        assert session_client.get("/api/users/self").status_code == 200
        from hashlib import sha256
        key_hash = sha256(secrets.token_bytes(32)).digest()
        with storage.database.comparison_connection() as db:
            db.execute("UPDATE users SET api_key_hash=%s WHERE cvat_user_id=%s", (key_hash, reviewer_id))
        assert storage.database.resolve_api_key(key_hash) is not None

        active_job = Job.objects.filter(assignee=native).exclude(pk=job.pk).select_related("segment__task").get()
        label = Label.objects.get(project_id=active_job.segment.task.project_id, name="paragraph")
        shapes = [{"type": "rectangle", "frame": frame, "label_id": label.pk, "points": [0, 0, 10, 10],
            "occluded": False, "outside": False, "z_order": 0, "rotation": 0, "group": 0, "attributes": []}
            for frame in range(2)]
        saved = annotator.patch(f"/api/jobs/{active_job.pk}/annotations?action=create",
            {"version": 0, "tags": [], "shapes": shapes, "tracks": []}, format="json")
        assert saved.status_code == 200, saved.content
        submitted = annotator.patch(f"/api/jobs/{active_job.pk}", {"stage": "validation", "state": "new"}, format="json")
        assert submitted.status_code == 200, submitted.content
        issue = reviewer_client.post("/api/issues", {"job": active_job.pk, "frame": 1,
            "position": [1, 1, 20, 20], "message": "Correct this box"}, format="json")
        assert issue.status_code == 201, issue.content
        issue_id = issue.data["id"]
        comment = annotator.post("/api/comments", {"issue": issue_id, "message": "Please explain this field"}, format="json")
        assert comment.status_code == 201, comment.content
        for frame, action in [(0, "accepted"), (1, "rejected")]:
            path = f"/api/dataset-hub/v1/cvat/jobs/{active_job.pk}/frames/{frame}/review"
            state = reviewer_client.get(path)
            decided = reviewer_client.post(path, {"revision": state.data["revision"], "action": action}, format="json")
            assert decided.status_code == 200, decided.content
        HubEngagementQuota.objects.create(engagement=closed, user_id=reviewer_id, max_active_jobs=2, max_rejections=2)
        before_annotations = root.get(f"/api/jobs/{active_job.pk}/annotations").data
        before_decisions = list(HubFrameReview.objects.filter(job=active_job).order_by("id").values())
        before_events = list(HubFrameReviewEvent.objects.filter(job=active_job).order_by("id").values())
        before_progress = list(HubFrameProgress.objects.filter(job=active_job).order_by("id").values())
        before_issues = list(Issue.objects.filter(job=active_job).values("id", "frame", "position", "resolved"))
        before_comments = list(Comment.objects.filter(issue__job=active_job).order_by("id").values("id", "issue_id", "message"))
        reviewer_removal = f"/api/dataset-hub/v1/partner-portal/team/{reviewer_id}"
        assert first.delete(reviewer_removal).status_code == 204
        assert first.delete(reviewer_removal).status_code == 404
        assert not get_user_model().objects.filter(pk=reviewer_id).exists()
        assert not HubPartnerMember.objects.filter(user_id=reviewer_id).exists()
        assert not HubEngagementQuota.objects.filter(user_id=reviewer_id).exists()
        assert storage.database.resolve_api_key(key_hash) is None
        assert storage.database.resolve_cvat_user(reviewer_id) is None
        assert token_client.get("/api/users/self").status_code == 401
        assert session_client.get("/api/users/self").status_code == 401
        people = first.get("/api/dataset-hub/v1/partner-portal/team").data["members"]
        assert reviewer_id not in [row["id"] for row in people]
        with storage.database.comparison_connection() as db:
            profile = db.execute("SELECT display_name,keycloak_subject,api_key_hash FROM users WHERE cvat_user_id=%s",
                (reviewer_id,)).fetchone()
            assert profile[0].startswith("deleted-account:") and profile[1:] == (None, None)

        reset = f"/api/dataset-hub/v1/partner-portal/team/{native.pk}/password"
        fresh = {"password": secrets.token_urlsafe(18) + "!9"}
        old_session = APIClient(HTTP_USER_AGENT=BROWSER)
        assert old_session.login(username=name, password=body["password"])
        assert annotator.post(reset, fresh, format="json").status_code == 403
        assert second.post(reset, fresh, format="json").status_code == 404
        own = f"/api/dataset-hub/v1/partner-portal/team/{accounts[0][1].pk}/password"
        assert first.post(own, fresh, format="json").status_code == 403
        assert first.post(reset, {"password": "short"}, format="json").status_code == 400
        assert APIClient().login(username=name, password=body["password"])
        result = first.post(reset, fresh, format="json")
        assert result.status_code == 204, result.content
        assert not APIClient().login(username=name, password=body["password"])
        assert APIClient().login(username=name, password=fresh["password"])
        assert old_session.get("/api/users/self").status_code == 401
        event = HubAuditEvent.objects.get(action="partner.member_password_reset", subject_id=native.pk)
        assert (event.partner_id, event.target) == (accounts[0][0], name), event
        assert fresh["password"] not in str(event.detail)
        body["password"] = fresh["password"]

        native_id = native.pk
        historical = list(Job.objects.filter(assignee=native).order_by("pk").values_list("pk", "stage", "state"))
        anno_token = APIClient()
        anno_token.credentials(HTTP_AUTHORIZATION="Token " + Token.objects.create(user=native).key)
        anno_session = APIClient(HTTP_USER_AGENT=BROWSER)
        assert anno_session.login(username=name, password=body["password"])
        actor_id = storage.database.resolve_cvat_user(native_id).user_id
        storage.database.record_audit(actor_id, "test.partner_work", dataset, {})
        assert first.delete(removal).status_code == 204
        assert not get_user_model().objects.filter(pk=native_id).exists()
        assert storage.database.resolve_cvat_user(native_id) is None
        assert anno_token.get("/api/users/self").status_code == 401
        assert anno_session.get("/api/users/self").status_code == 401
        remaining = Job.objects.filter(pk__in=[row[0] for row in historical]).order_by("pk")
        assert list(remaining.values_list("pk", "stage", "state")) == historical
        assert all(row.assignee_id is None for row in remaining)
        assert root.get(f"/api/jobs/{active_job.pk}/annotations").data == before_annotations
        assert list(HubFrameReview.objects.filter(job=active_job).order_by("id").values()) == before_decisions
        assert list(HubFrameReviewEvent.objects.filter(job=active_job).order_by("id").values()) == before_events
        assert list(HubFrameProgress.objects.filter(job=active_job).order_by("id").values()) == before_progress
        assert list(Issue.objects.filter(job=active_job).values("id", "frame", "position", "resolved")) == before_issues
        assert list(Comment.objects.filter(issue__job=active_job).order_by("id").values("id", "issue_id", "message")) == before_comments
        assert all(row.owner_id is None for row in Comment.objects.filter(issue__job=active_job))
        assert Issue.objects.get(pk=issue_id).owner_id is None
        reassigned = first.post(url, {"job_id": active_job.pk, "user_id": accounts[0][1].pk}, format="json")
        assert reassigned.status_code == 200, reassigned.content
        active_job.refresh_from_db()
        assert (active_job.stage, active_job.state) == ("validation", "new")
        assert list(HubFrameReview.objects.filter(job=active_job).order_by("id").values()) == before_decisions
        with storage.database.comparison_connection() as db:
            assert db.execute("SELECT actor_id FROM audit_log WHERE action='test.partner_work' AND dataset_id=%s",
                (dataset,)).fetchone()[0] == actor_id
        removal = HubAuditEvent.objects.get(action="partner.member_removed", subject_id=native_id)
        assert (removal.partner_id, removal.target) == (accounts[0][0], name), removal
        recreated = first.post("/api/dataset-hub/v1/partner-portal/team", body, format="json")
        assert recreated.status_code == 200, recreated.content
        new_id = next(row["id"] for row in recreated.data["members"] if row["name"] == name)
        assert new_id != native_id
        assert anno_token.get("/api/users/self").status_code == 401
        print("PASS: permanent partner account removal, credential revocation, preserved unfinished jobs/labels/reviews/progress/issues/comments and reassignment without resetting review")
        print("PASS: partner admin account creation, no privilege escalation, isolated teams/jobs, expired assignments, scoped durable provisioning")
    finally:
        server.shutdown()
        server.server_close()
