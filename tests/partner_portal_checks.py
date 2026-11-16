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
from rest_framework.test import APIClient
from cvat.apps.engine.models import HubDatasetEngagement, Task, Job, Segment, Data
from cvat.apps.dataset_hub.partner_views import engagement_summary
from storage_api.cvat_provision_worker import advance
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
        assert options.data["builtin_labels"]["key-information-extraction"] == ["KIE", "QA"]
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
        advance(storage, dataset)
        with storage.database.comparison_connection() as db:
            status, error = db.execute("SELECT state,error FROM cvat_provision_runs WHERE dataset_id=%s", (dataset,)).fetchone()
        assert status == "failed" and "engagement ended" in error
        print("PASS: partner admin account creation, no privilege escalation, isolated teams/jobs, expired assignments, scoped durable provisioning")
    finally:
        server.shutdown()
        server.server_close()
