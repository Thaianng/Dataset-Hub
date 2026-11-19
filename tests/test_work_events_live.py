"""Exercise the shared ClickHouse activity queries on an isolated events database.

Run inside the CVAT server image with CLICKHOUSE_* pointing at a disposable
ClickHouse; the test creates and drops its own database.
"""

import json
import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Iterator
from uuid import uuid4

import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django = pytest.importorskip("django")
django.setup()

import clickhouse_connect
from django.conf import settings

from storage_api.errors import ActivityUnavailableError
from storage_api.routers.workforce import activity_item
from storage_api.work_events import event_query, work_logs, workflow_outcomes

COLUMNS = ["timestamp", "scope", "payload", "user_id", "user_name", "task_id", "job_id", "count", "obj_name", "obj_val"]


@contextmanager
def isolated_events() -> Iterator[clickhouse_connect.driver.Client]:
    config = settings.CLICKHOUSE["events"]
    original = config["NAME"]
    database = "hub_work_events_test_" + uuid4().hex
    with clickhouse_connect.get_client(host=config["HOST"], port=config["PORT"], username=config["USER"],
            password=config["PASSWORD"], database="default") as client:
        client.command(f"CREATE DATABASE {database}")
        try:
            client.command(f"""CREATE TABLE {database}.events (timestamp DateTime64(6,'UTC'), scope String,
                payload String, user_id Nullable(UInt64), user_name String, task_id UInt64, job_id UInt64,
                count Nullable(UInt64), obj_name Nullable(String), obj_val Nullable(String)) ENGINE=Memory""")
            config["NAME"] = database
            yield client
        finally:
            config["NAME"] = original
            client.command(f"DROP DATABASE {database}")


def insert(client, rows: list[list[object]]) -> None:
    client.insert(f"{settings.CLICKHOUSE['events']['NAME']}.events", rows, column_names=COLUMNS)


def test_shared_activity_queries() -> None:
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=30)
    with isolated_events() as client:
        insert(client, [
            # Annotator 7 works 1.5 s on task 1 and edits three shapes; 8 works on task 2 only.
            [now, "send:working_time", json.dumps({"working_time": 1000}), 7, "ann-7", 1, 10, 1, None, None],
            [now, "send:working_time", json.dumps({"working_time": 500}), 7, "ann-7", 1, 10, 1, None, None],
            [now, "create:shapes", "{}", 7, "ann-7", 1, 10, 3, None, None],
            [now, "send:working_time", json.dumps({"working_time": 900}), 8, "ann-8", 2, 20, 1, None, None],
            # Events older than the window and anonymous events never count.
            [old, "send:working_time", json.dumps({"working_time": 99999}), 7, "ann-7", 1, 10, 1, None, None],
            [now, "send:working_time", json.dumps({"working_time": 77}), None, "", 1, 10, 1, None, None],
            # Reviewer 9 records workflow outcomes about annotator 7's job.
            [now, "update:job", json.dumps({"assignee_id": 7, "assignee_name": "ann-7"}), 9, "rev", 1, 10, 1, "workflow", "submitted"],
            [now, "update:job", json.dumps({"assignee_id": 7, "assignee_name": "ann-7"}), 9, "rev", 1, 10, 1, "workflow", "rejected"],
            [now, "update:job", json.dumps({"assignee_id": 7, "assignee_name": "ann-7", "frames": 4}), 9, "rev", 1, 10, 1, "workflow", "accepted"],
        ])

        everyone = work_logs([1, 2], 7, None, subject="test")
        # Any event makes a person visible; the reviewer appears with no working time.
        assert set(everyone) == {7, 8, 9}
        assert (everyone[7]["working_ms"], everyone[7]["changes"], everyone[7]["name"]) == (1500, 3, "ann-7")
        assert (everyone[8]["working_ms"], everyone[9]["working_ms"]) == (900, 0)
        assert set(work_logs([2], 7, None, subject="test")) == {8}, "task scope must exclude other datasets"
        assert set(work_logs([1, 2], 7, [8], subject="test")) == {8}, "a person list must restrict actors"
        assert work_logs([1, 2], 7, [], subject="test") == {}

        outcomes = workflow_outcomes([1, 2], 7, None, subject="test")
        assert set(outcomes) == {7}
        assert {key: outcomes[7][key] for key in ("submissions", "rejections", "acceptances", "accepted_images",
                "submitted_jobs", "accepted_jobs", "rejected_jobs")} == {
            "submissions": 1, "rejections": 1, "acceptances": 1, "accepted_images": 4,
            "submitted_jobs": 1, "accepted_jobs": 1, "rejected_jobs": 1}
        assert workflow_outcomes([1, 2], 7, [8], subject="test") == {}

        item = activity_item(7, "account-7", everyone, {7: {"assigned": 2, "approved": 1}}, outcomes)
        assert (item.name, item.working_ms, item.changes, item.assigned, item.approved, item.pending) == ("ann-7", 1500, 3, 2, 1, 0)
        quiet = activity_item(5, "account-5", everyone, {}, outcomes)
        assert (quiet.name, quiet.working_ms, quiet.last_seen, quiet.accepted_images) == ("account-5", 0, None, 0)


def test_unavailable_store_is_a_domain_error() -> None:
    config = settings.CLICKHOUSE["events"]
    original = config["NAME"]
    config["NAME"] = "hub_missing_" + uuid4().hex
    try:
        with pytest.raises(ActivityUnavailableError, match="for dataset x"):
            event_query("SELECT 1 FROM events", {}, subject="dataset x")
    finally:
        config["NAME"] = original
