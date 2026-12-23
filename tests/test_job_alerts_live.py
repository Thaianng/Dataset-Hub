"""Jobs finished without visibly looking at the images are listed for Hub administrators, and nothing else changes."""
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

    def send(self, user, job, minute, scope, source="client", obj_name=None, obj_val=None, payload="{}"):
        self.events.insert("events", [[scope, obj_name, obj_val, source, self.start + timedelta(minutes=minute),
            job.pk, user.pk, user.username, payload]], column_names=[
            "scope", "obj_name", "obj_val", "source", "timestamp", "job_id", "user_id", "user_name", "payload"])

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


@pytest.mark.parametrize(("actions", "opened", "images", "scripted", "expected"), [
    (0, 0, 10, False, ["no_activity"]), (0, 0, 10, True, ["no_activity", "script"]), (3, 4, 10, False, ["few_opened"]),
    (3, 5, 10, False, []), (40, 10, 10, True, ["script"]), (3, 1, 3, False, []), (0, 0, 0, False, []),
])
def test_signs(actions, opened, images, scripted, expected):
    assert job_alerts.reasons_for(actions, opened, images, scripted) == expected


def test_submissions(desk):
    looked, unopened, scripted, few, late = (desk.job() for _ in range(5))
    desk.look(desk.annotator, looked, 1, 10)
    desk.look(desk.annotator, few, 1, 3)
    desk.look(desk.colleague, unopened, 1, 10)  # somebody else looking is not this person looking
    for job in (looked, unopened, few, late):
        desk.finish(desk.annotator, job, 5)
    desk.finish(desk.annotator, scripted, 5, agent="python-requests/2.34.2")
    desk.look(desk.annotator, late, 30, 10)  # opened only long after submitting
    found = {job: row for (job, _), row in desk.check().items()}
    assert {job: row.reasons for job, row in found.items()} == {
        unopened.pk: ["no_activity"], scripted.pk: ["no_activity", "script"], few.pk: ["few_opened"], late.pk: ["no_activity"]}
    assert (found[few.pk].opened, found[few.pk].images, found[few.pk].actions) == (3, 10, 3)
    assert desk.check() == {}, "checking the same window again adds nothing"

    HubJobAlert.objects.filter(job=few).update(resolved_at=timezone.now(), resolved_by=desk.administrator.pk)
    assert desk.check() == {}, "a warning that was looked at does not come back"
    desk.finish(desk.annotator, few, 40)
    assert [row.job_id for row in desk.check().values()] == [few.pk], "submitting again the same way is a new warning"


def test_a_transferred_job_names_who_submitted_it_first(desk):
    job = desk.job()
    desk.look(desk.colleague, job, 1, 10)
    desk.finish(desk.colleague, job, 2)
    desk.look(desk.annotator, job, 10, 1)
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
