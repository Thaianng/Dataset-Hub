"""Screen-capture attempts reported by the annotation page land in the Hub audit log, once per burst."""
import os
from uuid import uuid4

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
import django

django.setup()

from cvat.apps.engine.models import Data, HubAuditEvent, Job, Segment, Task
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient


def test_capture_attempts_are_audited_once_per_burst():
    from django.conf import settings as django_settings
    assert django_settings.DATABASES["default"]["NAME"] == "partner_review_cvat_test"
    user = get_user_model().objects.create_user(username=f"capture-{uuid4().hex[:10]}")
    data = Data.objects.create(size=2, stop_frame=1, image_quality=100, chunk_size=2)
    task = Task.objects.create(name="capture", owner=user, data=data, mode="annotation", media_type="image")
    job = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=1),
        type="annotation", stage="annotation", state="new")
    client = APIClient()
    url = f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/capture-attempt"
    assert client.post(url, {"kind": "print_screen"}, format="json").status_code in (401, 403)
    client.force_authenticate(user=user)
    assert client.post(url, {"kind": "screenshot"}, format="json").status_code == 400
    assert client.post(f"/api/dataset-hub/v1/cvat/jobs/{job.pk + 10_000_000}/capture-attempt", {"kind": "print"},
        format="json").status_code == 404

    first = client.post(url, {"kind": "print_screen", "frame": 1}, format="json")
    assert first.status_code == 200 and first.json() == {"recorded": True}
    assert client.post(url, {"kind": "print_screen", "frame": 0}, format="json").json() == {"recorded": False}
    assert client.post(url, {"kind": "capture_shortcut"}, format="json").json() == {"recorded": True}
    rows = list(HubAuditEvent.objects.filter(action="screen.capture_attempt", actor_id=user.pk).order_by("pk"))
    assert [(row.category, row.job_id, row.detail["kind"]) for row in rows] == [
        ("access", job.pk, "print_screen"), ("access", job.pk, "capture_shortcut")]
    assert rows[0].detail == {"kind": "print_screen", "frame": 1, "task_id": task.pk} and rows[0].actor_name == user.username
