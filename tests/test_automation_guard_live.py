"""Partner and annotator accounts use a browser: scripts, tokens, AI browsers and bulk image reads are stopped."""
import base64
import os
import time
from io import BytesIO
from uuid import uuid4

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
import django

django.setup()

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from cvat.apps.access_tokens.models import AccessToken
from cvat.apps.dataset_hub import viewing_guard
from cvat.apps.dataset_hub.automation_guard import ACTION, automated_client, declared_agent
from cvat.apps.dataset_hub.merge_cvat_labels import hub_storage
from cvat.apps.engine.models import HubAnnotationPartner, HubAuditEvent, HubPartnerMember, HubWorkNotification, Job
from storage_api.app import app as hub_application

CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"
PASSWORD = "Guard-check-2026"


@pytest.mark.parametrize(("user_agent", "automated"), [
    (CHROME, False),
    (CHROME + " Edg/159.0.0.0", False),
    (CHROME + " OPR/142.0.0.0", False),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:162.0) Gecko/20100101 Firefox/162.0", False),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/27.2 Mobile/15E148 Safari/604.1", False),
    ("Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 Chrome/150.0.0.0 Mobile Safari/537.36 Zalo android/1 ZaloTheme/light ZaloLanguage/vi", False),
    (CHROME + " Antigravity/2.36.0", True),
    (CHROME + " PerchAI/1.0", True),
    (CHROME.replace("Chrome/", "HeadlessChrome/"), True),
    ("python-requests/2.34.2", True), ("curl/8.7.1", True), ("node", True), ("", True),
])
def test_clients_that_name_themselves(user_agent, automated):
    assert automated_client(user_agent) is automated


@pytest.mark.parametrize(("headers", "agent"), [
    ({}, None),
    ({"HTTP_SEC_CH_UA": '"Google Chrome";v="159", "Chromium";v="159", "Not_A Brand";v="24"'}, None),
    ({"HTTP_SEC_CH_UA": '"Microsoft Edge";v="159", "Chromium";v="159", "Not_A Brand";v="24"'}, None),
    ({"HTTP_SEC_CH_UA": '"CocCoc";v="152", "Chromium";v="146", "Not_A Brand";v="24"'}, None),
    ({"HTTP_SIGNATURE_INPUT": 'sig1=("@authority");created=1766480000;tag="payments"'}, None),
    ({"HTTP_SIGNATURE_AGENT": '"https://chatgpt.com"'}, '"https://chatgpt.com"'),
    ({"HTTP_SIGNATURE_AGENT": 'sig1="https://agent.example"'}, 'sig1="https://agent.example"'),
    ({"HTTP_SIGNATURE_INPUT": 'sig1=("@authority");created=1766480000;tag="web-bot-auth"'}, "web-bot-auth"),
    ({"HTTP_SEC_CH_UA": '"HeadlessChrome";v="159"'}, '"HeadlessChrome";v="159"'),
])
def test_agents_that_look_like_chrome_but_declare_themselves(headers, agent):
    assert declared_agent(headers) == agent


@pytest.fixture
def people():
    """An annotator who owns a readable job, the same annotator's partner, and a Hub administrator."""
    from django.conf import settings
    assert settings.DATABASES["default"]["NAME"] == "partner_review_cvat_test"
    hub_application.state.storage = storage = hub_storage()
    suffix = uuid4().hex[:10]
    users = get_user_model().objects
    annotator = users.create_user(username=f"guard-a-{suffix}", password=PASSWORD)
    administrator = users.create_user(username=f"guard-h-{suffix}", password=PASSWORD)
    with storage.database.comparison_connection() as db:
        for user, is_admin, is_annotator in ((annotator, False, True), (administrator, True, False)):
            db.execute("""INSERT INTO users(user_id,display_name,api_key_hash,is_admin,is_annotator,cvat_user_id)
                VALUES(%s,%s,%s,%s,%s,%s)""", (uuid4(), user.username, uuid4().hex if is_admin else None,
                is_admin, is_annotator, user.pk))
    HubPartnerMember.objects.create(partner=HubAnnotationPartner.objects.create(name=f"guard-{suffix}"),
        user=annotator, reviewer=False)
    yield annotator, administrator
    viewing_guard._redis().hdel(viewing_guard.LOCKS, str(annotator.pk))
    viewing_guard._redis().delete(*viewing_guard._keys(annotator.pk))


def signed_in(user, user_agent=CHROME):
    client = APIClient(HTTP_USER_AGENT=user_agent)
    response = client.post("/api/auth/login", {"username": user.username, "password": PASSWORD}, format="json")
    return client, response


