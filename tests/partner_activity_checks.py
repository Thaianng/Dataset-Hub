"""Exercise native event recording and scoped work-time queries with an isolated ClickHouse database."""

import json
import logging
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Iterator
from uuid import uuid4

import clickhouse_connect
from clickhouse_connect.driver.client import Client
from django.conf import settings
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from cvat.apps.engine.log import vlogger
from cvat.apps.engine.models import HubDatasetEngagement, Job


class ActivityLogSink(logging.Handler):
    def __init__(self, client: Client, table: str) -> None:
        super().__init__()
        self.client = client
        self.table = table

    def emit(self, record: logging.LogRecord) -> None:
        event = json.loads(record.getMessage())
        if event["scope"] != "send:working_time" or not event.get("job_id"):
            return
        self.client.insert(self.table, [[datetime.fromtimestamp(float(event["timestamp"]), timezone.utc),
            event["scope"], event["payload"], event["user_id"], event["user_name"], event["job_id"]]],
            column_names=["timestamp", "scope", "payload", "user_id", "user_name", "job_id"])


@contextmanager
def isolated_activity_events() -> Iterator[Client]:
    config = settings.CLICKHOUSE["events"]
    original = config["NAME"]
    database = "hub_activity_test_" + uuid4().hex
    with clickhouse_connect.get_client(host=config["HOST"], port=config["PORT"], username=config["USER"],
            password=config["PASSWORD"], database="default") as client:
        client.command(f"CREATE DATABASE {database}")
        sink = ActivityLogSink(client, database + ".events")
        try:
            client.command(f"CREATE TABLE {database}.events (timestamp DateTime64(6,'UTC'),scope String,payload String,"
                "user_id UInt64,user_name String,job_id UInt64) ENGINE=Memory")
            config["NAME"] = database
            vlogger.addHandler(sink)
            yield client
        finally:
            vlogger.removeHandler(sink)
            config["NAME"] = original
            client.command(f"DROP DATABASE {database}")


def verify_activity(client: Client, engagement_id: int, job: Job, users: list[User]) -> None:
    engagement = HubDatasetEngagement.objects.get(pk=engagement_id)
    HubDatasetEngagement.objects.filter(pk=engagement_id).update(created_at=datetime.now(timezone.utc) - timedelta(hours=1))
    sessions = []
    for user in users:
        session = APIClient()
        session.force_authenticate(user=user)
        sessions.append(session)
    now = datetime.now(timezone.utc)
    for session, stage, offsets in [(sessions[2], "annotation", [(180, True), (170, True), (160, False),
            (150, True), (140, True)]), (sessions[1], "validation", [(130, True), (120, True)])]:
        events = [{"scope": "user:activity", "job_id": job.pk, "task_id": job.segment.task_id,
            "timestamp": (now - timedelta(seconds=seconds)).isoformat(),
            "payload": json.dumps({"job_stage": stage, "is_active": active})} for seconds, active in offsets]
        response = session.post("/api/events", {"timestamp": now.isoformat(), "events": events}, format="json")
        assert response.status_code == 201, response.content
    table = settings.CLICKHOUSE["events"]["NAME"] + ".events"
    client.insert(table, [[now, "send:working_time", '{"working_time":45000}', users[2].pk, users[2].username, job.pk],
        [now, "send:working_time", '{"working_time":999999}', users[2].pk, users[2].username, job.pk + 1000000]],
        column_names=["timestamp", "scope", "payload", "user_id", "user_name", "job_id"])
    path = f"/api/dataset-hub/v1/engagements/{engagement_id}/activity?days=7&page=1"
    for session in sessions[:2]:
        response = session.get(path)
        assert response.status_code == 200, response.content
        assert response.data["total"] == 3, response.data
        rows = {(row["user_id"], row["stage"]): row for row in response.data["items"]}
        assert rows[(users[2].pk, "annotation")]["working_ms"] == 20000, rows
        assert rows[(users[1].pk, "validation")]["working_ms"] == 10000, rows
        assert rows[(users[2].pk, "unclassified")]["working_ms"] == 45000, rows
        assert all(row["last_seen"].endswith("Z") for row in response.data["items"]), response.data
    people = path.replace("/activity?days=7&page=1", "/activity/people?days=7")
    for session in sessions[:2]:
        response = session.get(people)
        assert response.status_code == 200, response.content
        totals = {(row["user_id"], row["stage"]): (row["name"], row["working_ms"]) for row in response.data["items"]}
        assert totals == {(users[2].pk, "annotation"): (users[2].username, 20000),
            (users[1].pk, "validation"): (users[1].username, 10000),
            (users[2].pk, "unclassified"): (users[2].username, 45000)}, response.data
    assert sessions[2].get(people).status_code == 403
    assert sessions[0].get(people.replace("days=7", "days=999")).status_code == 400
    assert sessions[2].get(path).status_code == 403
    assert sessions[0].get(path.replace("days=7", "days=999")).status_code == 400
    assert sessions[0].get(path.replace("page=1", "page=2")).data["items"] == []
    client.command(f"RENAME TABLE {table} TO {table}_unavailable")
    try:
        unavailable = sessions[0].get(path)
        assert unavailable.status_code == 503, unavailable.content
        assert str(engagement.dataset_id) in str(unavailable.data), unavailable.data
        assert sessions[0].get(people).status_code == 503
    finally:
        client.command(f"RENAME TABLE {table}_unavailable TO {table}")
    HubDatasetEngagement.objects.filter(pk=engagement_id).update(closed_at=datetime.now(timezone.utc),
        summary={"jobs": [{"id": job.pk, "task_id": job.segment.task_id}]})
    try:
        assert sessions[1].get(path).data["total"] == 3
        assert len(sessions[1].get(people).data["items"]) == 3
    finally:
        HubDatasetEngagement.objects.filter(pk=engagement_id).update(closed_at=None, summary=engagement.summary)
    print("PASS: focused native events, actor/stage attribution, legacy logs, job isolation, reviewer access and closed-round time bounds")
