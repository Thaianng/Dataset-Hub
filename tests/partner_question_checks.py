"""Questions about an image: who reads, who answers, what is shared, and that nothing else changes."""

from uuid import uuid4

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from cvat.apps.engine.models import (
    HubAcceptanceAssignment, HubAnnotationPartner, HubDatasetEngagement, HubFrameReview, HubPartnerMember, HubQuestion,
    HubWorkNotification, Job, Segment, Task,
)


def verify_questions(storage, dataset, source_task, users) -> None:
    task = Task.objects.create(name="Isolated questions", owner=users[0], data=source_task.data,
        mode="annotation", media_type="image")
    jobs = [Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=1),
        type="annotation", stage="annotation", state="in progress", assignee=users[2]) for _ in range(2)]
    job, other = jobs
    outside = HubAnnotationPartner.objects.create(name="Question isolation " + uuid4().hex)
    HubPartnerMember.objects.create(partner=outside, user=users[3], reviewer=True)
    colleague = get_user_model().objects.create_user(username=f"question-{uuid4().hex}")
    engagement = HubDatasetEngagement.objects.get(dataset_id=dataset, closed_at=None)
    HubPartnerMember.objects.create(partner=engagement.partner, user=colleague, reviewer=False)
    Job.objects.filter(pk=other.pk).update(assignee=colleague)
    with storage.database.comparison_connection() as connection:
        connection.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) "
            "VALUES(%s,%s,'object-detection','questions','test',true)", (task.pk, dataset))
        connection.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator) VALUES(%s,%s,%s,false,true)",
            (uuid4(), colleague.username, colleague.pk))
    people = [*users, colleague]
    clients = [APIClient() for _ in people]
    for client, user in zip(clients, people):
        client.force_authenticate(user=user)
    admin, reviewer, annotator, outsider, neighbour = range(5)

    def call(actor, method, path, body, expected):
        response = getattr(clients[actor], method)(f"/api/dataset-hub/v1/{path}", body, format="json")
        assert response.status_code == expected, (path, response.status_code, response.content)
        return response.data

    def told(actor, kind):
        return HubWorkNotification.objects.filter(recipient=people[actor], job__in=jobs, kind=kind).count()

    path = f"cvat/jobs/{job.pk}/questions"
    draft = {"frame": 0, "position": [1, 1, 12, 12], "label": "table", "body": "  Bảng này tách mấy ô?  "}
    try:
        before = Job.objects.filter(pk=job.pk).values().get()
        asked = call(annotator, "post", path, draft, 200)
        question = asked["items"][0]
        assert (question["position"], question["label"], question["answered"]) == ([1.0, 1.0, 12.0, 12.0], "table", False)
        assert question["messages"][0]["body"] == "Bảng này tách mấy ô?" and not asked["can_answer"]
        assert told(admin, "question_asked") == 1 and not told(annotator, "question_asked")
        assert not told(reviewer, "question_asked"), "The partner's reviewer is not who answers"
        inbox = call(admin, "get", "work-notifications", {}, 200)["items"][0]
        assert (inbox["kind"], inbox["frame"], inbox["job_id"]) == ("question_asked", 0, job.pk)

        # Refused input: another job's frame, a broken region, an empty question.
        call(annotator, "post", path, {**draft, "frame": 2}, 400)
        call(annotator, "post", path, {**draft, "position": [1, 2, 3]}, 400)
        call(annotator, "post", path, {**draft, "body": "   "}, 400)
        # The whole image needs no region.
        whole = call(annotator, "post", path, {"frame": 1, "body": "Ảnh mờ có gán không?"}, 200)["items"][0]
        assert whole["position"] == [] and whole["frame"] == 1

        # Isolation: another partner sees nothing; a colleague does not read threads of a job that is not theirs.
        thread = f"questions/{question['id']}"
        for actor in (outsider, neighbour):
            call(actor, "get", path, {}, 403)
            call(actor, "post", path, draft, 403)
            call(actor, "post", f"{thread}/messages", {"body": "Chen ngang"}, 403)
        for actor in (reviewer, annotator, outsider, neighbour):
            call(actor, "get", "questions", {}, 403)
        for actor in (reviewer, annotator):
            assert len(call(actor, "get", path, {}, 200)["items"]) == 2
            call(actor, "put", thread, {"shared": True}, 403)

        # The partner's reviewer may add to the thread, but only our answer answers it.
        assert not call(reviewer, "post", f"{thread}/messages", {"body": "Tôi cũng cần biết"}, 200)["answered"]
        page = call(admin, "get", f"questions?dataset_id={dataset}", {}, 200)
        assert [entry["id"] for entry in page["items"]] == [question["id"], whole["id"]], "The longest waiting comes first"
        assert next(entry for entry in page["datasets"] if entry["id"] == str(dataset))["waiting"] == 2
        call(admin, "put", thread, {"shared": True}, 400)
        answered = call(admin, "post", f"{thread}/messages", {"body": "Tách theo đường kẻ"}, 200)
        assert answered["answered"] and [entry["staff"] for entry in answered["messages"]] == [False, False, True]
        assert told(annotator, "question_answered") == 1 and told(reviewer, "question_answered") == 1

        # A colleague reads the shared answer without the asker's name.
        assert call(neighbour, "get", f"cvat/jobs/{other.pk}/questions", {}, 200)["shared"] == []
        assert call(admin, "put", thread, {"shared": True}, 200)["shared"]
        seen = call(neighbour, "get", f"cvat/jobs/{other.pk}/questions", {}, 200)["shared"]
        assert [entry["id"] for entry in seen] == [question["id"]]
        assert [entry["author"] is None for entry in seen[0]["messages"]] == [True, True, False]
        assert [entry["id"] for entry in call(admin, "get", f"questions?state=shared&dataset_id={dataset}", {}, 200)["items"]] == [question["id"]]

        # Asking again waits for us again; a plain "thank you" can be closed without another reply.
        assert not call(annotator, "post", f"{thread}/messages", {"body": "Cảm ơn"}, 200)["answered"]
        assert call(admin, "put", thread, {"answered": True}, 200)["answered"]

        assert HubQuestion.objects.filter(job=job).count() == 2
        after = Job.objects.filter(pk=job.pk).values().get()
        assert before == after, "A question must not change the job"
        assert not job.issues.exists() and not HubFrameReview.objects.filter(job=job).exists()

        # A batch knows which acceptance jobs someone has taken.
        def accepting():
            items = call(admin, "get", "engagements", {}, 200)["items"]
            entry = next(item for item in items if item["id"] == engagement.pk)
            return {row["id"]: row["accepting"] for row in entry["jobs"]}
        assert accepting()[job.pk] is False
        Job.objects.filter(pk=job.pk).update(stage="acceptance", state="new")
        assignment = HubAcceptanceAssignment.objects.create(job=job, engagement=engagement, reviewer_id=users[0].pk,
                                                            assigned_at=timezone.now())
        assert accepting()[job.pk] is True and accepting()[other.pk] is False
        Job.objects.filter(pk=job.pk).update(stage="validation")
        assert accepting()[job.pk] is False, "A returned job is the partner's again"
        assignment.delete()
    finally:
        with storage.database.comparison_connection() as connection:
            connection.execute("DELETE FROM cvat_tasks WHERE task_id=%s", (task.pk,))
            connection.execute("DELETE FROM users WHERE cvat_user_id=%s", (colleague.pk,))
        task.delete()
        HubPartnerMember.objects.filter(user=colleague).delete()
        HubPartnerMember.objects.filter(partner=outside).delete()
        colleague.delete()
        outside.delete()
    print("PASS: questions stay with their job, our answer closes them, shared answers hide the asker, the job is untouched")
