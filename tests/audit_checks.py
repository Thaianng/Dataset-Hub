"""Audit trail checks run inside the partner workflow test (real Django, Hub Postgres, ClickHouse)."""

import importlib.util
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Iterator
from uuid import uuid4

import clickhouse_connect
from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.db import connection, transaction
from django.test import Client as BrowserClient
from psycopg.types.json import Jsonb
from rest_framework.test import APIClient

from cvat.apps.dataset_hub.audit import purge_expired
from cvat.apps.engine.models import HubAuditEvent, HubFrameReviewEvent, HubPartnerMember, Job
from storage_api.app import app as hub_application

PATH = "/api/dataset-hub/v1/audit-logs"


@contextmanager
def production_events() -> Iterator[clickhouse_connect.driver.client.Client]:
    """A throwaway ClickHouse database built by the real analytics migrations, TTL included."""
    spec = importlib.util.spec_from_file_location("clickhouse_init", "/home/django/components/analytics/clickhouse/init.py")
    init = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(init)
    config = settings.CLICKHOUSE["events"]
    original = config["NAME"]
    database = "hub_audit_test_" + uuid4().hex
    with clickhouse_connect.get_client(host=config["HOST"], port=config["PORT"], username=config["USER"],
            password=config["PASSWORD"], database="default") as client:
        client.command(f"CREATE DATABASE {database}")
        client.database = database
        try:
            for migration in init.migrations:
                migration(client)
            assert "send:working_time" in client.command("SHOW CREATE TABLE events"), "audit TTL must keep working time"
            config["NAME"] = database
            yield client
        finally:
            config["NAME"] = original
            client.command(f"DROP DATABASE {database}")


