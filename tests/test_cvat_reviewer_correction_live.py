"""Run inside cvat_server against real Hub, S3 and CVAT.

A reviewer fixes a submitted job in place instead of returning it. The annotator stays locked out
while the job is under review, the fix is audited as the reviewer's and the image stays credited to
the annotator, and returning a job for corrections still works."""

import hashlib
import io
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from test_cvat_orientation_live import checked  # runs django.setup()
from test_cvat_attribute_review_live import QUALITY, box, frames_by_hash, only_job

import psycopg
import pytest
import requests
from django.contrib.auth import get_user_model
from PIL import Image, ImageDraw
from rest_framework.authtoken.models import Token

from cvat.apps.engine.models import HubFrameProgress, HubFrameReview, HubFrameReviewEvent, Job
from storage_api.auth import hash_api_key
from storage_api.settings import load_settings

BASE = "http://cvat-server:8080/api"
HUB = BASE + "/dataset-hub/v1"


def put_shapes(session: requests.Session, job: int, shapes: list[dict]) -> requests.Response:
    url = BASE + f"/jobs/{job}/annotations"
    for _ in range(10):
        loaded = session.get(url, timeout=30)
        if loaded.status_code == 403:
            return loaded  # an annotator cannot even open a job once it has left the annotation stage
        checked(loaded, 200)
        guards = {"X-Hub-Generation": loaded.headers["X-Hub-Generation"], "X-Hub-Assignment": loaded.headers["X-Hub-Assignment"]}
        saved = session.put(url, headers=guards, json={"version": 0, "tags": [], "tracks": [], "shapes": shapes}, timeout=30)
        if saved.status_code != 409:
            return saved
        time.sleep(2)
    return saved


def values(session: requests.Session, job: int) -> dict[int, str]:
    shapes = checked(session.get(BASE + f"/jobs/{job}/annotations", timeout=30), 200).json()["shapes"]
    return {shape["frame"]: shape["attributes"][0]["value"] for shape in shapes}


def review(session: requests.Session, job: int, frame: int, action: str | None = None, code: int = 200) -> dict:
    url = HUB + f"/cvat/jobs/{job}/frames/{frame}/review"
    current = checked(session.get(url, timeout=30), 200).json()
    if action is None:
        return current
    return checked(session.post(url, json={"revision": current["revision"], "action": action, "reason": ""}, timeout=30), code).json()


