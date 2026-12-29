"""Exercise image statistics through real annotation, review and reassignment APIs."""

import io
from uuid import uuid4

from django.contrib.auth import get_user_model
from PIL import Image as PillowImage
from rest_framework.test import APIClient

from cvat.apps.engine.models import Data, Image, Job, Label, Segment, Task
from storage_api.deps import StorageContext
from storage_api.ingest import run_batch
from storage_api.models import CommitItem, IngestCommitRequest


def verify_image_statistics(storage: StorageContext, admin) -> dict[str, int]:
    assert "partner_review_metadata_test" in storage.settings.database_url
    people = [get_user_model().objects.create_user(username=f"image-statistics-{uuid4().hex}") for _ in range(3)]
    clients = []
    dataset = uuid4()
    owner = storage.database.resolve_cvat_user(admin.pk)
    with storage.database.comparison_connection() as db:
        for person in people:
            db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator) VALUES(%s,%s,%s,false,true)",
                (uuid4(), person.username, person.pk))
        db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id,task_categories) VALUES(%s,%s,'Partner image statistics',%s,%s)",
            (dataset, str(dataset), owner.user_id, ["object-detection"]))
    for person in [admin, *people]:
        client = APIClient()
        client.force_authenticate(user=person)
        clients.append(client)
    internal, reviewer, annotator, outsider = clients

    def request(client: APIClient, method: str, path: str, body: dict, status: int):
        response = getattr(client, method)(path, body, format="json")
        assert response.status_code == status, (path, response.status_code, response.content)
        return response.data

    partner_name = f"Statistics {uuid4().hex[:8]}"
    partners = request(internal, "post", "/api/dataset-hub/v1/partners", {"name": partner_name,
        "members": [{"user_id": people[0].pk, "reviewer": True}, {"user_id": people[1].pk, "reviewer": False}]}, 200)
    partner = next(row for row in partners if row["name"] == partner_name)
    response = request(internal, "post", "/api/dataset-hub/v1/engagements", {
        "dataset_id": str(dataset), "partner_id": partner["id"], "max_active_jobs": 3, "max_rejections": 3}, 200)
    engagement = next(row for row in response["items"] if row["dataset_id"] == str(dataset))

    def summary(client: APIClient):
        rows = request(client, "get", "/api/dataset-hub/v1/engagements", {}, 200)["items"]
        return next(row for row in rows if row["id"] == engagement["id"])

    assert summary(internal)["image_stats"]["delivered"] == 0
    items = []
    for frame in range(4):
        buffer = io.BytesIO()
        PillowImage.new("RGB", (32, 32), (frame * 60, 67, 166)).save(buffer, format="PNG")
        key = f"{storage.s3.raw_root}statistics/{uuid4().hex}.png"
        storage.s3.put_landing(key, buffer.getvalue(), "image/png")
        items.append(CommitItem(landing_key=key, original_name=f"statistics-{frame}.png"))
    report = run_batch(storage.s3, storage.database, IngestCommitRequest(batch_id=uuid4().hex,
        dataset_id=dataset, source_system="test", items=items), 1, 1000000)
    assert all(row.content_sha256 is not None for row in report.items), report
    assert summary(internal)["image_stats"] == {"delivered": 4, "assigned": 0, "accepted": 0,
        "rejected": 0, "unlabeled": 0, "unattributed": 0}
    data = Data.objects.create(size=3, stop_frame=2, image_quality=100, chunk_size=3)
    Image.objects.bulk_create([Image(data=data, path=f"{row.content_sha256}.png", frame=frame,
        width=32, height=32) for frame, row in enumerate(report.items[:3])])
    task = Task.objects.create(name="Partner image statistics", owner=admin, data=data,
        mode="annotation", media_type="image")
    job = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=2),
        type="annotation", stage="annotation", state="new")
    label = Label.objects.create(task=task, name="Paragraph", type="rectangle")
    with storage.database.comparison_connection() as db:
        db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','statistics','test',true)",
            (task.pk, dataset))
        for row in report.items[:3]:
            db.execute("INSERT INTO cvat_task_assets(task_id,content_sha256) VALUES(%s,%s)",
                (task.pk, bytes.fromhex(row.content_sha256)))
    assignment = f"/api/dataset-hub/v1/engagements/{engagement['id']}"
    request(reviewer, "post", assignment, {"job_id": job.pk, "user_id": people[1].pk}, 200)
    shapes = [{"type": "rectangle", "frame": frame, "label_id": label.pk, "points": [1, 1, 20, 20],
        "occluded": False, "outside": False, "z_order": 0, "rotation": 0, "group": 0, "attributes": []}
        for frame in [0, 0, 0, 1]]
    created = request(reviewer, "patch", f"/api/jobs/{job.pk}/annotations?action=create",
        {"version": 0, "tags": [], "shapes": shapes, "tracks": []}, 200)
    blank_shape = next(row for row in created["shapes"] if row["frame"] == 1)
    request(annotator, "patch", f"/api/jobs/{job.pk}/annotations?action=delete",
        {"version": created["version"], "tags": [], "shapes": [blank_shape], "tracks": []}, 200)
    progress_path = f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/frames/1/progress"
    progress = request(annotator, "get", progress_path, {}, 200)
    request(annotator, "post", progress_path, {key: progress[key] for key in ["fingerprint", "generation"]}, 200)
    assert summary(internal)["image_stats"]["unlabeled"] == 0

    def undecided(user) -> tuple[int, int, int]:
        """Images waiting for review, worked on but not sent, and untouched, for one person."""
        counts = next(row for row in summary(internal)["members"] if row["id"] == user.pk)["image_stats"]
        return counts["waiting_images"], counts["in_progress_images"], counts["untouched_images"]

    assert undecided(people[1]) == (0, 2, 1)
    assert undecided(people[0]) == (0, 0, 0)
    request(annotator, "patch", f"/api/jobs/{job.pk}", {"stage": "validation", "state": "new"}, 200)

    assert undecided(people[1]) == (3, 0, 0)

    def decide(frame: int, action: str):
        path = f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/frames/{frame}/review"
        current = request(reviewer, "get", path, {}, 200)
        return request(reviewer, "post", path, {"revision": current["revision"], "action": action}, 200)

    issue = request(reviewer, "post", "/api/issues", {"job": job.pk, "frame": 0,
        "position": [1, 1, 20, 20], "message": "Correct the paragraph boxes"}, 201)
    decide(0, "rejected")
    decide(0, "rejected")
    decide(1, "accepted")
    current = summary(internal)
    assert current["image_stats"] == {"delivered": 4, "assigned": 3, "accepted": 1,
        "rejected": 1, "unlabeled": 1, "unattributed": 0}, current
    original = next(row for row in current["members"] if row["id"] == people[1].pk)
    assert original["image_stats"] == {"assigned_images": 3, "accepted_images": 1,
        "rejected_images": 1, "returned_images": 1, "unlabeled_images": 1,
        "waiting_images": 1, "in_progress_images": 0, "untouched_images": 0}
    assert summary(annotator)["image_stats"] is None
    assert [row["id"] for row in summary(annotator)["members"]] == [people[1].pk]
    assert request(outsider, "get", "/api/dataset-hub/v1/engagements", {}, 200)["items"] == []

    decide(2, "accepted")
    request(reviewer, "patch", f"/api/jobs/{job.pk}",
        {"stage": "annotation", "state": "rejected", "hub_rejected_frames": [0]}, 200)
    request(reviewer, "post", assignment, {"job_id": job.pk, "user_id": people[0].pk}, 200)
    loaded = reviewer.get(f"/api/jobs/{job.pk}/annotations")
    assert loaded.status_code == 200, loaded.content
    reviewer.credentials(HTTP_X_HUB_ASSIGNMENT=loaded["X-Hub-Assignment"])
    changed = {**created["shapes"][0], "points": [2, 2, 21, 21]}
    request(reviewer, "patch", f"/api/jobs/{job.pk}/annotations?action=update",
        {"version": 0, "tags": [], "shapes": [changed], "tracks": []}, 200)
    request(reviewer, "patch", f"/api/issues/{issue['id']}", {"resolved": True}, 200)
    request(reviewer, "patch", f"/api/jobs/{job.pk}", {"stage": "validation", "state": "new"}, 200)
    decide(0, "accepted")
    request(reviewer, "post", "/api/issues", {"job": job.pk, "frame": 2,
        "position": [1, 1, 20, 20], "message": "This image still needs annotation"}, 201)
    decide(2, "rejected")
    current = summary(internal)
    assert current["image_stats"] == {"delivered": 4, "assigned": 3, "accepted": 2,
        "rejected": 1, "unlabeled": 1, "unattributed": 0}
    original = next(row for row in current["members"] if row["id"] == people[1].pk)
    replacement = next(row for row in current["members"] if row["id"] == people[0].pk)
    assert original["image_stats"] == {"assigned_images": 0, "accepted_images": 1,
        "rejected_images": 0, "returned_images": 1, "unlabeled_images": 1,
        "waiting_images": 0, "in_progress_images": 0, "untouched_images": 0}
    assert replacement["image_stats"] == {"assigned_images": 3, "accepted_images": 1,
        "rejected_images": 1, "returned_images": 1, "unlabeled_images": 0,
        "waiting_images": 0, "in_progress_images": 0, "untouched_images": 0}
    assert current["jobs"][0]["unlabeled"] == 1
    # The daily report must agree with the engagement page it summarises.
    from django.utils import timezone
    from cvat.apps.dataset_hub.daily_report import report_figures
    from cvat.apps.engine.models import HubDatasetEngagement as Engagement
    figures = report_figures(storage.database, Engagement.objects.get(pk=engagement["id"]), timezone.now())
    assert (figures.total, figures.labeled, figures.accepted, figures.rejected) == (4, 3, 2, 1), figures
    assert (figures.annotators, figures.active_annotators, figures.today_active_annotators) == (1, 1, 1), figures
    assert (figures.today_accepted, figures.today_rejected) == (2, 1), figures
    assert 1 <= figures.today_labeled <= figures.labeled, figures
    from cvat.apps.dataset_hub.partner_statistics import saved_annotator_statistics
    saved = {"assigned_images": 5, "accepted_images": 5, "rejected_images": 0, "returned_images": 1, "unlabeled_images": 0}
    assert saved_annotator_statistics(saved) == {**saved, "waiting_images": 0, "in_progress_images": 0, "untouched_images": 0}
    assert saved_annotator_statistics(None) is None
    from django.apps import apps
    from django.db import connection
    from importlib import import_module
    from cvat.apps.dataset_hub.partner_statistics import engagement_image_statistics
    from cvat.apps.engine.models import HubDatasetEngagement, HubFrameReview, HubFrameReviewEvent
    job.refresh_from_db()
    state = storage.database.working_state(dataset)
    stale, _, _ = engagement_image_statistics(HubDatasetEngagement.objects.get(pk=engagement["id"]),
        [job], state.generation + 1, 4)
    assert stale.accepted == stale.rejected == stale.unlabeled == 0
    old_review = HubFrameReview.objects.get(job=job, frame=1)
    new_review = HubFrameReview.objects.get(job=job, frame=2)
    new_event = HubFrameReviewEvent.objects.filter(job=job, frame=2, decision="rejected").latest("id")
    HubFrameReview.objects.filter(pk__in=[old_review.pk, new_review.pk]).update(annotator_id=None)
    HubFrameReviewEvent.objects.filter(pk=new_event.pk).update(annotator_id=None)
    assert summary(internal)["image_stats"]["unattributed"] == 2
    migration = import_module("cvat.apps.engine.migrations.0124_hub_review_annotator")
    with connection.schema_editor() as editor:
        migration.backfill_annotators(apps, editor)
    old_review.refresh_from_db()
    new_review.refresh_from_db()
    new_event.refresh_from_db()
    assert old_review.annotator_id is None, "Do not credit the new assignee for a decision before reassignment"
    assert new_review.annotator_id == new_event.annotator_id == people[0].pk
    HubFrameReview.objects.filter(pk=old_review.pk).update(annotator_id=people[1].pk)
    assert summary(internal)["image_stats"]["unattributed"] == 0
    print("PASS: delivered dataset images before jobs, multi-box counting, intentional empty approval, per-image rejection, deduplication, attribution across reassignment, partner isolation")
    return {"partner": partner["id"], "engagement": engagement["id"], "reviewer": people[0].pk,
        "annotator": people[1].pk, "job": job.pk, "task": task.pk}
