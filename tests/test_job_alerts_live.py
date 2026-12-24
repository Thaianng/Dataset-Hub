"""Jobs finished by a script, an AI browser or an agent are listed for Hub administrators, and nothing else changes."""
import os
import random
from datetime import timedelta
from uuid import uuid4

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
import django

django.setup()

import clickhouse_connect
import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import caches
from django.utils import timezone
from rest_framework.test import APIClient

from cvat.apps.dataset_hub import job_alerts
from cvat.apps.dataset_hub.merge_cvat_labels import hub_storage
from cvat.apps.engine.models import (
    Data, HubAnnotationPartner, HubFrameReviewEvent, HubJobAlert, HubPartnerMember, HubWorkNotification, Job, Segment, Task,
)
from storage_api.app import app as hub_application

CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"
ANTIGRAVITY = CHROME + " Antigravity/2.36.0"
URL = "/api/dataset-hub/v1/job-alerts"


class Desk:
    """People, ten-image jobs and the events the page and the server would have sent."""

    def __init__(self):
        config = settings.CLICKHOUSE["events"]
        self.events = clickhouse_connect.get_client(host=config["HOST"], port=config["PORT"], database=config["NAME"],
            username=config["USER"], password=config["PASSWORD"])
        # A quiet day long ago keeps other tests' events out of the window.
        self.start = timezone.now() - timedelta(days=random.randint(100, 300), minutes=random.randint(0, 1400))
        self.partner = HubAnnotationPartner.objects.create(name=f"alerts-{uuid4().hex[:10]}")
        self.annotator, self.colleague = self.member(), self.member()
        self.reviewer = self.member(reviewer=True)
        self.administrator = self.account(is_admin=True)
        self.jobs = []

    def account(self, is_admin):
        user = get_user_model().objects.create_user(username=f"alerts-{uuid4().hex[:10]}")
        with hub_application.state.storage.database.comparison_connection() as db:
            db.execute("""INSERT INTO users(user_id,display_name,api_key_hash,is_admin,is_annotator,cvat_user_id)
                VALUES(%s,%s,%s,%s,%s,%s)""", (uuid4(), user.username, uuid4().hex if is_admin else None,
                is_admin, not is_admin, user.pk))
        return user

    def member(self, reviewer=False):
        user = self.account(is_admin=False)
        HubPartnerMember.objects.create(partner=self.partner, user=user, reviewer=reviewer)
        return user

    def job(self, stage="validation", state="new"):
        data = Data.objects.create(size=10, stop_frame=9, image_quality=70)
        task = Task.objects.create(name="alerts", data=data, mode="annotation")
        segment = Segment.objects.create(task=task, start_frame=0, stop_frame=9)
        self.jobs.append(Job.objects.create(segment=segment, stage=stage, state=state))
        return self.jobs[-1]

    def send(self, user, job, minute, scope, source="client", obj_name=None, obj_val=None, payload="{}", count=None, times=1):
        self.events.insert("events", [[scope, obj_name, obj_val, source, self.start + timedelta(minutes=minute),
            job.pk, user.pk, user.username, payload, count]] * times, column_names=[
            "scope", "obj_name", "obj_val", "source", "timestamp", "job_id", "user_id", "user_name", "payload", "count"])

    def click(self, user, job, minute, times, focused=True):
        self.send(user, job, minute, "click:element", payload=f'{{"is_active": {str(focused).lower()}}}', times=times)

    def overwrite(self, user, job, minute, labels, one_request=True):
        """Replace labels the way a PUT is recorded, or as the page does it, with a request for each half."""
        for half, scope in enumerate(("delete:shapes", "create:shapes")):
            request = f"{minute}" if one_request else f"{minute}-{half}"
            self.send(user, job, minute, scope, "server", count=labels, payload=f'{{"request": {{"id": "{request}"}}}}')

    def give_back(self, user, job, minute):
        self.send(user, job, minute, "update:job", "server", "stage", "annotation")

    def look(self, user, job, minute, images):
        """Open the job and move through this many of its images, the first included."""
        self.send(user, job, minute, "load:job")
        for frame in range(1, images):
            self.send(user, job, minute, "change:frame", payload=f'{{"from": {frame - 1}, "to": {frame}}}')

    def finish(self, user, job, minute, agent=CHROME, approve=False):
        name, value = ("stage", "acceptance") if approve else ("workflow", "submitted")
        self.send(user, job, minute, "update:job", "server", name, value,
            f'{{"frames": 10, "request": {{"id": "1", "user_agent": "{agent}"}}}}')

    def accept(self, user, job, frames):
        HubFrameReviewEvent.objects.bulk_create([HubFrameReviewEvent(job=job, frame=frame, fingerprint="", decision="accepted",
            reason="", actor_id=user.pk) for frame in range(frames)])

    def check(self, end=60):
        return {(row.job_id, row.user_id): row for row in job_alerts.check_window(self.start, self.start + timedelta(minutes=end))}


