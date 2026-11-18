"""Verify sprint scopes and calendar boundaries through DRF and ClickHouse."""

from datetime import datetime, time, timedelta, timezone
from uuid import uuid4

from clickhouse_connect.driver.client import Client
from django.conf import settings
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from cvat.apps.dataset_hub.partner_sprints import SPRINT_TIMEZONE
from cvat.apps.engine.models import (
    Data, HubAnnotationPartner, HubDatasetEngagement, HubPartnerGroup, HubPartnerMember, HubPartnerSprint, Job, Segment, Task,
)


def verify_sprints(events: Client, engagement_id: int, job: Job, users: list[User]) -> None:
    admin, reviewer, annotator, stranger = users
    clients = [APIClient() for _ in users]
    for client, user in zip(clients, users):
        client.force_authenticate(user=user)
    manager, review, worker, outsider = clients
    engagement = HubDatasetEngagement.objects.get(pk=engagement_id)
    partner = engagement.partner
    day = datetime.now(SPRINT_TIMEZONE).date() - timedelta(days=2)
    start = datetime.combine(day, time.min, tzinfo=SPRINT_TIMEZONE).astimezone(timezone.utc)
    end = start + timedelta(days=1)
    created = start - timedelta(hours=1)
    group = HubPartnerGroup.objects.create(partner=partner, name="Sprint integration scope")
    second_data = Data.objects.create(size=1, stop_frame=0, image_quality=100, chunk_size=1)
    second_task = Task.objects.create(name="Sprint fixture", owner=admin, data=second_data, mode="annotation", media_type="image")
    second_job = Job.objects.create(segment=Segment.objects.create(task=second_task, start_frame=0, stop_frame=0),
        type="annotation", stage="annotation", state="new", hub_group=group)
    second_engagement = HubDatasetEngagement.objects.create(
        partner=partner, dataset_id=uuid4(), created_by=admin.pk, closed_at=start + timedelta(hours=12),
        max_active_jobs=2, max_rejections=2, summary={"dataset_name": "Historical dataset",
            "jobs": [{"id": second_job.pk, "task_id": second_task.pk}]},
    )
    other_partner = HubAnnotationPartner.objects.create(name=f"Sprint outsider {uuid4()}")
    other_engagement = HubDatasetEngagement.objects.create(
        partner=other_partner, dataset_id=uuid4(), created_by=admin.pk, max_active_jobs=2, max_rejections=2,
    )
    outsider_member = HubPartnerMember.objects.create(partner=other_partner, user=stranger, reviewer=True)
    HubDatasetEngagement.objects.filter(pk__in=[engagement_id, second_engagement.pk]).update(created_at=created)

    path = "/api/dataset-hub/v1/partner-sprints"
    draft = {"name": "Sprint một ngày", "partner_id": partner.pk, "starts_on": day.isoformat(),
             "ends_on": day.isoformat(), "engagement_ids": [engagement_id, second_engagement.pk]}
    try:
        assert worker.post(path, draft, format="json").status_code == 403
        assert manager.post(path, {**draft, "ends_on": (day - timedelta(days=1)).isoformat()}, format="json").status_code == 400
        assert manager.post(path, {**draft, "engagement_ids": [other_engagement.pk]}, format="json").status_code == 400
        response = manager.post(path, draft, format="json")
        assert response.status_code == 201, response.content
        sprint_id = response.data["id"]
        item = worker.get(path).data[0]
        assert item["state"] == "ended" and len(item["engagements"]) == 2
        assert outsider.get(path).data == []
        assert outsider.get(f"{path}/{sprint_id}/activity?page=1").status_code == 404
        assert review.put(f"{path}/{sprint_id}", draft, format="json").status_code == 403

        table = settings.CLICKHOUSE["events"]["NAME"] + ".events"
        samples = [
            (start - timedelta(microseconds=1), job.pk, annotator, 100_000),
            (start, job.pk, annotator, 60_000),
            (end - timedelta(microseconds=1), job.pk, reviewer, 30_000),
            (end, job.pk, reviewer, 100_000),
            (start + timedelta(hours=1), second_job.pk, annotator, 90_000),
            (second_engagement.closed_at, second_job.pk, annotator, 200_000),
            (start, second_job.pk + 1_000_000, annotator, 300_000),
        ]
        events.insert(table, [[timestamp, "send:working_time", '{"job_stage":"annotation","working_time":%d}' % milliseconds,
            actor.pk, actor.username, job_id] for timestamp, job_id, actor, milliseconds in samples],
            column_names=["timestamp", "scope", "payload", "user_id", "user_name", "job_id"])
        activity = f"{path}/{sprint_id}/activity?page=1"
        for client, expected in [(manager, 180_000), (review, 90_000), (worker, 150_000)]:
            response = client.get(activity)
            assert response.status_code == 200, response.content
            assert response.data["total_working_ms"] == expected, response.data
        reviewer_member = HubPartnerMember.objects.get(partner=partner, user=reviewer)
        group.reviewers.add(reviewer_member)
        assert review.get(activity).data["total_working_ms"] == 180_000
        assert manager.put(f"{path}/{sprint_id}", {**draft, "engagement_ids": [engagement_id]}, format="json").status_code == 200
        assert manager.get(activity).data["total_working_ms"] == 90_000
        HubPartnerSprint.objects.get(pk=sprint_id).delete()
    finally:
        HubDatasetEngagement.objects.filter(pk=engagement_id).update(created_at=engagement.created_at)
        outsider_member.delete()
        other_engagement.delete()
        other_partner.delete()
        second_engagement.delete()
        second_task.delete()
        group.delete()
    print("PASS: sprint assignment, historical datasets, inclusive Vietnam days, time totals, reviewer groups and partner isolation")
