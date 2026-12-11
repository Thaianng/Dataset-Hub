"""A reviewer returns a whole partner job with one reason instead of an issue on every image."""

from rest_framework.test import APIClient

from cvat.apps.dataset_hub.frame_review import JOB_RETURN_PREFIX
from cvat.apps.engine.models import HubFrameReview, HubRejectionCount, HubWorkNotification, Job, Segment, Task


def verify_job_return(storage, dataset, source_task, users) -> None:
    task = Task.objects.create(name="Whole job return", owner=users[0], data=source_task.data,
        mode="annotation", media_type="image")
    job = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=1),
        type="annotation", stage="validation", state="new", assignee=users[2])
    with storage.database.comparison_connection() as connection:
        connection.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','return fixture','test',true)",
            (task.pk, dataset))
    clients = [APIClient() for user in users]
    for client, user in zip(clients, users):
        client.force_authenticate(user=user)

    def call(actor, method, path, body, expected):
        response = getattr(clients[actor], method)(path, body, format="json")
        assert response.status_code == expected, (path, response.status_code, response.content)
        return response.data

    path = f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/frames/0/review"

    def return_job(actor, reason, expected):
        current = call(actor, "get", path, {}, 200)
        return call(actor, "post", path, {"revision": current["revision"], "action": "reject_all", "reason": reason}, expected)

    try:
        return_job(2, "Annotator may not return their own job", 403)
        return_job(1, "   ", 400)
        assert not HubFrameReview.objects.filter(job=job).exists()
        result = return_job(1, "Handwriting boxes are missing on most pages", 200)
        assert result["pending"] == [] and result["rejected"] == [0, 1], "no issue is needed on any image"
        assert result["reason"] == JOB_RETURN_PREFIX + "Handwriting boxes are missing on most pages"
        call(1, "patch", f"/api/jobs/{job.pk}", {"stage": "annotation", "state": "rejected", "hub_rejected_frames": [0, 1]}, 200)
        job.refresh_from_db()
        assert (job.stage, job.state) == ("annotation", "rejected")
        assert HubWorkNotification.objects.filter(job=job, kind=HubWorkNotification.Kind.RETURNED, recipient_id=users[2].pk).exists()
        # users[2] reached the per-job rejection limit, so another team member takes the job back.
        Job.objects.filter(pk=job.pk).update(assignee=users[1])
        call(1, "patch", f"/api/jobs/{job.pk}", {"stage": "validation", "state": "new"}, 200)
        resubmitted = call(1, "get", path, {}, 200)
        assert resubmitted["rejected"] == [] and resubmitted["pending"] == [0, 1], \
            "unchanged images are reviewed again instead of staying rejected and bouncing the job"
        print("PASS: whole-job return with one reason, no per-image issues, pending again after resubmission")
    finally:
        with storage.database.comparison_connection() as connection:
            connection.execute("DELETE FROM cvat_tasks WHERE task_id=%s", (task.pk,))
        # Rejection counters are keyed by job, not linked to it; keep the engagement totals of the main workflow intact.
        HubRejectionCount.objects.filter(unit_key=f"job:{job.pk}").delete()
        task.delete()