@pytest.fixture
def desk():
    assert settings.DATABASES["default"]["NAME"] == "partner_review_cvat_test"
    hub_application.state.storage = hub_storage()
    desk = Desk()
    yield desk
    desk.events.command("DELETE FROM events WHERE job_id IN {jobs:Array(UInt64)}", parameters={"jobs": [job.pk for job in desk.jobs]})
    Task.objects.filter(segment__job__in=desk.jobs).delete()


@pytest.mark.parametrize(("actions", "images", "agent", "expected"), [
    (0, 10, CHROME, ["no_activity"]), (0, 10, "node", ["no_activity", "script"]), (40, 10, "curl/8.7.1", ["script"]),
    (40, 10, ANTIGRAVITY, ["ai_browser"]), (0, 10, ANTIGRAVITY, ["no_activity", "ai_browser"]),
    (3, 10, CHROME, []), (40, 10, CHROME + " OPR/142.0.0.0", []), (0, 0, CHROME, []), (3, 10, "", []),
])
def test_signs(actions, images, agent, expected):
    assert job_alerts.reasons_for(actions, images, agent) == expected


def test_submissions(desk):
    looked, unopened, scripted, driven, few, late = (desk.job() for _ in range(6))
    desk.look(desk.annotator, looked, 1, 10)
    desk.look(desk.annotator, few, 1, 3)  # careless, but a person
    desk.look(desk.annotator, driven, 1, 10)
    desk.look(desk.colleague, unopened, 1, 10)  # somebody else looking is not this person looking
    for job in (looked, unopened, few, late):
        desk.finish(desk.annotator, job, 5)
    desk.finish(desk.annotator, scripted, 5, agent="python-requests/2.34.2")
    desk.finish(desk.annotator, driven, 5, agent=ANTIGRAVITY)
    desk.look(desk.annotator, late, 30, 10)  # opened only long after submitting
    found = {job: row for (job, _), row in desk.check().items()}
    assert {job: row.reasons for job, row in found.items()} == {
        unopened.pk: ["no_activity"], scripted.pk: ["no_activity", "script"], driven.pk: ["ai_browser"], late.pk: ["no_activity"]}
    assert (found[driven.pk].opened, found[driven.pk].images, found[driven.pk].actions) == (10, 10, 10)
    assert desk.check() == {}, "checking the same window again adds nothing"

    HubJobAlert.objects.filter(job=driven).update(resolved_at=timezone.now(), resolved_by=desk.administrator.pk)
    assert desk.check() == {}, "a warning that was looked at does not come back"
    desk.finish(desk.annotator, driven, 40, agent=ANTIGRAVITY)
    assert [row.job_id for row in desk.check().values()] == [driven.pk], "submitting again the same way is a new warning"