@pytest.mark.usefixtures("active_workforce_quota")
@pytest.mark.parametrize("partner_accounts", [False, True], ids=["hub-reviewer", "annotator-account-reviewer"])
def test_reviewer_corrects_submitted_job(partner_accounts: bool) -> None:
    """Partner reviewers are annotator-type accounts; Hub reviewers are not. Both may fix in place."""
    token = os.environ["CVAT_ACCESS_TOKEN"]
    api = requests.Session()
    api.headers["Authorization"] = ("Bearer " if "." in token else "Token ") + token
    dataset = str(uuid4())
    root = HUB + "/datasets/" + dataset
    identities: list[UUID] = []
    accounts: list = []
    url = load_settings().database_url
    checked(api.post(HUB + "/datasets", json={"dataset_id": dataset, "slug": "reviewer-fix-" + dataset,
        "pretty_name": "Reviewer correction", "task_categories": ["object-detection"]}, timeout=30), 201)
    try:
        hashes = []
        for index in range(2):
            page = Image.new("RGB", (400, 300), "white")
            ImageDraw.Draw(page).text((20, 20), f"{dataset}: page {index}", fill="black")
            output = io.BytesIO()
            page.save(output, format="PNG")
            content = output.getvalue()
            hashes.append(hashlib.sha256(content).hexdigest())
            item = checked(api.post(HUB + "/uploads/direct", data={"dataset_id": dataset, "source_system": "reviewer-fix",
                "expand_archives": "false"}, files={"files": (f"page-{index}.png", content, "image/png")}, timeout=30), 200).json()["items"][0]
            checked(api.post(HUB + "/ingest/commit", json={"dataset_id": dataset, "batch_id": str(uuid4()), "source_system": "reviewer-fix",
                "items": [{"landing_key": item["landing_key"], "original_name": item["original_name"]}]}, timeout=30), 200)
        task = checked(api.post(root + "/cvat/provision", json={"task": "object-detection", "labels": ["paragraph"], "capacity": 10},
            timeout=120), 201).json()[0]["task_id"]
        job = only_job(api, task)
        label = checked(api.get(BASE + f"/labels?job_id={job}", timeout=30), 200).json()["results"][0]
        checked(api.patch(BASE + f"/labels/{label['id']}", json={"attributes": [QUALITY]}, timeout=30), 200)
        label = checked(api.get(BASE + f"/labels?job_id={job}", timeout=30), 200).json()["results"][0]
        spec = label["attributes"][0]["id"]
        frames = frames_by_hash(api, task)
        first, second = frames[hashes[0]], frames[hashes[1]]

        with psycopg.connect(url) as db:
            manager = db.execute("SELECT user_id FROM users WHERE cvat_user_id=%s",
                (checked(api.get(BASE + "/users/self", timeout=30), 200).json()["id"],)).fetchone()
        people: dict[str, tuple[UUID, object, requests.Session]] = {}
        for role in ("annotator", "reviewer", "outsider"):
            user = get_user_model().objects.create_user(username=f"fix-{role}-{uuid4().hex}", password=secrets.token_urlsafe(24))
            accounts.append(user)
            identity = uuid4()
            identities.append(identity)
            with psycopg.connect(url) as db:
                db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,false,%s,%s)",
                    (identity, user.username, user.pk, role == "annotator" or partner_accounts, hash_api_key("dh_" + secrets.token_urlsafe(32))))
            session = requests.Session()
            session.headers["Authorization"] = "Token " + Token.objects.create(user=user).key
            people[role] = (identity, user, session)
        checked(api.put(root + "/workforce/planning/team", json={"revision": 0, "manager_id": str(manager[0]),
            "reviewer_ids": [str(people["reviewer"][0])], "annotator_ids": [str(people["annotator"][0])]}, timeout=30), 200)
        annotator, reviewer = people["annotator"][2], people["reviewer"][2]
        annotator_id, reviewer_id = people["annotator"][1].pk, people["reviewer"][1].pk
        Job.objects.filter(pk=job).update(assignee=people["annotator"][1])
        job_url = BASE + f"/jobs/{job}"

        checked(put_shapes(annotator, job, [box(first, label["id"], spec, "blurry"), box(second, label["id"], spec, "clear")]), 200)
        checked(annotator.patch(job_url, json={"stage": "validation", "state": "new"}, timeout=30), 200)
        locked = put_shapes(annotator, job, [box(first, label["id"], spec, "clear"), box(second, label["id"], spec, "clear")])
        assert locked.status_code == 403, (locked.status_code, locked.text)
        stranger = put_shapes(people["outsider"][2], job, [box(first, label["id"], spec, "clear")]) \
            if people["outsider"][2].get(BASE + f"/jobs/{job}/annotations", timeout=30).status_code == 200 else None
        assert stranger is None or stranger.status_code in {403, 404}, (stranger.status_code, stranger.text)
        print("PASS 1: neither the annotator nor someone outside the team can edit a job waiting for review", flush=True)

        # The reviewer accepts page 2, then fixes page 1 directly and saves.
        review(reviewer, job, second, "accepted")
        fixed = [box(first, label["id"], spec, "clear"), box(second, label["id"], spec, "clear")]
        checked(put_shapes(reviewer, job, fixed), 200)
        assert values(api, job) == {first: "clear", second: "clear"}
        assert Job.objects.get(pk=job).stage == "validation"
        events = list(HubFrameReviewEvent.objects.filter(job_id=job, decision="corrected").values("frame", "actor_id", "annotator_id"))
        assert events == [{"frame": first, "actor_id": reviewer_id, "annotator_id": annotator_id}], events
        progress = HubFrameProgress.objects.get(job_id=job, frame=first)
        assert progress.edited_by == annotator_id, progress.edited_by
        assert HubFrameReview.objects.filter(job_id=job, frame=second, decision="accepted").exists(), "untouched decisions stay"
        history = review(reviewer, job, first)["history"]
        assert history[0]["decision"] == "corrected", history
        now = datetime.now(timezone.utc)
        audit = checked(api.get(HUB + "/audit-logs", params={"start": (now - timedelta(hours=1)).isoformat(),
            "end": (now + timedelta(minutes=5)).isoformat(), "category": "review", "job": job}, timeout=30), 200).json()["items"]
        corrected = [row for row in audit if row["action"] == "review.corrected"]
        assert [(row["actor_id"], row["subject_id"], row["detail"]["frame"]) for row in corrected] == \
            [(reviewer_id, annotator_id, first)], audit
        print("PASS 2: the reviewer's fix is saved, audited as 'corrected', and page 1 stays credited to the annotator", flush=True)

        # Accept the fixed image and hand the job on; acceptance is locked even for the reviewer.
        review(reviewer, job, first, "accepted")
        checked(reviewer.patch(job_url, json={"stage": "acceptance", "state": "new"}, timeout=30), 200)
        frozen = put_shapes(reviewer, job, fixed[:1])
        assert frozen.status_code == 403, (frozen.status_code, frozen.text)
        print("PASS 3: after the reviewer accepts, labels are locked at acceptance", flush=True)

        # The administrator accepting the job fixes page 1 in place: the job and both verdicts stay.
        from cvat.apps.dataset_hub.frame_review import annotation_fingerprints
        from cvat.apps.dataset_hub.merge_cvat_labels import hub_storage
        hub_storage()
        admin_fix = [box(first, label["id"], spec, "blurry"), box(second, label["id"], spec, "clear")]
        checked(put_shapes(api, job, admin_fix), 200)
        current = Job.objects.get(pk=job)
        assert (current.stage, values(api, job)[first]) == ("acceptance", "blurry"), (current.stage, current.state)
        fingerprints = annotation_fingerprints(current)
        kept = {row.frame: row.fingerprint for row in HubFrameReview.objects.filter(job_id=job, decision="accepted")}
        assert kept == {first: fingerprints[first], second: fingerprints[second]}, (kept, fingerprints)
        reasons = list(HubFrameReviewEvent.objects.filter(job_id=job, decision="corrected", frame=first)
            .order_by("pk").values_list("reason", flat=True))
        assert reasons[-1] == "Administrator corrected the labels at acceptance", reasons
        assert HubFrameProgress.objects.get(job_id=job, frame=first).edited_by == annotator_id
        print("PASS 3b: an administrator's fix at acceptance keeps the job at acceptance and the images accepted", flush=True)

        # Returning for corrections still works: back to validation, open an issue, reject; the annotator edits again.
        checked(api.patch(job_url, json={"stage": "validation", "state": "new"}, timeout=30), 200)
        HubFrameReview.objects.filter(job_id=job, frame=first).delete()
        if second in review(reviewer, job, second)["pending"]:
            review(reviewer, job, second, "accepted")
        checked(reviewer.post(BASE + "/issues", json={"job": job, "frame": first, "position": [10, 10, 60, 60],
            "message": "Box is too small"}, timeout=30), 201)
        result = review(reviewer, job, first, "rejected")
        assert result["rejected"] == [first] and not result["pending"], result
        checked(reviewer.patch(job_url, json={"stage": "annotation", "state": "rejected", "hub_rejected_frames": [first]}, timeout=30), 200)
        checked(put_shapes(annotator, job, [box(first, label["id"], spec, "blurry"), box(second, label["id"], spec, "clear")]), 200)
        assert values(api, job)[first] == "blurry"
        print("PASS 4: returning a job still sends it back to the annotator, who can edit it again", flush=True)
    finally:
        for attempt in range(5):
            response = api.delete(root, timeout=120)
            if response.status_code != 409 or attempt == 4:
                checked(response, 204)
                break
            time.sleep(2)
        with psycopg.connect(url) as db:
            db.execute("DELETE FROM workforce_team_drafts WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM dataset_members WHERE user_id=ANY(%s)", (identities,))
            db.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            db.execute("DELETE FROM audit_log WHERE actor_id=ANY(%s)", (identities,))
            db.execute("DELETE FROM users WHERE user_id=ANY(%s)", (identities,))
        for account in accounts:
            account.delete()
