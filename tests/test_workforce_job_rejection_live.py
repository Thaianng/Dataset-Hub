"""Verify one reject increments once and blocks only the same annotator/job pair."""

import os
from uuid import uuid4

import django
import pytest
import psycopg
from psycopg.types.json import Jsonb

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from django.contrib.auth import get_user_model
from cvat.apps.dataset_hub.frame_review import annotation_fingerprints, record_decision
from cvat.apps.dataset_hub.workforce_review import eligible_annotators, team_for_task, transition
from cvat.apps.engine.models import Data, HubFrameReview, HubFrameReviewEvent, HubRejectionCount, Job, Segment, Task
from storage_api.app import app
from storage_api.auth import hash_api_key
from storage_api.database import DatabaseConnector
from storage_api.deps import StorageContext
from storage_api.settings import load_settings


@pytest.mark.usefixtures("active_workforce_quota")
def test_job_rejection_limit() -> None:
    identity = uuid4()
    identities = [uuid4() for _ in range(4)]
    users = [get_user_model().objects.create_user(username=f"job-reject-{value.hex}") for value in identities]
    data = Data.objects.create(size=2, stop_frame=1, image_quality=100, chunk_size=2)
    task = Task.objects.create(name="Job rejection check", owner=users[3], data=data, mode="annotation")
    job = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=1),
        stage="validation", state="new", type="annotation", assignee=users[0])
    other = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=1),
        stage="annotation", state="new", type="annotation", assignee=None)
    with psycopg.connect(load_settings().database_url) as connection:
        for index, user_id in enumerate(identities):
            connection.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,false,%s,%s)",
                (user_id, users[index].username, users[index].pk, index < 3, hash_api_key(f"dh_test_{user_id.hex}")))
        connection.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,%s,%s)",
            (identity, f"job-reject-{identity}", "Job rejection check", identities[3]))
        connection.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection',%s,%s,true)",
            (task.pk, identity, "Job rejection check", users[3].username))
        connection.execute("INSERT INTO workforce_team_drafts(dataset_id,configuration,updated_by) VALUES(%s,%s,%s)",
            (identity, Jsonb({"revision": 1, "manager_id": str(identities[3]), "reviewer_ids": [str(identities[2])],
                "annotator_ids": [str(identities[0]), str(identities[1])]}), identities[3]))
    settings = load_settings()
    database = DatabaseConnector(settings.database_url, 1, 2)
    database.open()
    # Workflow checks read accounts and frame fingerprints through the Hub app; this check needs only its database.
    app.state.storage = StorageContext(settings, database, None, None)

    def reject_every_image() -> None:
        """A return for correction needs a rejection decision on each image, as a reviewer records in CVAT."""
        generation = database.working_state(identity).generation
        for frame, fingerprint in annotation_fingerprints(job).items():
            record_decision(job, frame, fingerprint, "rejected", "Open issues: fixture", users[2].pk, generation)

    try:
        team = team_for_task(task.pk)
        assert team is not None
        initial_count = max(0, team.rejection_limit - 3)
        if initial_count:
            HubRejectionCount.objects.create(dataset_id=identity, annotator_id=users[0].pk,
                unit_key=f"job:{job.pk}", count=initial_count)
        for expected in range(initial_count + 1, team.rejection_limit + 1):
            reject_every_image()
            result = transition(job, {"stage": "annotation", "state": "rejected", "hub_rejected_frames": [0, 1]}, users[2].pk)
            assert HubRejectionCount.objects.get(dataset_id=identity, annotator_id=users[0].pk).count == expected
            # At the limit the job is left for the manager to reassign; it never moves automatically.
            expected_assignee = users[0].pk if expected < team.rejection_limit else None
            assert result["assignee"] == expected_assignee
            Job.objects.filter(pk=job.pk).update(stage="validation", state="new", assignee_id=expected_assignee)
            job.refresh_from_db()
        assert users[0].pk not in eligible_annotators(job, team)
        assert users[0].pk in eligible_annotators(other, team)
        counter = HubRejectionCount.objects.get(dataset_id=identity, annotator_id=users[0].pk)
        assert counter.unit_key == f"job:{job.pk}" and counter.count == team.rejection_limit
        print("PASS: one count per reject; original annotator retained below the limit, job unassigned at the limit, block applies only to that job")
    finally:
        HubFrameReviewEvent.objects.filter(job__segment__task=task).delete()
        HubFrameReview.objects.filter(job__segment__task=task).delete()
        HubRejectionCount.objects.filter(dataset_id=identity).delete()
        database.close()
        with psycopg.connect(load_settings().database_url) as connection:
            connection.execute("DELETE FROM cvat_tasks WHERE dataset_id=%s", (identity,))
            connection.execute("DELETE FROM workforce_team_drafts WHERE dataset_id=%s", (identity,))
            connection.execute("DELETE FROM datasets WHERE dataset_id=%s", (identity,))
            connection.execute("DELETE FROM users WHERE user_id=ANY(%s)", (identities,))
        task.delete()
        if data.pk is not None:
            data.delete()
        for user in users:
            user.delete()


if __name__ == "__main__":
    from workforce_quota import workforce_quota

    with workforce_quota(active=True):
        test_job_rejection_limit()