def test_software_driving_an_ordinary_browser(desk):
    unfocused, person, long, overwritten, cleared, saved, small = (desk.job() for _ in range(7))
    for job in (unfocused, person, long, overwritten, cleared, saved, small):
        desk.look(desk.annotator, job, 1, 10)
    desk.click(desk.annotator, unfocused, 2, 10, focused=False)
    desk.click(desk.annotator, person, 2, 30)
    desk.click(desk.annotator, person, 2, 4, focused=False)
    desk.click(desk.annotator, long, 2, 120)
    desk.click(desk.annotator, long, 2, 6, focused=False)  # one in twenty-one
    desk.click(desk.colleague, person, 2, 10, focused=False)  # somebody else's window
    for minute in (2, 3):
        desk.overwrite(desk.annotator, overwritten, minute, 200)
        desk.overwrite(desk.annotator, saved, minute, 200, one_request=False)
        desk.overwrite(desk.annotator, small, minute, 5)
    desk.overwrite(desk.annotator, cleared, 2, 200)  # "remove all" and drawing again, once
    for job in (unfocused, person, long, overwritten, cleared, saved, small):
        desk.finish(desk.annotator, job, 5)
    assert {job: row.reasons for (job, _), row in desk.check().items()} == {
        unfocused.pk: ["unfocused"], overwritten.pk: ["overwritten"]}
    assert desk.check() == {}


def test_reviewers_leave_the_same_traces(desk):
    job, returned = desk.job("acceptance"), desk.job("annotation", "rejected")
    for each in (job, returned):
        desk.accept(desk.reviewer, each, 10)
        desk.look(desk.reviewer, each, 1, 10)
        desk.click(desk.reviewer, each, 2, 10, focused=False)
        desk.finish(desk.reviewer, each, 5, approve=True)
    assert {key: (row.role, row.reasons) for key, row in desk.check().items()} == {
        (job.pk, desk.reviewer.pk): ("reviewer", ["unfocused"])}


def test_a_returned_job_starts_clean(desk):
    honest, again = desk.job(), desk.job()
    for job in (honest, again):
        desk.look(desk.annotator, job, 1, 10)
        desk.click(desk.annotator, job, 2, 10, focused=False)
        for minute in (2, 3):
            desk.overwrite(desk.annotator, job, minute, 200)
        desk.finish(desk.annotator, job, 5)
        desk.give_back(desk.reviewer, job, 20)
        desk.click(desk.annotator, job, 30, 12, focused=job is honest)
        desk.finish(desk.annotator, job, 35)
    assert {job: row.reasons for (job, _), row in desk.check(end=10).items()} == {
        honest.pk: ["unfocused", "overwritten"], again.pk: ["unfocused", "overwritten"]}
    HubJobAlert.objects.filter(job__in=[honest, again]).update(resolved_at=timezone.now())
    assert {job: row.reasons for (job, _), row in desk.check().items()} == {again.pk: ["unfocused"]}


def test_warnings_about_careless_people_from_the_first_day_make_way(desk):
    person, script = desk.job(), desk.job()
    for job, agent, reasons in ((person, CHROME, ["few_opened"]), (script, "node", ["few_opened", "script"])):
        desk.look(desk.annotator, job, 1, 3)
        desk.finish(desk.annotator, job, 5, agent=agent)
        HubJobAlert.objects.create(job=job, user_id=desk.annotator.pk, user_name="-", role="annotator", reasons=reasons,
            actions=3, opened=3, images=10, finished_at=desk.start + timedelta(minutes=5))
    job_alerts.close_decided()
    desk.check()
    rows = {row.job_id: row for row in HubJobAlert.objects.filter(job__in=[person, script])}
    assert rows[person.pk].resolved_at is not None and rows[script.pk].resolved_at is None
    assert rows[script.pk].reasons == ["script"] and len(rows) == 2
    assert desk.check() == {}


def test_a_transferred_job_names_who_submitted_it_first(desk):
    job = desk.job()
    desk.look(desk.colleague, job, 1, 10)
    desk.finish(desk.colleague, job, 2)
    desk.finish(desk.annotator, job, 11)
    found = desk.check()
    assert list(found) == [(job.pk, desk.annotator.pk)] and found[job.pk, desk.annotator.pk].submitted_before_by == desk.colleague.pk


