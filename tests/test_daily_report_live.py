"""End-of-day engagement report: schedule, single send per day, retry, and settings validation.

Mail goes to an in-test SMTP sink, so these checks exercise the real SMTP backend without
leaving the container. report_figures itself is checked against the engagement page in
partner_statistics_checks.py (test_partner_frame_review_live.py).
"""

import os
import socket
import socketserver
import threading
from datetime import date, datetime, time
from email import message_from_bytes
from email.header import decode_header, make_header
from uuid import uuid4

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from cvat.apps.dataset_hub import daily_report
from cvat.apps.dataset_hub.daily_report import (
    REPORT_TIMEZONE, ReportFigures, claim_report, due_report_ids, number, percent, report_html, report_text,
    send_due_reports,
)
from cvat.apps.engine.models import HubAnnotationPartner, HubDatasetEngagement, HubEngagementReport


class Sink(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), SinkHandler)
        self.messages: list[tuple[list[str], bytes]] = []


class SinkHandler(socketserver.StreamRequestHandler):
    """Just enough SMTP for smtplib: no STARTTLS, no AUTH."""

    def handle(self) -> None:
        def reply(line: str) -> None:
            self.wfile.write(line.encode() + b"\r\n")

        reply("220 sink")
        recipients: list[str] = []
        while line := self.rfile.readline():
            command = line.decode().strip()
            verb = command.upper()
            if verb.startswith(("EHLO", "HELO")):
                reply("250 sink")
            elif verb.startswith("MAIL FROM"):
                recipients = []
                reply("250 ok")
            elif verb.startswith("RCPT TO"):
                recipients.append(command.split(":", 1)[1].strip(" <>"))
                reply("250 ok")
            elif verb == "DATA":
                reply("354 go ahead")
                body = []
                while (chunk := self.rfile.readline()) != b".\r\n":
                    body.append(chunk)
                self.server.messages.append((recipients, b"".join(body)))
                reply("250 queued")
            elif verb == "QUIT":
                reply("221 bye")
                return
            else:
                reply("250 ok")


FIGURES = ReportFigures(dataset_name="label-30k <test>", partner_name="NMS", report_date=date(2026, 12, 9),
    total=30000, labeled=12345, accepted=9000, rejected=1000, annotators=450, active_annotators=300,
    today_labeled=2100, today_accepted=1500, today_rejected=120, today_active_annotators=210)


def local(day: int, hour: int, minute: int) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=REPORT_TIMEZONE)


@pytest.fixture
def sink(monkeypatch):
    server = Sink()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("SMTP_PORT", str(server.server_address[1]))
    monkeypatch.setenv("SMTP_TLS", "none")
    monkeypatch.setenv("SMTP_USER", "")
    monkeypatch.setenv("SMTP_PASS", "")
    monkeypatch.setenv("MAIL_FROM", "hub@example.test")
    monkeypatch.setattr(daily_report, "report_figures", lambda database, engagement, now: FIGURES)
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def engagement():
    users = get_user_model().objects
    recipient = users.create_user(username=f"report-{uuid4().hex[:10]}", email=f"{uuid4().hex[:8]}@example.test")
    silent = users.create_user(username=f"report-{uuid4().hex[:10]}", email="")
    partner = HubAnnotationPartner.objects.create(name=f"Report {uuid4().hex[:8]}")
    created = HubDatasetEngagement.objects.create(dataset_id=uuid4(), partner=partner, created_by=recipient.pk,
        max_active_jobs=3, max_rejections=3)
    report = HubEngagementReport.objects.create(engagement=created, send_at=time(18, 0))
    report.recipients.set([recipient])
    yield report, recipient, silent
    HubEngagementReport.objects.filter(pk=report.pk).delete()
    created.delete()
    partner.delete()
    recipient.delete()
    silent.delete()


def test_numbers_and_percentages_read_the_vietnamese_way() -> None:
    assert number(30000) == "30.000"
    assert percent(1, 3) == "33,3%" and percent(0, 0) == "—"
    html = report_html(FIGURES)
    assert "label-30k &lt;test&gt;" in html and "<test>" not in html
    text = report_text(FIGURES)
    for expected in ["Đã gán nhãn: 12.345 (41,1%) · hôm nay: 2.100", "Đối tác đã duyệt (đạt): 9.000 (30,0%)",
                     "Bị từ chối (trả sửa): 1.000 (3,3%)", "Tỉ lệ đạt trên số đối tác đã kiểm tra: 9.000/10.000 (90,0%)",
                     "Annotator đã hoạt động: 300/450 (66,7%) · hôm nay: 210"]:
        assert expected in text, text


