"""Run against an isolated mapped CVAT job using WORKFORCE_* environment variables.

The admin owns the isolated dataset. The worker starts without membership.
The fixture job is reassigned and submitted; never point this at a working job.
Run with Python directly or pytest after provisioning the isolated fixture.
"""

import os
from unittest import SkipTest
import requests


def check(response: requests.Response, expected: int) -> requests.Response:
    assert response.status_code == expected, f"{response.request.method} {response.url}: {response.status_code} {response.text}"
    return response


def test_workforce_live() -> None:
    if "WORKFORCE_URL" not in os.environ:
        raise SkipTest("Requires an isolated live CVAT workforce fixture")
    base = os.environ["WORKFORCE_URL"]
    dataset = os.environ["WORKFORCE_DATASET"]
    job = int(os.environ["WORKFORCE_JOB"])
    worker_id = int(os.environ["WORKFORCE_WORKER_ID"])
    admin = requests.Session()
    admin.headers["Authorization"] = "Token " + os.environ["WORKFORCE_ADMIN_TOKEN"]
    worker = requests.Session()
    worker.headers["Authorization"] = "Token " + os.environ["WORKFORCE_WORKER_TOKEN"]
    root = f"{base}/api/dataset-hub/v1/datasets/{dataset}"
    jobs = f"{root}/workforce/jobs?page=1&mine=false&person=0&status=all"
    check(requests.get(jobs, timeout=20), 401)
    check(worker.get(jobs, timeout=20), 403)
    listed = check(admin.get(jobs, timeout=20), 200).json()
    assert listed["manager"] and listed["total"] == 1 and listed["items"][0]["id"] == job
    member = {"display_name": "workforce-worker-check", "role": "viewer"}
    check(admin.put(root + "/members", json=member, timeout=20), 200)
    assert not check(worker.get(jobs, timeout=20), 200).json()["can_annotate"]
    check(worker.put(f"{root}/workforce/jobs/{job}/assignee", json={"assignee_id": worker_id}, timeout=20), 403)
    check(admin.put(f"{root}/workforce/jobs/{job}/assignee", json={"assignee_id": worker_id}, timeout=20), 422)
    check(admin.put(root + "/members", json={**member, "role": "editor"}, timeout=20), 200)
    check(admin.put(f"{root}/workforce/jobs/40/assignee", json={"assignee_id": worker_id}, timeout=20), 404)
    check(admin.put(f"{root}/workforce/jobs/{job}/assignee", json={"assignee_id": worker_id}, timeout=20), 200)
    native = check(admin.get(f"{base}/api/jobs/{job}", timeout=20), 200).json()
    assert native["assignee"]["id"] == worker_id
    mine = check(worker.get(jobs, timeout=20), 200).json()
    assert not mine["manager"] and mine["can_annotate"] and mine["total"] == 1 and mine["candidates"] == []
    check(worker.post(f"{root}/workforce/jobs/{job}/submit", timeout=20), 200)
    native = check(admin.get(f"{base}/api/jobs/{job}", timeout=20), 200).json()
    assert native["stage"] == "validation" and native["state"] == "new"
    check(worker.post(f"{root}/workforce/jobs/{job}/submit", timeout=20), 409)
    activity = check(worker.get(root + "/workforce/activity?days=7", timeout=20), 200).json()["items"]
    assert len(activity) == 1 and activity[0]["user_id"] == worker_id and activity[0]["pending"] == 1
    check(worker.get(root + "/workforce/activity/1/events?days=7&page=1", timeout=20), 403)
    check(worker.get(f"{root}/workforce/activity/{worker_id}/events?days=7&page=1", timeout=20), 200)
    check(admin.get(root + "/workforce/activity?days=999", timeout=20), 422)
    assert check(admin.get(jobs.replace("page=1", "page=2"), timeout=20), 200).json()["items"] == []
    assert check(admin.get(jobs.replace("status=all", "status=unassigned"), timeout=20), 200).json()["total"] == 0
    for stage, state, pending, approved in [("acceptance", "in progress", 1, 0), ("acceptance", "completed", 0, 1), ("validation", "rejected", 0, 0)]:
        check(admin.patch(f"{base}/api/jobs/{job}", json={"stage": stage, "state": state}, timeout=20), 200)
        summary = check(admin.get(jobs, timeout=20), 200).json()
        assert summary["pending"] == pending and summary["approved"] == approved
    check(admin.patch(f"{base}/api/jobs/{job}", json={"stage": "validation", "state": "new"}, timeout=20), 200)
    print("PASS: assignment, native CVAT state, submit, privacy, activity, paging, and validation")


if __name__ == "__main__":
    test_workforce_live()