@contextmanager
def audit_maintenance() -> Iterator[None]:
    """Test-only escape hatch so the isolated databases can clean up their append-only rows."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('dataset_hub.audit_maintenance', 'off', false)")


def feed(client: APIClient, **query: object) -> dict:
    response = client.get(PATH, query)
    assert response.status_code == 200, response.content
    assert response.data["unavailable"] == [], response.data["unavailable"]
    return response.data


def every_page(client: APIClient, **query: object) -> list[str]:
    keys, cursor = [], None
    for _ in range(50):
        page = feed(client, **query, **({"cursor": cursor} if cursor else {}))
        keys.extend(item["key"] for item in page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            return keys
    raise AssertionError("pagination did not terminate")


def verify_audit(engagement_id: int, job: Job, users: list[User]) -> None:
    admin, reviewer, annotator, stranger = users
    clients = [APIClient() for _ in users]
    for client, user in zip(clients, users):
        client.force_authenticate(user=user)
    manager, review, worker, outsider = clients
    began = datetime.now(timezone.utc)
    database = hub_application.state.storage.database
    member = HubPartnerMember.objects.get(user=reviewer, partner__hubdatasetengagement__pk=engagement_id)

    # Write side: the workflow before this check went through the instrumented views.
    recorded = set(HubAuditEvent.objects.filter(partner_id=member.partner_id).values_list("action", flat=True))
    assert {"partner.created", "engagement.created", "quota.person_changed", "job.assigned", "sprint.created"} <= recorded, recorded
    assigned = HubAuditEvent.objects.filter(action="job.assigned", job_id=job.pk).latest("at")
    assert assigned.actor_id == reviewer.pk and assigned.subject_id == annotator.pk
    assert assigned.detail["assignee"]["after"] == annotator.pk
    quota = HubAuditEvent.objects.filter(action="quota.person_changed", subject_id=annotator.pk).latest("at")
    assert quota.detail["max_active_jobs"] == {"before": None, "after": 1}, quota.detail

    # Sign-in history from Django's auth signals, with the attempted username on failures.
    annotator.set_password("audit-pass-123")
    annotator.save(update_fields=["password"])
    assert authenticate(username=annotator.username, password="wrong-password") is None
    browser = BrowserClient(REMOTE_ADDR="10.20.30.40")
    assert browser.login(username=annotator.username, password="audit-pass-123")
    failed = HubAuditEvent.objects.filter(action="auth.login_failed", subject_id=annotator.pk).latest("at")
    assert failed.actor_id is None and failed.target == annotator.username
    login = HubAuditEvent.objects.filter(action="auth.login", actor_id=annotator.pk).latest("at")
    assert login.category == "auth"

    # Append-only: the database refuses edits and early deletes, whichever code path tries.
    for statement in ("UPDATE engine_hubauditevent SET action='forged' WHERE id=%s",
                      "DELETE FROM engine_hubauditevent WHERE id=%s"):
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(statement, [login.pk])
        except Exception as error:
            assert "append-only" in str(error), error
        else:
            raise AssertionError(f"audit row changed: {statement}")
    hub_user = database.resolve_cvat_user(annotator.pk)
    assert hub_user is not None
    with database.comparison_connection() as hub:
        hub_row = hub.execute("INSERT INTO audit_log(actor_id,action,detail) VALUES (%s,'dataset.export_downloaded',%s) "
            "RETURNING audit_id", (hub_user.user_id, Jsonb({"filename": "audit.zip", "ip": "10.1.2.3"}))).fetchone()[0]
    try:
        with database.comparison_connection() as hub:
            hub.execute("UPDATE audit_log SET action='forged' WHERE audit_id=%s", (hub_row,))
    except Exception as error:
        assert "append-only" in str(error), error
    else:
        raise AssertionError("Hub audit_log row changed")

    with production_events() as events:
        # Rows from all four stores at one instant exercise the cross-source tie-break.
        tie = datetime.now(timezone.utc).replace(microsecond=123000) - timedelta(minutes=30)
        # The window is counted whole, so start from a quiet instant: earlier runs leave real events behind.
        while feed(manager, start=(tie - timedelta(seconds=1)).isoformat(), end=(tie + timedelta(seconds=1)).isoformat(),
                limit=1)["items"]:
            tie -= timedelta(seconds=5)
        seeded = [
            HubAuditEvent.objects.create(at=tie, category="workflow", action="quota.person_changed", actor_id=reviewer.pk,
                subject_id=annotator.pk, partner_id=member.partner_id, target="tie", ip="10.0.0.1"),
            HubAuditEvent.objects.create(at=tie, category="access", action="group.updated", actor_id=admin.pk,
                partner_id=member.partner_id, target="tie"),
        ]
        reviews = [HubFrameReviewEvent.objects.create(job=job, frame=0, fingerprint="0" * 64, decision=decision,
            reason="audit", actor_id=reviewer.pk, annotator_id=annotator.pk) for decision in ("rejected", "accepted")]
        HubFrameReviewEvent.objects.filter(pk__in=[row.pk for row in reviews]).update(created_at=tie)
        with database.comparison_connection() as hub:
            hub_tie = [hub.execute("INSERT INTO audit_log(at,actor_id,action,detail) VALUES (%s,%s,%s,%s) RETURNING audit_id",
                (tie, hub_user.user_id, action, Jsonb({"target": "tie"}))).fetchone()[0]
                for action in ("dataset.export_requested", "user.updated")]
        columns = ["timestamp", "scope", "source", "obj_name", "obj_id", "obj_val", "job_id", "task_id", "user_id",
                   "user_name", "count", "remote_addr", "payload"]
        events.insert("events", [
            [tie, "update:job", "server", "assignee", job.pk, str(annotator.pk), job.pk, None, reviewer.pk,
                reviewer.username, None, "10.9.9.9", '{"old_value": null, "user_agent": "pytest"}'],
            [tie, "create:shapes", "server", None, None, None, job.pk, None, annotator.pk, annotator.username, 3, None, "{}"],
            [tie, "send:working_time", "client", None, None, None, job.pk, None, annotator.pk, annotator.username, None, None,
                '{"working_time": 1000}'],
            [tie, "update:task", "server", "name", 999999, "x", 999999, None, stranger.pk, stranger.username, None, None, "{}"],
        ], column_names=columns)
        window = {"start": (tie - timedelta(seconds=1)).isoformat(), "end": (tie + timedelta(seconds=1)).isoformat()}
        try:
            everything = feed(manager, **window, limit=200)["items"]
            by_source = {}
            for item in everything:
                by_source.setdefault(item["source"], []).append(item)
            assert {key: len(rows) for key, rows in by_source.items()} == {"partner": 2, "review": 2, "hub": 2, "cvat": 3}, \
                [(item["source"], item["action"]) for item in everything]
            assert all(item["action"] != "send:working_time" for item in everything), "work time is not an audit action"
            assert [item["key"] for item in everything] == sorted((item["key"] for item in everything), reverse=True)
            cvat_update = next(item for item in everything if item["action"] == "update:job")
            assert cvat_update["detail"]["field"] == "assignee" and cvat_update["ip"] == "10.9.9.9"
            assert cvat_update["category"] == "workflow" and cvat_update["user_agent"] == "pytest"
            shapes = next(item for item in everything if item["action"] == "create:shapes")
            assert shapes["category"] == "labels" and shapes["detail"]["count"] == 3
            hub_entry = next(item for item in everything if item["action"] == "dataset.export_requested")
            assert hub_entry["actor_id"] == annotator.pk and hub_entry["category"] == "data"
            assert next(item for item in everything if item["action"] == "user.updated")["category"] == "access"
            assert {item["action"] for item in everything if item["source"] == "review"} == {"review.rejected", "review.accepted"}

            # One cursor walks all four stores without skipping or repeating rows that share an instant.
            for size in (1, 2, 4):
                assert every_page(manager, **window, limit=size) == [item["key"] for item in everything], size

            # Scopes: reviewer sees their people without addresses, annotator only rows about themselves.
            team = feed(review, **window, limit=200)["items"]
            # Partner-wide changes by the administrator (no person or job of theirs) stay with administrators.
            assert {item["key"] for item in team} == {item["key"] for item in everything
                if item["action"] not in ("update:task", "group.updated")}, [(item["source"], item["action"]) for item in team]
            assert all(item["ip"] is None and item["user_agent"] == "" for item in team)
            own = feed(worker, **window, limit=200)["items"]
            assert {item["action"] for item in own} == {"quota.person_changed", "review.rejected", "review.accepted",
                "create:shapes", "dataset.export_requested", "user.updated"}, [item["action"] for item in own]
            assert feed(outsider, **window, limit=200)["items"] == [
                item for item in feed(outsider, **window, limit=200)["items"] if item["actor_id"] == stranger.pk]
            assert all(item["action"] == "update:task" for item in feed(outsider, **window)["items"])
            HubPartnerMember.objects.filter(pk=member.pk).update(administrator=True)
            try:
                partner_view = feed(review, **window, limit=200)
                assert partner_view["scope"] == "partner"
                assert any(item["action"] == "group.updated" for item in partner_view["items"])
                assert any(item["ip"] == "10.0.0.1" for item in partner_view["items"])
            finally:
                HubPartnerMember.objects.filter(pk=member.pk).update(administrator=False)

            # Filters narrow every store the same way.
            assert {item["category"] for item in feed(manager, **window, category="review", limit=200)["items"]} == {"review"}
            assert {item["actor_id"] for item in feed(manager, **window, actor=annotator.pk, limit=200)["items"]} == {annotator.pk}
            assert all(item["job_id"] == job.pk for item in feed(manager, **window, job=job.pk, limit=200)["items"])
            recent = feed(manager, start=began.isoformat(), category="auth", limit=200)["items"]
            assert {"auth.login", "auth.login_failed"} <= {item["action"] for item in recent}
            assert manager.get(PATH, {"start": "2020-01-01T00:00:00Z", "end": "2022-01-01T00:00:00Z"}).status_code == 400
            assert manager.get(PATH, {"cursor": "not-a-cursor"}).status_code == 400
            people = review.get(f"{PATH}/people").data
            assert annotator.pk in {person["id"] for person in people} and stranger.pk not in {person["id"] for person in people}

            # Retention: a year-old row goes, recent rows stay, in both relational stores.
            expired = HubAuditEvent.objects.create(at=tie - timedelta(days=400), category="auth", action="auth.login",
                actor_id=annotator.pk)
            with database.comparison_connection() as hub:
                old_hub = hub.execute("INSERT INTO audit_log(at,actor_id,action) VALUES (%s,%s,'user.updated') RETURNING audit_id",
                    (tie - timedelta(days=400), hub_user.user_id)).fetchone()[0]
            purge_expired()
            assert not HubAuditEvent.objects.filter(pk=expired.pk).exists()
            assert HubAuditEvent.objects.filter(pk=seeded[0].pk).exists()
            with database.comparison_connection() as hub:
                assert hub.execute("SELECT count(*) FROM audit_log WHERE audit_id=ANY(%s)", ([old_hub, *hub_tie],)).fetchone()[0] == 2
            print("PASS: audit trail writes, sign-in history, append-only guard, four-store feed, cursor ties, scopes, filters and retention")
        finally:
            with audit_maintenance():
                HubAuditEvent.objects.filter(pk__in=[row.pk for row in seeded]).delete()
                HubAuditEvent.objects.filter(at__gte=began).delete()
            HubFrameReviewEvent.objects.filter(pk__in=[row.pk for row in reviews]).delete()
            with database.comparison_connection() as hub:
                hub.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
                hub.execute("DELETE FROM audit_log WHERE audit_id = ANY(%s)", ([hub_row, *hub_tie],))
                hub.execute("SELECT set_config('dataset_hub.audit_maintenance', 'off', false)")