def test_report_is_sent_once_per_day_after_its_time(sink, engagement) -> None:
    report, recipient, _ = engagement
    assert report.pk not in due_report_ids(local(9, 17, 59))
    send_due_reports(None, local(9, 17, 59))
    assert sink.messages == []

    send_due_reports(None, local(9, 18, 1))
    assert len(sink.messages) == 1
    recipients, raw = sink.messages[0]
    assert recipients == [recipient.email]
    message = message_from_bytes(raw)
    assert str(make_header(decode_header(message["Subject"]))) == \
        "[Dataset Hub] Báo cáo gán nhãn label-30k <test> - 09/12/2026"
    assert {part.get_content_type() for part in message.walk()} >= {"text/plain", "text/html"}
    report.refresh_from_db()
    assert (report.last_sent_on, report.last_error, report.claimed_at) == (date(2026, 12, 9), "", None)

    send_due_reports(None, local(9, 23, 30))
    assert len(sink.messages) == 1, "a second poll the same day must not resend"
    send_due_reports(None, local(10, 18, 0))
    assert len(sink.messages) == 2


def test_recipients_are_accounts_so_a_changed_email_is_used_next_time(sink, engagement) -> None:
    """Settings keep the account, not its address: an email changed in the profile or on the
    admin accounts page receives the next report without touching the report settings."""
    report, recipient, _ = engagement
    send_due_reports(None, local(9, 18, 1))
    assert sink.messages[-1][0] == [recipient.email]

    own = APIClient()
    own.force_authenticate(user=recipient)
    changed = f"changed-{uuid4().hex[:6]}@example.test"
    assert own.put("/api/dataset-hub/v1/profile/email", {"email": changed}, format="json").status_code == 200
    send_due_reports(None, local(10, 18, 1))
    assert sink.messages[-1][0] == [changed]

    staff = APIClient()
    staff.force_authenticate(user=get_user_model().objects.filter(is_superuser=True, is_active=True).first())
    by_admin = f"admin-set-{uuid4().hex[:6]}@example.test"
    assert staff.patch(f"/api/dataset-hub/accounts/{recipient.pk}", {"email": by_admin},
                       format="json").status_code == 200
    send_due_reports(None, local(11, 18, 1))
    assert sink.messages[-1][0] == [by_admin]
    assert len(sink.messages) == 3


def test_only_one_process_wins_the_claim(sink, engagement) -> None:
    report, _, _ = engagement
    now = local(9, 18, 5)
    assert claim_report(report.pk, now) is True
    assert claim_report(report.pk, now) is False


def test_failed_send_is_recorded_and_retried_after_a_pause(sink, engagement, monkeypatch) -> None:
    report, _, _ = engagement
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        closed_port = probe.getsockname()[1]
    monkeypatch.setenv("SMTP_PORT", str(closed_port))
    send_due_reports(None, local(9, 18, 0))
    report.refresh_from_db()
    assert report.last_sent_on is None and "ConnectionRefusedError" in report.last_error, report.last_error

    monkeypatch.setenv("SMTP_PORT", str(sink.server_address[1]))
    send_due_reports(None, local(9, 18, 5))
    assert sink.messages == [], "retry waits out the pause instead of hammering the mail server"
    send_due_reports(None, local(9, 18, 16))
    assert len(sink.messages) == 1
    report.refresh_from_db()
    assert report.last_error == "" and report.last_sent_on == date(2026, 12, 9)


def test_disabled_or_closed_engagements_are_not_due(sink, engagement) -> None:
    report, _, _ = engagement
    HubEngagementReport.objects.filter(pk=report.pk).update(enabled=False)
    assert report.pk not in due_report_ids(local(9, 19, 0))
    HubEngagementReport.objects.filter(pk=report.pk).update(enabled=True)
    HubDatasetEngagement.objects.filter(pk=report.pk).update(closed_at=local(9, 12, 0))
    assert report.pk not in due_report_ids(local(9, 19, 0))
    assert claim_report(report.pk, local(9, 19, 0)) is False


