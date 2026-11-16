"""Exercise page-sized native job reads and fresh review grants on isolated databases."""

from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from cvat.apps.engine.models import HubPartnerMember, Job, Segment, Task


def verify_job_loading(task: Task, admin: User, reviewer: User, annotator: User, partner_id: int) -> None:
    created: list[Job] = []
    membership = HubPartnerMember.objects.get(partner_id=partner_id, user=reviewer)
    assert membership.reviewer
    try:
        for _ in range(12):
            created.append(Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=1),
                type="annotation", stage="validation", state="new", assignee=annotator))
        for actor, allowed in ((admin, True), (reviewer, True), (annotator, False)):
            client = APIClient()
            client.force_authenticate(user=actor)
            with CaptureQueriesContext(connection) as queries:
                response = client.get(f"/api/jobs?task_id={task.pk}&page_size=96")
            assert response.status_code == 200, response.content
            rows = {row["id"]: row for row in response.data["results"]}
            for job in created:
                assert rows[job.pk]["two_level_review"] is True
                assert rows[job.pk]["can_review"] is allowed, (actor.pk, job.pk)
            assert len(queries) < 50, f"Job page repeated permission reads: actor={actor.pk}, queries={len(queries)}"
        HubPartnerMember.objects.filter(pk=membership.pk).update(reviewer=False)
        client.force_authenticate(user=reviewer)
        response = client.get(f"/api/jobs?task_id={task.pk}&page_size=96")
        assert response.status_code == 200, response.content
        assert all(not row["can_review"] for row in response.data["results"])
    finally:
        HubPartnerMember.objects.filter(pk=membership.pk).update(reviewer=True)
        Segment.objects.filter(pk__in=[job.segment_id for job in created]).delete()
    print("PASS: paginated job permission query budget, admin/reviewer/annotator grants and immediate revocation")
