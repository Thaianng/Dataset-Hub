"""Delete an isolated Hub dataset while the connector admin also reviews its jobs.

Run inside CVAT with CVAT_DELETE_ADMIN_FIXTURE pointing to the private fixture
JSON. The fixture must own its dataset, project, task and temporary accounts;
this test permanently deletes that dataset through the public Hub API.
"""

import os
from pathlib import Path
from uuid import UUID

import django
import requests
from pydantic import BaseModel, ConfigDict, Field

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from cvat.apps.dataset_hub.workforce_review import review_task_ids
from cvat.apps.engine.models import HubWorkforceLimit, Project, Task
from storage_api.cvat_client import configured_cvat
from storage_api.workforce_planning import PlanningSettings


class DeleteFixture(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    dataset: UUID
    project: int
    task: int
    admin_token: str = Field(repr=False)
    second_token: str = Field(repr=False)
    second_hub_id: UUID
    second_id: int
    hub_ids: list[UUID]


def require_status(response: requests.Response, expected: int) -> requests.Response:
    assert response.status_code == expected, (
        f"{response.request.method} {response.url}: status={response.status_code}, body={response.text}"
    )
    return response


def test_admin_reviewer_deletes_dataset_and_cvat_workspace() -> None:
    fixture = DeleteFixture.model_validate_json(Path(os.environ["CVAT_DELETE_ADMIN_FIXTURE"]).read_bytes())
    assert HubWorkforceLimit.objects.filter(pk=1, max_rejections_per_unit__isnull=False).exists()
    client = configured_cvat()
    identity = client.request("GET", "dataset-hub/v1/me", None).json()
    assert identity["is_admin"] is True
    actor = client.request("GET", "users/self", None).json()["id"]
    base = client.config.base_url.rstrip("/")
    dataset_url = f"{base}/api/dataset-hub/v1/datasets/{fixture.dataset}"
    task_url = f"{base}/api/tasks/{fixture.task}"
    admin = {"Authorization": f"Token {fixture.admin_token}"}
    reviewer = {"Authorization": f"Token {fixture.second_token}"}
    team_url = dataset_url + "/workforce/planning/team"
    planning = PlanningSettings.model_validate_json(require_status(requests.get(
        team_url.removesuffix("/team"), headers=admin, timeout=30,
    ), 200).content)
    assert planning.team is not None
    require_status(requests.put(team_url, headers=admin, json={
        "revision": planning.team.revision, "manager_id": identity["user_id"],
        "reviewer_ids": [identity["user_id"], str(fixture.second_hub_id)],
        "annotator_ids": [str(fixture.hub_ids[1])],
    }, timeout=30), 200)
    assert fixture.task in review_task_ids(actor)
    assert fixture.task in review_task_ids(fixture.second_id)
    require_status(requests.get(task_url, headers=reviewer, timeout=30), 200)
    require_status(requests.delete(task_url, headers=reviewer, timeout=30), 403)
    require_status(requests.delete(dataset_url, headers=reviewer, timeout=30), 403)
    assert Task.objects.filter(pk=fixture.task).exists()
    assert Project.objects.filter(pk=fixture.project).exists()
    require_status(requests.delete(dataset_url, headers=admin, timeout=120), 204)
    assert not Task.objects.filter(pk=fixture.task).exists()
    assert not Project.objects.filter(pk=fixture.project).exists()
    require_status(requests.get(dataset_url, headers=admin, timeout=30), 404)


if __name__ == "__main__":
    test_admin_reviewer_deletes_dataset_and_cvat_workspace()
    print("PASS: admin manager/reviewer deletes Hub dataset and CVAT task/project; ordinary reviewer remains forbidden")