def test_settings_accept_only_active_recipients_with_email(engagement, monkeypatch) -> None:
    report, recipient, silent = engagement
    admin = get_user_model().objects.filter(is_superuser=True, is_active=True).first()
    client = APIClient()
    client.force_authenticate(user=admin)
    path = f"/api/dataset-hub/v1/engagements/{report.pk}/daily-report"
    rejected = client.put(path, {"enabled": True, "send_at": "17:30", "recipient_ids": [recipient.pk, silent.pk]},
        format="json")
    assert rejected.status_code == 400 and str(silent.pk) in str(rejected.data), rejected.data
    empty = client.put(path, {"enabled": True, "send_at": "17:30", "recipient_ids": []}, format="json")
    assert empty.status_code == 400, empty.data
    saved = client.put(path, {"enabled": True, "send_at": "17:30", "recipient_ids": [recipient.pk]}, format="json")
    assert saved.status_code == 200, saved.data
    assert (saved.data["send_at"], saved.data["recipient_ids"]) == ("17:30", [recipient.pk])
    assert {"id": silent.pk, "username": silent.username, "email": ""} in saved.data["candidates"]

    from cvat.apps.dataset_hub import daily_report_views
    monkeypatch.setattr(daily_report_views, "administrator", lambda request: False)
    outsider = APIClient()
    outsider.force_authenticate(user=silent)
    assert outsider.get(path).status_code == 403
    assert outsider.post(f"{path}/send").status_code == 403


def test_account_email_edit_updates_cvat_and_allauth() -> None:
    from allauth.account.models import EmailAddress

    admin = get_user_model().objects.filter(is_superuser=True, is_active=True).first()
    person = get_user_model().objects.create_user(username=f"email-{uuid4().hex[:10]}", email="old@example.test")
    EmailAddress.objects.create(user=person, email="old@example.test", verified=True, primary=True)
    client = APIClient()
    client.force_authenticate(user=admin)
    path = f"/api/dataset-hub/accounts/{person.pk}"
    try:
        assert client.patch(path, {"email": "not-an-address"}, format="json").status_code == 400
        assert client.patch(path, {"email": "new@example.test"}, format="json").status_code == 200
        person.refresh_from_db()
        assert person.email == "new@example.test"
        assert list(EmailAddress.objects.filter(user=person).values_list("email", "primary")) == \
            [("new@example.test", True)]
        assert client.patch(path, {"email": ""}, format="json").status_code == 200
        person.refresh_from_db()
        assert person.email == "" and not EmailAddress.objects.filter(user=person).exists()
    finally:
        EmailAddress.objects.filter(user=person).delete()
        person.delete()


def test_mail_settings_drop_pasted_invisible_padding(monkeypatch) -> None:
    from cvat.apps.dataset_hub.daily_report import mail_setting

    monkeypatch.setenv("SMTP_PASS", " secret%value ⁠")
    monkeypatch.setenv("SMTP_PORT", "587            ")
    assert mail_setting("SMTP_PASS") == "secret%value", "only invisible padding goes; real characters stay"
    assert mail_setting("SMTP_PORT") == "587"


def test_users_change_their_own_email_but_never_to_an_address_in_use() -> None:
    from allauth.account.models import EmailAddress
    from cvat.apps.engine.models import HubAuditEvent

    users = get_user_model().objects
    person = users.create_user(username=f"own-email-{uuid4().hex[:8]}", email="")
    taken = users.create_user(username=f"taken-{uuid4().hex[:8]}", email=f"Taken-{uuid4().hex[:6]}@example.test")
    retired = users.create_user(username=f"retired-{uuid4().hex[:8]}", email=f"retired-{uuid4().hex[:6]}@example.test",
                                is_active=False)
    client = APIClient()
    client.force_authenticate(user=person)
    path = "/api/dataset-hub/v1/profile/email"
    try:
        assert APIClient().put(path, {"email": "x@example.test"}, format="json").status_code in (401, 403)
        assert client.put(path, {"email": "not-an-address"}, format="json").status_code == 400
        clash = client.put(path, {"email": taken.email.upper()}, format="json")
        assert clash.status_code == 400 and "đã được tài khoản khác sử dụng" in str(clash.data), clash.data
        person.refresh_from_db()
        assert person.email == ""

        mine = f"mine-{uuid4().hex[:6]}@example.test"
        assert client.put(path, {"email": mine}, format="json").data == {"email": mine}
        person.refresh_from_db()
        assert person.email == mine
        assert HubAuditEvent.objects.filter(action="user.email_changed", subject_id=person.pk).exists()
        # A disabled account's old address can be reused.
        assert client.put(path, {"email": retired.email}, format="json").status_code == 200

        admin = users.filter(is_superuser=True, is_active=True).first()
        staff = APIClient()
        staff.force_authenticate(user=admin)
        assert staff.patch(f"/api/dataset-hub/accounts/{person.pk}", {"email": taken.email},
                           format="json").status_code == 400, "the admin page obeys the same rule"
    finally:
        for account in (person, taken, retired):
            EmailAddress.objects.filter(user=account).delete()
            account.delete()