def test_approvals_count_only_the_images_the_reviewer_approved(desk):
    blind, shared, careful, returned = (desk.job("acceptance") for _ in range(4))
    for job, frames in ((blind, 10), (shared, 2), (careful, 10), (returned, 10)):
        desk.accept(desk.reviewer, job, frames)
    desk.look(desk.reviewer, shared, 1, 2)
    desk.look(desk.reviewer, careful, 1, 10)
    for job in (blind, shared, careful, returned):
        desk.finish(desk.reviewer, job, 5, approve=True)
    Job.objects.filter(pk=returned.pk).update(stage="annotation", state="rejected")
    found = desk.check()
    assert {key: (row.role, row.reasons) for key, row in found.items()} == {
        (blind.pk, desk.reviewer.pk): ("reviewer", ["no_activity"])}


def test_silence_from_every_page_is_a_broken_report_not_a_verdict(desk):
    job = desk.job()
    desk.finish(desk.annotator, job, 5)
    with pytest.raises(RuntimeError):
        desk.check()
    assert not HubJobAlert.objects.filter(job=job).exists()
    desk.look(desk.colleague, job, 6, 2)
    assert list(desk.check()) == [(job.pk, desk.annotator.pk)]


def test_administrators_hear_once_and_handle_the_list(desk, monkeypatch):
    monkeypatch.setattr(job_alerts, "CURSOR", f"test:{uuid4().hex}")
    client = caches["default"]._cache.get_client(None, write=True)
    now = timezone.now()
    desk.start = now - timedelta(minutes=70)
    client.set(job_alerts.CURSOR, desk.start.timestamp())
    jobs = [desk.job() for _ in range(3)]
    desk.look(desk.colleague, jobs[0], 1, 1)
    for job in jobs:
        desk.finish(desk.annotator, job, 5)
    recent = desk.job()
    desk.finish(desk.annotator, recent, 66)
    try:
        job_alerts.check_finished_jobs(now)
        job_alerts.check_finished_jobs(now)
    finally:
        client.delete(job_alerts.CURSOR)
    notes = HubWorkNotification.objects.filter(kind="job_flagged", actor=desk.annotator)
    assert [note.message for note in notes.filter(recipient=desk.administrator)] == [
        f"{desk.annotator.username} nộp 3 job cần kiểm tra: không mở job"]
    assert not notes.filter(recipient__in=[desk.annotator, desk.reviewer]).exists(), "partners are not told"
    assert set(HubJobAlert.objects.filter(user_id=desk.annotator.pk).values_list("job_id", flat=True)) == {job.pk for job in jobs}, \
        "a job finished minutes ago waits until its page actions arrived"

    def mine(resolved):
        rows, offset = [], 0
        while True:
            page = api.get(URL, {"resolved": resolved, "offset": offset}).json()
            rows += page["items"]
            offset += job_alerts.PAGE
            if offset >= page["total"]:
                return [row for row in rows if row["user_id"] == desk.annotator.pk]

    api = APIClient(HTTP_USER_AGENT=CHROME)
    for outsider in (desk.annotator, desk.reviewer):
        api.force_authenticate(outsider)
        assert api.get(URL).status_code == 403 and api.post(URL + "/resolve", {"ids": [1]}, format="json").status_code == 403
    api.force_authenticate(desk.administrator)
    rows = mine(False)
    assert {row["job_id"] for row in rows} == {job.pk for job in jobs} and {row["name"] for row in rows} == {desk.annotator.username}
    assert api.post(URL + "/resolve", {"ids": []}, format="json").status_code == 400
    assert api.post(URL + "/resolve", {"ids": [rows[0]["id"]]}, format="json").json() == {"resolved": 1}
    Job.objects.filter(pk=rows[1]["job_id"]).update(stage="annotation", state="rejected")
    job_alerts.close_decided()
    assert [row["job_id"] for row in mine(False)] == [rows[2]["job_id"]]
    assert {row["job_id"]: row["resolved_by"] for row in mine(True)} == {
        rows[0]["job_id"]: desk.administrator.username, rows[1]["job_id"]: None}
    assert Job.objects.get(pk=rows[2]["job_id"]).stage == "validation", "a warning never moves a job"
