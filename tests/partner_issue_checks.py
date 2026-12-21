"""Exercise native issue APIs and image acceptance with real partner identities."""

from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor

from rest_framework.test import APIClient

from cvat.apps.dataset_hub.frame_review import require_complete_review
from cvat.apps.dataset_hub.workforce_capacity import CapacityConflict
from cvat.apps.engine.models import (
    HubDatasetEngagement, HubFrameReview, HubJobReview, HubAnnotationPartner, HubPartnerMember, Job, Segment, Task,
)


def verify_issues(storage, dataset, source_task, users) -> None:
    task = Task.objects.create(name="Isolated issue review", owner=users[0], data=source_task.data,
        mode="annotation", media_type="image")
    job = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=1),
        type="annotation", stage="validation", state="new", assignee=users[2])
    other_partner = HubAnnotationPartner.objects.create(name="Issue isolation " + uuid4().hex)
    HubPartnerMember.objects.create(partner=other_partner, user=users[3], reviewer=True)
    with storage.database.comparison_connection() as connection:
        connection.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','issue fixture','test',true)",
            (task.pk, dataset))
    clients = [APIClient() for user in users]
    for client, user in zip(clients, users):
        client.force_authenticate(user=user)

    def call(actor, method, path, body, expected):
        response = getattr(clients[actor], method)(path, body, format="json")
        assert response.status_code == expected, (path, response.status_code, response.content)
        return response.data

    def review(actor, frame, action, expected):
        path = f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/frames/{frame}/review"
        current = call(actor, "get", path, {}, 200)
        return call(actor, "post", path, {"revision": current["revision"], "action": action, "reason": ""}, expected)

    def report(frame):
        return call(1, "post", "/api/issues", {"job": job.pk, "frame": frame,
            "position": [1, 1, 12, 12], "message": "Fix the missing text"}, 201)

    try:
        issue = report(0)
        issue_path = f"/api/issues/{issue['id']}"
        for actor in (1, 2):
            assert call(actor, "get", issue_path, {}, 200)["id"] == issue["id"]
            assert issue["id"] in [item["id"] for item in call(actor, "get", "/api/issues", {"job_id": job.pk}, 200)["results"]]
        call(3, "get", issue_path, {}, 403)
        assert not call(3, "get", "/api/issues", {"job_id": job.pk}, 200)["results"]
        call(3, "post", "/api/issues", {"job": job.pk, "frame": 0,
            "position": [1, 1], "message": "Outside partner"}, 403)
        comment = call(2, "post", "/api/comments", {"issue": issue["id"], "message": "Correction is ready"}, 201)
        assert len(call(1, "get", "/api/comments", {"issue_id": issue["id"]}, 200)["results"]) == 2
        call(3, "get", f"/api/comments/{comment['id']}", {}, 403)
        assert not call(3, "get", "/api/comments", {"issue_id": issue["id"]}, 200)["results"]
        call(3, "post", "/api/comments", {"issue": issue["id"], "message": "Outside partner"}, 403)
        call(1, "patch", f"/api/comments/{comment['id']}", {"message": "Replace another person's message"}, 403)
        call(2, "patch", issue_path, {"position": [2, 2]}, 403)
        call(2, "delete", issue_path, {}, 403)
        own_issue = call(2, "post", "/api/issues", {"job": job.pk, "frame": 1,
            "position": [2, 2, 9, 9], "message": "Annotator question"}, 201)
        call(2, "patch", f"/api/issues/{own_issue['id']}", {"position": [3, 3, 10, 10]}, 200)
        call(2, "delete", f"/api/issues/{own_issue['id']}", {}, 204)
        call(1, "post", "/api/issues", {"job": job.pk, "frame": 2,
            "position": [1, 1], "message": "Invalid frame"}, 400)
        review(1, 0, "accepted", 409)
        review(0, 1, "approve_all", 409)
        assert not HubFrameReview.objects.filter(job=job).exists()
        rejected = review(1, 0, "rejected", 200)
        assert rejected["reason"] == f"Open issues: #{issue['id']}"
        call(2, "patch", issue_path, {"resolved": True}, 200)
        current = call(1, "get", f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/frames/0/review", {}, 200)
        assert current["status"] == "rejected", "Resolving an issue must not approve its image"
        call(1, "post", f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/frames/0/review",
            {"revision": current["revision"], "action": "rejected", "reason": "Bypass Issues with free text"}, 400)
        review(1, 0, "accepted", 200)
        path = f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/frames/1/review"
        before_race = call(1, "get", path, {}, 200)

        def race(operation):
            client = APIClient()
            client.force_authenticate(user=users[1])
            if operation == "issue":
                result = client.post("/api/issues", {"job": job.pk, "frame": 1,
                    "position": [2, 2, 8, 8], "message": "Concurrent correction"}, format="json")
                assert result.status_code == 201, result.content
                return result.data["id"]
            result = client.post(path, {"revision": before_race["revision"], "action": "accepted"}, format="json")
            assert result.status_code in {200, 409}, result.content
            return result.status_code

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(race, ["issue", "approve"]))
        assert not HubFrameReview.objects.filter(job=job, frame=1, decision="accepted").exists()
        call(2, "patch", f"/api/issues/{results[0]}", {"resolved": True}, 200)
        review(1, 1, "accepted", 200)
        call(1, "patch", f"/api/jobs/{job.pk}", {"stage": "acceptance", "state": "new"}, 200)
        assert HubJobReview.objects.filter(job=job).exists()
        second = report(1)
        job.refresh_from_db()
        assert job.stage == "acceptance" and job.state == "new", "an issue noted during acceptance does not return the job"
        assert HubJobReview.objects.filter(job=job).exists()
        call(0, "patch", f"/api/jobs/{job.pk}", {"state": "completed"}, 409)
        call(0, "patch", f"/api/jobs/{job.pk}", {"stage": "validation", "state": "new"}, 200)
        assert not HubJobReview.objects.filter(job=job).exists()
        assert not HubFrameReview.objects.filter(job=job).exists()
        review(1, 0, "accepted", 200)
        assert HubFrameReview.objects.filter(job=job, frame=0, decision="accepted").exists()
        stale = call(1, "get", f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/frames/1/review", {}, 200)
        call(2, "patch", f"/api/issues/{second['id']}", {"resolved": True}, 200)
        call(1, "post", f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/frames/1/review",
            {"revision": stale["revision"], "action": "accepted", "reason": ""}, 409)
        review(1, 1, "accepted", 200)
        call(1, "patch", f"/api/jobs/{job.pk}", {"stage": "acceptance", "state": "new"}, 200)
        call(0, "patch", f"/api/jobs/{job.pk}", {"state": "completed"}, 200)
        call(2, "patch", f"/api/issues/{second['id']}", {"resolved": False}, 200)
        job.refresh_from_db()
        assert job.stage == "validation" and not HubJobReview.objects.filter(job=job).exists()
        try:
            require_complete_review(job)
            raise AssertionError("Open issues bypassed final acceptance")
        except CapacityConflict as error:
            assert "resolve open issues" in str(error.detail)
        engagement = HubDatasetEngagement.objects.get(dataset_id=dataset, closed_at=None)
        HubDatasetEngagement.objects.filter(pk=engagement.pk).update(released_version="issue-fixture-published")
        try:
            call(0, "patch", issue_path, {"resolved": False}, 409)
            call(2, "post", "/api/comments", {"issue": issue["id"], "message": "Published"}, 409)
        finally:
            HubDatasetEngagement.objects.filter(pk=engagement.pk).update(released_version=engagement.released_version)
        print("PASS: native issue/comment team isolation, per-image approval gates, explicit rejection, resolve/reopen, stale review and published immutability")
    finally:
        with storage.database.comparison_connection() as connection:
            connection.execute("DELETE FROM cvat_tasks WHERE task_id=%s", (task.pk,))
        task.delete()
        HubPartnerMember.objects.filter(partner=other_partner).delete()
        other_partner.delete()
