"""Exercise personal inbox events and isolation through real native CVAT endpoints."""

from django.db import transaction
from django.utils import timezone
from rest_framework.test import APIClient
from cvat.apps.engine.models import HubDatasetEngagement, HubEngagementQuota, HubRejectionCount, HubWorkNotification, Job, Segment, Task


def verify_notifications(storage, dataset, source_task, users) -> None:
    task = Task.objects.create(name="Notification fixture", owner=users[0], data=source_task.data,
        mode="annotation", media_type="image")
    job = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=1),
        type="annotation", stage="annotation", state="new")
    with storage.database.comparison_connection() as db:
        db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','notification fixture','test',true)",
            (task.pk, dataset))
    clients = [APIClient() for user in users]
    for client, user in zip(clients, users):
        client.force_authenticate(user=user)
    path = "/api/dataset-hub/v1/work-notifications"
    engagement = HubDatasetEngagement.objects.get(dataset_id=dataset, closed_at=None)
    quota = HubEngagementQuota.objects.get(engagement=engagement, user=users[2])
    previous_limit = quota.max_rejections
    HubEngagementQuota.objects.filter(pk=quota.pk).update(max_rejections=3)

    def call(actor, method, url, body, expected):
        response = getattr(clients[actor], method)(url, body, format="json")
        assert response.status_code == expected, (url, response.status_code, response.content)
        return response.data

    def entries(actor):
        page = call(actor, "get", path, {}, 200)
        return [entry for entry in page["items"] if entry["job_id"] == job.pk]

    def update(actor, body):
        call(actor, "patch", f"/api/jobs/{job.pk}", body, 200)
        job.refresh_from_db()

    def review(frame, action):
        url = f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/frames/{frame}/review"
        current = call(1, "get", url, {}, 200)
        return call(1, "post", url, {"revision": current["revision"], "action": action}, 200)

    try:
        anonymous = APIClient().get(path)
        assert anonymous.status_code in {401, 403}, anonymous.content
        call(1, "post", f"/api/dataset-hub/v1/engagements/{engagement.pk}",
            {"job_id": job.pk, "user_id": users[2].pk}, 200)
        assert entries(2)[0]["kind"] == "assigned"
        assert entries(2)[0]["partner"] is True, "The step name says whose reviewer the job waits for"
        held = clients[0].get(f"/api/dataset-hub/v1/admin/annotators/{users[2].pk}/jobs?page=1")
        assert held.status_code == 200, held.content
        assert [entry["partner"] for entry in held.json()["items"] if entry["id"] == job.pk] == [True]
        assert not entries(1), "Actors must not receive their own events"
        help_issue = call(2, "post", "/api/issues", {"job": job.pk, "frame": 1,
            "position": [1, 1, 10, 10], "message": "Please clarify this table"}, 201)
        help_entry = entries(1)[0]
        assert help_entry["kind"] == "help_requested" and help_entry["frame"] == 1
        assert help_entry["issue_id"] == help_issue["id"] and not help_entry["issue_resolved"]
        # The Hub administrator outside the partner team learns where help is needed and can open it.
        admin_help = entries(0)[0]
        assert (admin_help["kind"], admin_help["frame"], admin_help["issue_id"]) == ("help_requested", 1, help_issue["id"])
        call(1, "post", "/api/comments", {"issue": help_issue["id"], "message": "Use the printed table headers"}, 201)
        assert entries(2)[0]["kind"] == "issue_commented"
        call(2, "patch", f"/api/issues/{help_issue['id']}", {"resolved": True}, 200)
        assert entries(1)[0]["kind"] == "issue_resolved"
        assert [item["kind"] for item in entries(0)] == ["help_requested"], "Administrators skip comments and status changes"
        update(2, {"stage": "validation", "state": "new"})
        assert entries(1)[0]["kind"] == "submitted"
        count = HubWorkNotification.objects.filter(job=job).count()
        call(2, "patch", f"/api/jobs/{job.pk}", {"stage": "annotation", "state": "rejected"}, 403)
        assert HubWorkNotification.objects.filter(job=job).count() == count
        issue = call(1, "post", "/api/issues", {"job": job.pk, "frame": 0,
            "position": [2, 2, 12, 12], "message": "<b>Wrong text</b>"}, 201)
        entry = entries(2)[0]
        assert entry["kind"] == "issue_opened" and entry["frame"] == 0 and entry["message"] == "<b>Wrong text</b>"
        assert entry["dataset_name"] == "Partner fixture"
        admin_issue = entries(0)[0]
        assert (admin_issue["kind"], admin_issue["frame"], admin_issue["issue_id"]) == ("issue_opened", 0, issue["id"])
        call(3, "put", f"{path}/{entry['id']}/read", {}, 404)
        assert not call(3, "get", path, {}, 200)["items"]
        call(2, "put", f"{path}/{entry['id']}/read", {}, 200)
        assert next(item for item in entries(2) if item["id"] == entry["id"])["read_at"] is not None
        review(0, "rejected")
        assert entries(2)[0]["kind"] == "frame_rejected" and entries(2)[0]["frame"] == 0
        review(1, "accepted")
        update(1, {"stage": "annotation", "state": "rejected", "hub_rejected_frames": [0]})
        assert entries(2)[0]["kind"] == "returned" and entries(2)[0]["state"] == "rejected"
        call(2, "patch", f"/api/issues/{issue['id']}", {"resolved": True}, 200)
        call(1, "patch", f"/api/issues/{issue['id']}", {"resolved": False}, 200)
        assert entries(2)[0]["kind"] == "issue_reopened"
        first_page = call(2, "get", path, {}, 200)
        call(1, "post", "/api/comments", {"issue": issue["id"], "message": "New event after loading"}, 201)
        call(2, "put", f"{path}/read", {"through_id": first_page["latest_id"]}, 200)
        pending = call(2, "get", path, {"unread": "true"}, 200)
        assert pending["unread"] == pending["total"] == 1 and pending["items"][0]["kind"] == "issue_commented"
        for index in range(23):
            call(1, "post", "/api/comments", {"issue": issue["id"], "message": f"Discussion {index}"}, 201)
        page = call(2, "get", path, {}, 200)
        older = call(2, "get", path, {"offset": 20}, 200)
        assert len(page["items"]) == 20 and older["items"]
        assert not {item["id"] for item in page["items"]} & {item["id"] for item in older["items"]}
        with transaction.atomic():
            call(1, "post", "/api/comments", {"issue": issue["id"], "message": "Rolled back"}, 201)
            transaction.set_rollback(True)
        assert not HubWorkNotification.objects.filter(job=job, message="Rolled back").exists()
        call(1, "post", f"/api/dataset-hub/v1/engagements/{engagement.pk}",
            {"job_id": job.pk, "user_id": users[1].pk}, 200)
        assert not entries(2), "Former assignees must lose access to the job's notifications"
        call(2, "put", f"{path}/{entry['id']}/read", {}, 404)
        HubDatasetEngagement.objects.filter(pk=engagement.pk).update(closed_at=timezone.now())
        try:
            assert not entries(1), "Ending a partner engagement must also hide its inbox details"
        finally:
            HubDatasetEngagement.objects.filter(pk=engagement.pk).update(closed_at=None)
        call(1, "get", path, {"offset": -1}, 400)
        call(1, "put", f"{path}/read", {"through_id": 0}, 400)
        print("PASS: work notifications, annotation-stage help, frame links, read persistence, concurrent read boundary, pagination, rollback, reassignment and partner isolation")
    finally:
        HubRejectionCount.objects.filter(dataset_id=dataset, unit_key=f"job:{job.pk}").delete()
        HubEngagementQuota.objects.filter(pk=quota.pk).update(max_rejections=previous_limit)
        with storage.database.comparison_connection() as db:
            db.execute("DELETE FROM cvat_tasks WHERE task_id=%s", (task.pk,))
        task.delete()