def test_scripts_cannot_sign_in_or_reuse_a_browser_session(people):
    annotator, administrator = people
    client, response = signed_in(annotator, "python-requests/2.34.2")
    assert response.status_code == 403 and "trình duyệt" in response.json()["detail"]
    assert client.get("/api/users/self", HTTP_USER_AGENT=CHROME).status_code == 401, "the refused login leaves no session"

    client, response = signed_in(annotator)
    assert response.status_code == 200 and client.get("/api/users/self").status_code == 200
    for tool in ("node", CHROME + " Antigravity/2.36.0"):
        assert client.get("/api/users/self", HTTP_USER_AGENT=tool).status_code == 403
    assert client.get("/api/users/self").status_code == 200, "the browser session itself keeps working"

    script, response = signed_in(administrator, "python-requests/2.34.2")
    assert response.status_code == 200 and script.get("/api/users/self").status_code == 200, "Hub staff may use scripts"

    rows = HubAuditEvent.objects.filter(action=ACTION, actor_id=annotator.pk)
    assert sorted(rows.values_list("detail__method", flat=True)) == ["login", "session"], "repeats are folded"
    assert all(row.category == "access" and row.partner_id for row in rows)


def test_signed_agents_are_refused_for_annotators_only(people):
    annotator, administrator = people
    signed = {"HTTP_SIGNATURE_AGENT": '"https://chatgpt.com"'}
    client, response = signed_in(annotator)
    assert response.status_code == 200
    assert client.get("/api/users/self", **signed).status_code == 403
    assert client.get("/api/users/self").status_code == 200, "the person's own browser keeps working"
    row = HubAuditEvent.objects.get(action=ACTION, actor_id=annotator.pk)
    assert row.detail == {"method": "session", "agent": '"https://chatgpt.com"'}, "the log names the agent behind a Chrome name"

    agent = APIClient(HTTP_USER_AGENT=CHROME, **signed)
    refused = agent.post("/api/auth/login", {"username": annotator.username, "password": PASSWORD}, format="json")
    assert refused.status_code == 403 and "trình duyệt AI" in refused.json()["detail"]
    assert agent.get("/api/users/self", HTTP_SIGNATURE_AGENT="").status_code == 401, "the refused login leaves no session"

    client, _ = signed_in(administrator)
    assert client.get("/api/users/self", **signed).status_code == 200


def test_tokens_and_password_headers_are_refused_for_annotators_only(people):
    annotator, administrator = people

    def headers(user):
        _, raw = AccessToken.objects.create_key(name="guard", owner=user)
        basic = base64.b64encode(f"{user.username}:{PASSWORD}".encode()).decode()
        return [f"Token {Token.objects.get_or_create(user=user)[0].key}", f"Bearer {raw}", f"Basic {basic}"]

    client = APIClient(HTTP_USER_AGENT=CHROME)
    assert [client.get("/api/users/self", HTTP_AUTHORIZATION=value).status_code for value in headers(annotator)] == [403] * 3
    assert [client.get("/api/users/self", HTTP_AUTHORIZATION=value).status_code for value in headers(administrator)] == [200] * 3
    assert sorted(HubAuditEvent.objects.filter(action=ACTION, actor_id=annotator.pk).values_list("detail__method", flat=True)) == [
        "access_token", "password_header", "token"]


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = time.time()

        def time(self):
            return self.now
    fake = Clock()
    monkeypatch.setattr(viewing_guard, "time", fake)
    return fake


class Reader:
    """The request parts `refusal` uses, so thresholds are tested without preparing hundreds of images."""

    def __init__(self, user):
        self.user, self.META = user, {"HTTP_USER_AGENT": CHROME, "REMOTE_ADDR": "127.0.0.1"}

    def read(self, job, item=0, quality="compressed", data_type="chunk"):
        return viewing_guard.refusal(self, Job.objects.order_by("pk").first(), f"job-{job}", data_type, quality, str(item))


def test_original_images_are_refused_for_annotators_only(people, clock):
    annotator, administrator = people
    reader = Reader(annotator)
    assert reader.read(1) is None
    assert reader.read(1, quality="original") == viewing_guard.ORIGINAL_REFUSED
    assert reader.read(1, quality="original", data_type="frame") == viewing_guard.ORIGINAL_REFUSED
    assert reader.read(1, quality="original", data_type="context_image") is None, "the page asks for these this way"
    browser, _ = signed_in(annotator)
    assert all(path.startswith("/api/auth/") for path in browser.get("/api/schema/?format=json").data["paths"])
    assert Reader(administrator).read(1, quality="original") is None
    assert viewing_guard.current_lock(annotator.pk) is None


