"""Accepted jobs stay accepted when their project or task only gains labels or colours."""
import os
from uuid import uuid4

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
import django

django.setup()

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from cvat.apps.dataset_hub.merge_cvat_labels import hub_storage
from cvat.apps.engine.models import AttributeSpec, Data, Job, Label, Project, Segment, Task
from storage_api.app import app as hub_application


class Workspace:
    """A project (or a task on its own) with one accepted job, one job being accepted and one label with an attribute."""

    def __init__(self, kind: str):
        name = f"labels-{uuid4().hex[:10]}"
        self.user = get_user_model().objects.create_user(username=name, is_staff=True, is_superuser=True)
        with hub_application.state.storage.database.comparison_connection() as db:
            db.execute("INSERT INTO users(user_id,display_name,api_key_hash,is_admin,cvat_user_id) VALUES(%s,%s,%s,true,%s)",
                (uuid4(), name, uuid4().hex, self.user.pk))
        self.client = APIClient(HTTP_HOST="localhost")
        self.client.force_authenticate(self.user)
        self.project = Project.objects.create(name=name, owner=self.user) if kind == "project" else None
        data = Data.objects.create(size=2, stop_frame=1, image_quality=70)
        self.task = Task.objects.create(name=name, owner=self.user, project=self.project, data=data,
            mode="annotation", media_type="image")
        self.accepted, self.waiting = (self.job(frame, state) for frame, state in enumerate(["completed", "new"]))
        owner = {"project": self.project} if self.project else {"task": self.task}
        self.label = Label.objects.create(name="Paragraph", color="#112233", type="rectangle", **owner)
        self.attribute = AttributeSpec.objects.create(label=self.label, name="text", mutable=False, input_type="text",
            default_value="", values="")
        self.url = f"/api/projects/{self.project.pk}" if self.project else f"/api/tasks/{self.task.pk}"

    def job(self, frame: int, state: str) -> Job:
        segment = Segment.objects.create(task=self.task, start_frame=frame, stop_frame=frame)
        return Job.objects.create(segment=segment, type="annotation", stage="acceptance", state=state)

    def send(self, **label) -> None:
        response = self.client.patch(self.url, {"labels": [label]}, format="json")
        assert response.status_code == 200, response.content

    def states(self) -> tuple[str, str]:
        return tuple(Job.objects.get(pk=job.pk).state for job in (self.accepted, self.waiting))


@pytest.fixture(params=["project", "task"])
def workspace(request):
    assert settings.DATABASES["default"]["NAME"] == "partner_review_cvat_test"
    hub_application.state.storage = hub_storage()
    space = Workspace(request.param)
    yield space
    (space.project or space.task).delete()


def test_new_label_keeps_accepted_jobs(workspace):
    workspace.send(name="Barcode", type="rectangle", attributes=[])
    assert Label.objects.filter(name="Barcode", **{"project": workspace.project} if workspace.project else {"task": workspace.task}).exists()
    assert workspace.states() == ("completed", "new")


def test_new_colour_keeps_accepted_jobs(workspace):
    workspace.send(id=workspace.label.pk, color="#445566")
    response = workspace.client.patch(f"/api/labels/{workspace.label.pk}", {"color": "#778899"}, format="json")
    assert response.status_code == 200, response.content
    assert Label.objects.get(pk=workspace.label.pk).color == "#778899"
    assert workspace.states() == ("completed", "new")


@pytest.mark.parametrize("change", ["rename", "delete", "new attribute", "changed attribute", "deleted attribute", "type"])
def test_changed_label_reopens_accepted_jobs(workspace, change):
    attribute = {"id": workspace.attribute.pk, "name": "text", "mutable": False, "input_type": "text",
        "default_value": "", "values": []}
    workspace.send(id=workspace.label.pk, **{
        "rename": {"name": "Text block"},
        "delete": {"deleted": True},
        "new attribute": {"attributes": [{**{key: attribute[key] for key in attribute if key != "id"}, "name": "language"}]},
        "changed attribute": {"attributes": [{**attribute, "default_value": "none"}]},
        "deleted attribute": {"attributes": [{**attribute, "deleted": True}]},
        "type": {"type": "polygon"},
    }[change])
    assert workspace.states() == ("in progress", "new")


def test_label_endpoint_reopens_accepted_jobs_on_rename_and_delete(workspace):
    url = f"/api/labels/{workspace.label.pk}"
    assert workspace.client.patch(url, {"name": "Text block"}, format="json").status_code == 200
    assert workspace.states() == ("in progress", "new")
    Job.objects.filter(pk=workspace.accepted.pk).update(state="completed")
    assert workspace.client.delete(url).status_code == 204
    assert workspace.states() == ("in progress", "new")
