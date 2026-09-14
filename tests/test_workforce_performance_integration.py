"""Exercise native workflow events and live ClickHouse aggregation on an isolated account fixture.

Use ACCOUNT_ROLES_FIXTURE and ACCOUNT_ROLES_URL as in test_account_roles_integration.
The fixture must be newly created: this test submits, rejects, approves and reassigns its first job.
"""

import json
import os
import time
from pathlib import Path
from unittest import SkipTest

import requests


def test_performance_live() -> None:
    fixture_path = os.environ.get("ACCOUNT_ROLES_FIXTURE")
    if fixture_path is None:
        raise SkipTest("Requires an isolated live account fixture")
    fixture = json.loads(Path(fixture_path).read_text())
    base = os.environ["ACCOUNT_ROLES_URL"].rstrip("/")
    admin = requests.Session()
    admin.headers["Authorization"] = "Token " + fixture["admin_token"]
    worker = requests.Session()
    worker.headers["Authorization"] = "Token " + fixture["annotator"]["token"]
    job_url = base + f'/api/jobs/{fixture["jobs"][0]}'
    activity_url = base + f'/api/dataset-hub/v1/datasets/{fixture["dataset"]}/workforce/activity?days=7'
    global_activity_url = base + "/api/dataset-hub/v1/admin/annotators/performance?days=7"
    for stage, state in [("validation", "new"), ("annotation", "rejected"),
                         ("validation", "new"), ("acceptance", "completed"), ("acceptance", "completed")]:
        response = admin.patch(job_url, json={"stage": stage, "state": state}, timeout=20)
        assert response.status_code == 200, (response.status_code, response.text)
    response = admin.patch(job_url, json={"assignee": fixture["user_hub"]["id"]}, timeout=20)
    assert response.status_code == 200, response.text
    deadline = time.monotonic() + 45
    while True:
        response = admin.get(activity_url, timeout=20)
        assert response.status_code == 200, response.text
        people = {row["user_id"]: row for row in response.json()["items"]}
        result = people.get(fixture["annotator"]["id"])
        if result is not None and result["acceptances"] == 1:
            break
        assert time.monotonic() < deadline, people
        time.sleep(2)
    assert {key: result[key] for key in ("submitted_jobs", "submissions", "accepted_jobs", "acceptances", "rejected_jobs", "rejections", "accepted_images")} == {
        "submitted_jobs": 1, "submissions": 2, "accepted_jobs": 1, "acceptances": 1,
        "rejected_jobs": 1, "rejections": 1, "accepted_images": 1,
    }, result
    assert result["assigned"] == 0, result
    assert people[fixture["user_hub"]["id"]]["approved"] == 1
    assert people[fixture["user_hub"]["id"]]["accepted_jobs"] == 0
    assert worker.get(activity_url, timeout=20).status_code == 403
    global_response = admin.get(global_activity_url, timeout=20)
    assert global_response.status_code == 200, global_response.text
    global_people = {row["user_id"]: row for row in global_response.json()["items"]}
    assert global_people[fixture["annotator"]["id"]]["acceptances"] == 1
    assert worker.get(global_activity_url, timeout=20).status_code == 403
    print("PASS unique jobs, repeated submissions, idempotent approval, assignee history and access control")


if __name__ == "__main__":
    test_performance_live()