def test_reading_many_jobs_without_touching_the_page_pauses_viewing(people, clock):
    annotator, administrator = people
    reader = Reader(annotator)
    # A reviewer who opens many tabs at once is fine, and so is one who works between jobs.
    assert [reader.read(job) for job in range(20)] == [None] * 20
    clock.now += 60
    viewing_guard.note_activity(annotator.pk, {"change:frame"})
    for job in range(8):
        clock.now += 300
        assert reader.read(job) is None
        viewing_guard.note_activity(annotator.pk, {"click:element", "debug:info"})

    answers = []
    for job in range(8):
        answers.append(reader.read(job))
        clock.now += 300
        viewing_guard.note_activity(annotator.pk, {"send:exception"})
    assert answers == [None] * 4 + [viewing_guard.PAUSED] * 4
    rows = list(HubAuditEvent.objects.filter(action="screen.view_paused", subject_id=annotator.pk))
    assert [row.detail["reason"] for row in rows] == ["unattended"] and rows[0].detail["jobs"] == 5 and rows[0].partner_id
    note = HubWorkNotification.objects.get(recipient=administrator, actor=annotator)
    assert note.kind == "view_paused" and note.message == viewing_guard.REASONS["unattended"]

    clock.now += viewing_guard.PAUSE_SECONDS
    assert reader.read(1) is None, "the pause ends by itself"


@pytest.mark.parametrize(("step", "allowed"), [(1, 59), (20, 119)])
def test_bulk_reads_pause_viewing(people, clock, step, allowed):
    annotator, administrator = people
    reader = Reader(annotator)
    for item in range(allowed):
        assert reader.read(1, item) is None, item
        assert reader.read(1, item) is None, "asking for the same images again is not a new read"
        clock.now += step
    assert reader.read(1, data_type=viewing_guard.LABELS, item=None) is None, "labels are not images"
    assert reader.read(1, allowed) == viewing_guard.PAUSED
    assert reader.read(1, data_type=viewing_guard.LABELS, item=None) == viewing_guard.PAUSED

    browser, _ = signed_in(administrator)
    assert signed_in(annotator)[0].get("/api/dataset-hub/v1/view-pauses").status_code == 403
    listed = browser.get("/api/dataset-hub/v1/view-pauses").json()["items"]
    assert [(row["name"], row["reason"]) for row in listed if row["user_id"] == annotator.pk] == [(annotator.username, "bulk")]
    url = f"/api/dataset-hub/v1/view-pauses/{annotator.pk}"
    csrf = {"HTTP_X_CSRFTOKEN": browser.cookies["csrftoken"].value} if "csrftoken" in browser.cookies else {}
    assert browser.delete(url, **csrf).status_code == 204 and browser.delete(url, **csrf).status_code == 404
    assert reader.read(1, 0) is None
    assert HubAuditEvent.objects.filter(action="screen.view_resumed", subject_id=annotator.pk, actor_id=administrator.pk).count() == 1


def test_a_browser_driven_by_software_pauses_annotators_only(people):
    annotator, administrator = people
    job = Job.objects.order_by("-pk").first()
    url = f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/capture-attempt"
    staff = APIClient(HTTP_USER_AGENT=CHROME)
    staff.force_authenticate(administrator)
    assert staff.post(url, {"kind": "automation"}, format="json").json() == {"recorded": False, "paused": False}
    client = APIClient(HTTP_USER_AGENT=CHROME)
    client.force_authenticate(annotator)
    assert client.post(url, {"kind": "automation"}, format="json").json() == {"recorded": True, "paused": True}
    assert Reader(annotator).read(1) == viewing_guard.PAUSED


def test_the_data_endpoint_and_events_endpoint_apply_the_rules(people):
    """The same rules over HTTP, on a job whose images exist in the test stack."""
    annotator, _ = people
    job = Job.objects.filter(stage="annotation", hub_retired=False, assignee__isnull=False).exclude(
        segment__task__data__original_chunk_type="").exclude(segment__task__data__compressed_chunk_type="").order_by("-pk").first()
    if job is None:
        pytest.skip("the test stack holds no job with images")
    owner = job.assignee
    client = APIClient(HTTP_USER_AGENT=CHROME)
    client.force_authenticate(owner)
    base = f"/api/jobs/{job.pk}/data?type=frame&number={job.segment.start_frame}&quality="
    try:
        if not viewing_guard.restricted_account(owner.pk):
            pytest.skip("the newest job with images does not belong to an annotator")
        shown = client.get(base + "compressed")
        assert shown.status_code == 200 and BytesIO(shown.content).read(1)
        refused = client.get(base + "original")
        assert refused.status_code == 403 and refused.json()["detail"] == viewing_guard.ORIGINAL_REFUSED
        key = viewing_guard._keys(owner.pk)[0]
        assert viewing_guard._redis().zcard(key) == 1
        event = {"scope": "change:frame", "timestamp": "2026-12-23T00:00:00Z"}
        sent = client.post("/api/events", {"events": [event], "timestamp": "2026-12-23T00:00:01Z"}, format="json")
        assert sent.status_code == 201, sent.content
        assert viewing_guard._redis().zcard(key) == 0
    finally:
        viewing_guard._redis().hdel(viewing_guard.LOCKS, str(owner.pk))
        viewing_guard._redis().delete(*viewing_guard._keys(owner.pk))


def test_the_notification_kind_has_its_migration():
    call_command("makemigrations", "engine", check=True, dry_run=True, verbosity=0)
