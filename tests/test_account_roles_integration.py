"""Exercise a live, isolated two-job account fixture.

ACCOUNT_ROLES_FIXTURE points to JSON containing admin_token, task, jobs (two IDs),
and annotator/user_hub objects with token, id, hub_id and key. The jobs belong to
one test task and the first is assigned to annotator. Never use production jobs:
this test submits the assigned job for review and temporarily changes User Hub's
role. ACCOUNT_ROLES_URL is the CVAT HTTP origin.
"""

import json
import os
from pathlib import Path
from unittest import SkipTest

import requests
from pydantic import BaseModel


class AccountIdentity(BaseModel):
    token: str
    id: int
    hub_id: str
    key: str | None


class AccountFixture(BaseModel):
    admin_token: str
    task: int
    jobs: list[int]
    annotator: AccountIdentity
    user_hub: AccountIdentity


def assert_status(response: requests.Response, expected: int) -> requests.Response:
    assert response.status_code == expected, (
        response.request.method, response.url, response.status_code,
        response.text if response.status_code >= 400 else "Unexpected successful response",
    )
    return response


def test_account_roles_live() -> None:
    fixture_path = os.environ.get("ACCOUNT_ROLES_FIXTURE")
    if fixture_path is None:
        raise SkipTest("Requires an isolated live account fixture")
    fixture = AccountFixture.model_validate(json.loads(Path(fixture_path).read_text()))
    base = os.environ["ACCOUNT_ROLES_URL"].rstrip("/")
    assert len(fixture.jobs) == 2
    job, other = fixture.jobs
    admin = requests.Session()
    worker = requests.Session()
    admin.headers["Authorization"] = "Token " + fixture.admin_token
    worker.headers["Authorization"] = "Token " + fixture.annotator.token
    listed = assert_status(worker.get(base + "/api/jobs", timeout=20), 200).json()
    assert [row["id"] for row in listed["results"]] == [job]
    for path in [f"/jobs/{job}", f"/jobs/{job}/annotations", f"/jobs/{job}/data/meta", f"/labels?job_id={job}"]:
        assert_status(worker.get(base + "/api" + path, timeout=20), 200)
    for path in [f"/jobs/{other}", f"/jobs/{other}/annotations", f"/jobs/{other}/data/meta",
                 f"/labels?job_id={other}", f"/tasks/{fixture.task}/annotations",
                 f"/tasks/{fixture.task}/data/meta", "/projects", "/server/share", "/cloudstorages"]:
        assert_status(worker.get(base + "/api" + path, timeout=20), 403)
    assert_status(worker.get(base + "/api/dataset-hub/v1/me", timeout=20), 403)
    assert_status(worker.patch(base + f"/api/jobs/{job}", json={"assignee": fixture.user_hub.id}, timeout=20), 403)
    assert_status(worker.patch(base + f"/api/jobs/{job}", json={"stage": "acceptance", "state": "completed"}, timeout=20), 403)
    assert_status(worker.post(base + f"/api/jobs/{job}/dataset/export", json={}, timeout=20), 403)
    assert_status(worker.patch(base + f"/api/jobs/{job}", json={"stage": "validation", "state": "new"}, timeout=20), 200)
    assert assert_status(worker.get(base + f"/api/jobs/{job}", timeout=20), 200).json()["can_review"] is False
    assert assert_status(admin.get(base + f"/api/jobs/{job}", timeout=20), 200).json()["can_review"] is True
    assert_status(worker.patch(base + f"/api/jobs/{job}", json={"state": "rejected"}, timeout=20), 403)
    returned = assert_status(admin.patch(base + f"/api/jobs/{job}", json={"stage": "annotation", "state": "rejected"}, timeout=20), 200).json()
    assert returned["assignee"]["id"] == fixture.annotator.id
    assert_status(worker.patch(base + f"/api/jobs/{job}", json={"stage": "validation", "state": "new"}, timeout=20), 200)
    assert_status(admin.patch(base + f"/api/jobs/{job}", json={"stage": "acceptance", "state": "completed"}, timeout=20), 200)
    assert_status(worker.patch(base + f"/api/jobs/{job}", json={"state": "new"}, timeout=20), 403)
    assert_status(admin.patch(base + f"/api/jobs/{job}", json={"stage": "annotation", "state": "rejected"}, timeout=20), 200)
    url = base + "/api/dataset-hub/v1/admin/users/" + fixture.user_hub.hub_id
    assert fixture.user_hub.key is not None
    headers = {"X-API-Key": fixture.user_hub.key}
    assert_status(requests.get(base + "/v1/me", headers=headers, timeout=20), 200)
    assert_status(admin.patch(url, json={"is_admin": False, "is_annotator": True}, timeout=20), 200)
    try:
        assert_status(requests.get(base + "/v1/me", headers=headers, timeout=20), 403)
        assert_status(admin.patch(url, json={"is_admin": True}, timeout=20), 409)
    finally:
        assert_status(admin.patch(url, json={"is_admin": False, "is_annotator": False}, timeout=20), 200)
    assert_status(requests.get(base + "/v1/me", headers=headers, timeout=20), 200)


if __name__ == "__main__":
    test_account_roles_live()
