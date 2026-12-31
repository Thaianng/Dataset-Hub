"""Acceptance desk against the hubtest databases: pool, distribution, holder gate, transfer, sample, bulk accept, return."""
import io
import json
import os
import time
import zipfile
from uuid import uuid4

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
import django
django.setup()

from django.contrib.auth import get_user_model
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from cvat.apps.dataset_hub import acceptance_desk as views
from cvat.apps.dataset_hub.acceptance_returns import returned
from cvat.apps.dataset_hub.frame_review_views import frame_review
from cvat.apps.dataset_hub.partner_views import engagements, manage_engagement, partners
from cvat.apps.engine.models import (
    Data, HubAcceptanceAssignment, HubAcceptanceSample, HubAuditEvent, HubDatasetEngagement, HubFrameReview, Image, Job, Label, Segment, Task,
)
from storage_api.app import DatabaseConnector, IcebergConnector, S3Connector, StorageContext, app, sql_catalog
from storage_api.settings import load_settings


def storage_context() -> StorageContext:
    settings = load_settings()
    assert "partner_review_metadata_test" in settings.database_url
    database = DatabaseConnector(settings.database_url, 1, 3)
    database.open()
    s3 = S3Connector(internal_endpoint=settings.s3_internal_endpoint, public_endpoint=settings.s3_public_endpoint,
        access_key_id=settings.s3_access_key_id, secret_access_key=settings.s3_secret_access_key,
        region=settings.s3_region, addressing_style=settings.s3_addressing_style, bucket=settings.s3_bucket,
        key_prefix=settings.s3_key_prefix, presigned_url_ttl_seconds=settings.presigned_url_ttl_seconds, max_pool_connections=2)
    iceberg = IcebergConnector(sql_catalog(database_url=settings.database_url, warehouse=f"s3://{settings.s3_bucket}/{s3.curated_root}iceberg",
        s3_endpoint=settings.s3_internal_endpoint, access_key_id=settings.s3_access_key_id,
        secret_access_key=settings.s3_secret_access_key, region=settings.s3_region, addressing_style=settings.s3_addressing_style))
    return StorageContext(settings, database, s3, iceberg)


def test_image_count_matches_segment_membership():
    """Acceptance balancing reads image counts from columns; they must equal the frames CVAT puts in each job."""
    from cvat.apps.dataset_hub.job_frames import image_count, image_count_fields, relative_frames

    owner = get_user_model().objects.create_user(username=f"image-count-{uuid4().hex[:10]}")
    cases = [  # (data start, data stop, frame filter, [(segment type, start, stop, frames)])
        (0, 9, "", [("range", 0, 3, []), ("range", 8, 12, []), ("specific_frames", 0, 9, [1, 3, 3, 5, 40])]),
        (1, 19, "step=2", [("range", 0, 4, []), ("range", 7, 12, []), ("specific_frames", 0, 9, [1, 3, 4, 7, 19, 21])]),
    ]
    jobs = []
    for data_start, data_stop, frame_filter, segments in cases:
        data = Data.objects.create(size=data_stop + 1, start_frame=data_start, stop_frame=data_stop, frame_filter=frame_filter,
            image_quality=100, chunk_size=2)
        task = Task.objects.create(name="image count", owner=owner, data=data, mode="annotation", media_type="image")
        made = Segment.objects.bulk_create([Segment(task=task, type=kind, start_frame=start, stop_frame=stop, frames=frames)
            for kind, start, stop, frames in segments])
        jobs += [Job.objects.create(segment=segment, type="annotation", stage="acceptance", state="new") for segment in made]
    counted = {pk: image_count(*segment) for pk, *segment in
        Job.objects.filter(pk__in=[job.pk for job in jobs]).values_list("pk", *image_count_fields())}
    expected = {job.pk: len(relative_frames(Job.objects.select_related("segment__task__data").get(pk=job.pk))) for job in jobs}
    assert counted == expected and sorted(expected.values()) != [4] * len(jobs), (counted, expected)


def test_acceptance_desk():
    from django.conf import settings as django_settings
    assert django_settings.DATABASES["default"]["NAME"] == "partner_review_cvat_test"
    storage = storage_context()
    app.state.storage = storage
    database = storage.database
    # 0 superuser, 1 and 2 Hub administrators, 3 annotator, 4 partner reviewer, 5 Hub administrator outside the pool.
    roles = ["super", "admin", "admin", "annotator", "annotator", "admin"]
    users = [get_user_model().objects.create_user(username=f"acceptance-{role}-{uuid4().hex[:10]}",
        is_superuser=role == "super", is_staff=role == "super") for role in roles]
    dataset = uuid4()
    with database.comparison_connection() as db:
        for user, role in zip(users, roles):
            db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator) VALUES(%s,%s,%s,%s,%s)",
                (uuid4(), user.username, user.pk, role in {"super", "admin"}, role == "annotator"))
        owner = db.execute("SELECT user_id FROM users WHERE cvat_user_id=%s", (users[0].pk,)).fetchone()[0]
        db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Acceptance fixture',%s)",
            (dataset, str(dataset), owner))
    from PIL import Image as PillowImage
    from storage_api.ingest import run_batch
    from storage_api.models import CommitItem, IngestCommitRequest
    items = []
    for frame in range(6):
        output = io.BytesIO()
        PillowImage.new("RGB", (32, 32), (frame * 40, 90, 200)).save(output, format="PNG")
        key = f"{storage.s3.raw_root}test/{uuid4().hex}.png"
        storage.s3.put_landing(key, output.getvalue(), "image/png")
        items.append(CommitItem(landing_key=key, original_name=f"page-{frame}.png"))
    report = run_batch(storage.s3, database, IngestCommitRequest(batch_id=uuid4().hex, dataset_id=dataset,
        source_system="test", items=items), 1, 1000000)
    hashes = [item.content_sha256 for item in report.items]
    assert all(hashes) and len(set(hashes)) == 6, report
    data = Data.objects.create(size=6, stop_frame=5, image_quality=100, chunk_size=2)
    Image.objects.bulk_create([Image(data=data, path=f"{digest}.png", frame=i, width=32, height=32) for i, digest in enumerate(hashes)])
    task = Task.objects.create(name="Acceptance fixture", owner=users[0], data=data, mode="annotation", media_type="image")
    jobs = [Job.objects.create(segment=Segment.objects.create(task=task, start_frame=2 * i, stop_frame=2 * i + 1),
        type="annotation", stage="annotation", state="new") for i in range(3)]
    with database.comparison_connection() as db:
        db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','fixture','test',true)",
            (task.pk, dataset))
        for digest in hashes:
            db.execute("INSERT INTO cvat_task_assets(task_id,content_sha256) VALUES(%s,%s)", (task.pk, bytes.fromhex(digest)))
    label = Label.objects.create(task=task, name="paragraph", type="rectangle")
    factory = APIRequestFactory()

    def call(view, actor, method, body, status, **kwargs):
        request = getattr(factory, method)("/", body, format="json")
        force_authenticate(request, user=users[actor])
        response = view(request, **kwargs)
        assert response.status_code == status, (view.__name__, response.status_code, response.data)
        return response.data

    def patch(actor, job, body, status):
        client = APIClient()
        client.force_authenticate(user=users[actor])
        response = client.patch(f"/api/jobs/{job.pk}", body, format="json")
        assert response.status_code == status, (response.status_code, response.content)
        job.refresh_from_db()

    partner_name = str(uuid4())
    partner = next(item for item in call(partners, 0, "post", {"name": partner_name, "members": [
        {"user_id": users[4].pk, "reviewer": True}, {"user_id": users[3].pk, "reviewer": False}]}, 200) if item["name"] == partner_name)
    page = call(engagements, 0, "post", {"dataset_id": str(dataset), "partner_id": partner["id"], "max_active_jobs": 5, "max_rejections": 3}, 200)
    engagement = next(item for item in page["items"] if item["dataset_id"] == str(dataset))["id"]

    def to_acceptance(job):
        call(manage_engagement, 0, "post", {"job_id": job.pk, "user_id": users[3].pk}, 200, engagement_id=engagement)
        job.refresh_from_db()
        if job is jobs[0]:
            client = APIClient()
            client.force_authenticate(user=users[3])
            shape = {"type": "rectangle", "frame": job.segment.start_frame, "label_id": label.pk, "points": [0, 0, 10, 10],
                "occluded": False, "outside": False, "z_order": 0, "rotation": 0, "group": 0, "attributes": []}
            response = client.patch(f"/api/jobs/{job.pk}/annotations?action=create",
                {"version": 0, "tags": [], "shapes": [shape], "tracks": []}, format="json")
            assert response.status_code == 200, response.content
        patch(3, job, {"stage": "validation", "state": "new"}, 200)
        for frame in range(job.segment.start_frame, job.segment.stop_frame + 1):
            review = call(frame_review, 4, "get", {}, 200, job_id=job.pk, frame=frame)
            call(frame_review, 4, "post", {"revision": review["revision"], "action": "accepted", "reason": ""}, 200, job_id=job.pk, frame=frame)
        patch(4, job, {"stage": "acceptance", "state": "new"}, 200)

    desk = lambda actor, status=200: call(views.acceptance, actor, "get", {}, status, engagement_id=engagement)
    desk(3, 403)
    assert desk(1)["unassigned_jobs"] == 0
    call(views.acceptance, 1, "put", {"reviewers": [1, users[3].pk], "auto_assign": False}, 400, engagement_id=engagement)
    state = call(views.acceptance, 0, "put", {"reviewers": [users[1].pk, users[2].pk], "auto_assign": False}, 200, engagement_id=engagement)
    assert [row["id"] for row in state["reviewers"]] == [users[1].pk, users[2].pk] and state["auto_assign"] is False

    # Without automatic routing, jobs entering acceptance wait in the unassigned queue.
    to_acceptance(jobs[0])
    to_acceptance(jobs[1])
    assert desk(0)["unassigned_jobs"] == 2
    call(views.distribute, 0, "post", {"mode": "counts", "counts": [{"user_id": users[1].pk, "jobs": 3}]}, 409, engagement_id=engagement)
    call(views.distribute, 0, "post", {"mode": "counts", "counts": [{"user_id": users[5].pk, "jobs": 1}]}, 400, engagement_id=engagement)
    state = call(views.distribute, 0, "post", {"mode": "counts", "counts": [{"user_id": users[1].pk, "jobs": 1}]}, 200, engagement_id=engagement)
    assert state["unassigned_jobs"] == 1
    state = call(views.distribute, 0, "post", {"mode": "equal"}, 200, engagement_id=engagement)
    loads = {row["id"]: row["open_jobs"] for row in state["reviewers"]}
    assert state["unassigned_jobs"] == 0 and loads == {users[1].pk: 1, users[2].pk: 1}, state["reviewers"]
    # Balancing counts the images the desk shows, not the segment's frame range.
    assert views.open_loads(HubDatasetEngagement.objects.get(pk=engagement), [users[1].pk, users[2].pk]) == {
        row["id"]: row["open_images"] for row in state["reviewers"]} == {users[1].pk: 2, users[2].pk: 2}

    # With routing on, the next job goes to an administrator of the pool on entering acceptance.
    # A member limited to transferred jobs is skipped by routing; leaving manual_only out keeps the setting.
    pair = [users[1].pk, users[2].pk]
    call(views.acceptance, 0, "put", {"reviewers": pair, "auto_assign": True, "manual_only": [users[5].pk]}, 400,
        engagement_id=engagement)
    state = call(views.acceptance, 0, "put", {"reviewers": pair, "auto_assign": True, "manual_only": [users[1].pk]}, 200,
        engagement_id=engagement)
    assert {row["id"]: row["auto_assign"] for row in state["reviewers"]} == {users[1].pk: False, users[2].pk: True}
    state = call(views.acceptance, 0, "put", {"reviewers": pair, "auto_assign": True}, 200, engagement_id=engagement)
    assert {row["id"]: row["auto_assign"] for row in state["reviewers"]} == {users[1].pk: False, users[2].pk: True}
    to_acceptance(jobs[2])
    assert HubAcceptanceAssignment.objects.get(job=jobs[2]).reviewer_id == users[2].pk
    call(views.acceptance, 0, "put", {"reviewers": pair, "auto_assign": True, "manual_only": []}, 200, engagement_id=engagement)

    holder = {job.pk: HubAcceptanceAssignment.objects.get(job=job).reviewer_id for job in jobs}
    first = next(job for job in jobs if holder[job.pk] == users[1].pk)
    # Only the holder (or a superuser) may move an acceptance job.
    patch(2, first, {"state": "completed"}, 403)
    call(views.transfer, 2, "post", {"job_ids": [first.pk], "user_id": users[2].pk}, 403, engagement_id=engagement)
    call(views.transfer, 1, "post", {"job_ids": [first.pk], "user_id": users[5].pk}, 400, engagement_id=engagement)
    mine = [job.pk for job in jobs if holder[job.pk] == users[1].pk]
    state = call(views.transfer, 1, "post", {"job_ids": mine, "user_id": users[2].pk}, 200, engagement_id=engagement)
    assert {row["reviewer"] for row in state["jobs"]} == {users[2].pk}

    # Sample every image of administrator 2's three jobs; nothing is accepted until every image is judged.
    call(views.create_sample, 1, "post", {"percent": 5}, 409, engagement_id=engagement)
    state = call(views.create_sample, 2, "post", {"percent": 100, "minimum": 1}, 200, engagement_id=engagement)
    sample = state["sample"]
    assert len(sample["items"]) == 6 and sorted(sample["jobs"]) == sorted(job.pk for job in jobs)
    assert {item["content_sha256"] for item in sample["items"]} == set(hashes)
    call(views.sample, 1, "patch", {"item": 0, "verdict": "passed"}, 403, engagement_id=engagement, sample_id=sample["id"])
    call(views.accept_sample, 2, "post", {"job_ids": sample["jobs"]}, 409, engagement_id=engagement, sample_id=sample["id"])
    bad = next(item for item in sample["items"] if item["job"] == jobs[1].pk)
    call(views.sample, 2, "patch", {"item": bad["index"], "verdict": "failed", "note": ""}, 400, engagement_id=engagement, sample_id=sample["id"])
    for item in sample["items"]:
        verdict = "failed" if item["index"] == bad["index"] else "passed"
        updated = call(views.sample, 2, "patch", {"item": item["index"], "verdict": verdict, "note": "Box misses the stamp"}, 200,
            engagement_id=engagement, sample_id=sample["id"])
    assert (updated["passed"], updated["failed"], updated["pending"]) == (5, 1, 0)
    results = call(views.accept_sample, 2, "post", {"job_ids": sample["jobs"]}, 200, engagement_id=engagement, sample_id=sample["id"])["results"]
    outcome = {row["job"]: row for row in results}
    assert not outcome[jobs[1].pk]["ok"] and "failed" in outcome[jobs[1].pk]["error"], outcome
    for job in (jobs[0], jobs[2]):
        assert outcome[job.pk]["ok"], outcome
        job.refresh_from_db()
        assert (job.stage, job.state) == ("acceptance", "completed")
    assert HubDatasetEngagement.objects.get(pk=engagement).accepted_by == users[2].pk

    # The accepted list names who accepted each job and how; the open list no longer shows them.
    call(views.accepted, 3, "get", {}, 403, engagement_id=engagement)
    done = call(views.accepted, 1, "get", {}, 200, engagement_id=engagement)
    assert [row["id"] for row in done["jobs"]] == sorted([jobs[0].pk, jobs[2].pk])
    assert {row["accepted_by"] for row in done["jobs"]} == {users[2].pk} and {row["via"] for row in done["jobs"]} == {"sample"}
    assert all(row["viewed"] is None for row in done["jobs"])
    assert all(row["images"] == 2 and row["annotator"] == users[3].pk and row["validator"] == users[4].pk for row in done["jobs"])
    assert done["people"][users[2].pk] and not {jobs[0].pk, jobs[2].pk} & {row["id"] for row in desk(2)["jobs"]}

    # The failed job returns to validation with the sampled image rejected under the administrator's note.
    call(views.return_job, 2, "post", {"job_id": jobs[0].pk}, 409, engagement_id=engagement, sample_id=sample["id"])
    call(views.return_job, 2, "post", {"job_id": jobs[1].pk}, 200, engagement_id=engagement, sample_id=sample["id"])
    jobs[1].refresh_from_db()
    assert (jobs[1].stage, jobs[1].state) == ("validation", "new")
    rejected = HubFrameReview.objects.get(job=jobs[1], frame=bad["frame"])
    assert rejected.decision == "rejected" and rejected.reason == "Nghiệm thu: Box misses the stamp"
    assert HubAcceptanceSample.objects.get(pk=sample["id"]).closed_at is not None
    assert desk(2)["sample"] is None

    def approve_again():
        for frame in range(jobs[1].segment.start_frame, jobs[1].segment.stop_frame + 1):
            review = call(frame_review, 4, "get", {}, 200, job_id=jobs[1].pk, frame=frame)
            call(frame_review, 4, "post", {"revision": review["revision"], "action": "accepted", "reason": ""}, 200,
                job_id=jobs[1].pk, frame=frame)
        patch(4, jobs[1], {"stage": "acceptance", "state": "new"}, 200)

    def returned_row():
        listed = call(returned, 1, "get", {}, 200, engagement_id=engagement)
        assert [row["id"] for row in listed["jobs"]] == [jobs[1].pk] and desk(1)["returned_jobs"] == 1
        row = listed["jobs"][0]
        assert row["returned_by"] == users[2].pk and listed["people"][users[2].pk] and row["images"] == 2
        return row["via"], row["stage"], [(note["frame"], note["text"]) for note in row["notes"]]

    call(returned, 3, "get", {}, 403, engagement_id=engagement)
    assert returned_row() == ("sample", "validation", [(bad["frame"], "Box misses the stamp")])

    # Back in acceptance, the job returns to the administrator who held it and stays on the returned list.
    approve_again()
    assert HubAcceptanceAssignment.objects.get(job=jobs[1]).reviewer_id == users[2].pk
    assert returned_row()[:2] == ("sample", "acceptance")

    # Returns made in CVAT are audited once each: asking for another review, with the open issues as its reasons, then rejecting the job.
    audited = lambda: HubAuditEvent.objects.filter(action="acceptance.returned", job_id=jobs[1].pk).count()
    patch(2, jobs[1], {"stage": "validation", "state": "new"}, 200)
    assert returned_row() == ("cvat", "validation", []) and audited() == 2
    approve_again()
    client = APIClient()
    client.force_authenticate(user=users[2])
    frame = jobs[1].segment.start_frame
    response = client.post("/api/issues", {"job": jobs[1].pk, "frame": frame, "position": [0, 0, 5, 5],
        "message": "Table is cut"}, format="json")
    assert response.status_code == 201, response.content
    jobs[1].refresh_from_db()
    assert jobs[1].stage == "acceptance" and audited() == 2, "an issue noted during acceptance does not return the job"
    patch(2, jobs[1], {"state": "completed"}, 409)
    patch(2, jobs[1], {"stage": "validation", "state": "new"}, 200)
    assert returned_row() == ("cvat", "validation", [(frame, "Table is cut")]) and audited() == 3
    # The returner then rejects the whole job at validation: still one return, with that reason added.
    review = call(frame_review, 2, "get", {}, 200, job_id=jobs[1].pk, frame=frame)
    call(frame_review, 2, "post", {"revision": review["revision"], "action": "reject_all", "reason": "Redo the tables"}, 200,
        job_id=jobs[1].pk, frame=frame)
    patch(2, jobs[1], {"state": "rejected"}, 200)
    assert returned_row() == ("cvat", "annotation", [(frame, "Table is cut"), (None, "Redo the tables")]) and audited() == 3
    assert client.patch(f"/api/issues/{response.json()['id']}", {"resolved": True}, format="json").status_code == 200
    if jobs[1].assignee_id is None:
        call(manage_engagement, 0, "post", {"job_id": jobs[1].pk, "user_id": users[3].pk}, 200, engagement_id=engagement)
    patch(3, jobs[1], {"stage": "validation", "state": "new"}, 200)
    approve_again()
    # Removing an administrator from the pool releases their open jobs; a superuser may still act on any job.
    state = call(views.acceptance, 0, "put", {"reviewers": [users[1].pk], "auto_assign": True}, 200, engagement_id=engagement)
    assert state["unassigned_jobs"] == 1 and not HubAcceptanceAssignment.objects.filter(job=jobs[1]).exists()
    call(views.distribute, 0, "post", {"mode": "equal"}, 200, engagement_id=engagement)

    # Job downloads cover exactly the jobs' images.
    from storage_api.cvat_sync import job_assets
    from storage_api.dataset_export_plan import live_files
    mapping, tasks = job_assets(storage, dataset, [jobs[0].pk, jobs[2].pk])
    assert mapping == {str(jobs[0].pk): sorted(hashes[0:2]), str(jobs[2].pk): sorted(hashes[4:6])} and tasks == {task.pk}
    try:
        job_assets(storage, dataset, [jobs[0].pk, 10**9])
        raise AssertionError("A job outside the dataset was accepted")
    except ValueError as error:
        assert "1000000000" in str(error)
    assert [item.content_sha256 for item in live_files(storage, dataset, [bytes.fromhex(hashes[0])])
        if item.annotation_set_id is None] == [hashes[0]]
    from starlette.requests import Request
    from storage_api.routers.dataset_exports import ExportRequest, create_export
    request = Request({"type": "http", "app": app, "headers": [], "client": ("127.0.0.1", 1),
        "state": {"current_user": database.resolve_cvat_user(users[2].pk)}})
    created = create_export(dataset, ExportRequest(dataset_version=None, cvat_job_ids=[jobs[2].pk, jobs[0].pk]), request)
    again = create_export(dataset, ExportRequest(dataset_version=None, cvat_job_ids=[jobs[0].pk, jobs[2].pk]), request)
    whole = create_export(dataset, ExportRequest(dataset_version=None), request)
    single = create_export(dataset, ExportRequest(dataset_version=None, cvat_job_ids=[jobs[1].pk]), request)
    assert created.export_id == again.export_id != whole.export_id
    assert created.filename.endswith("-2-jobs.zip") and single.filename.endswith(f"-job-{jobs[1].pk}.zip")
    with database.comparison_connection() as db:
        stored = db.execute("SELECT cvat_job_ids FROM dataset_exports WHERE export_id=%s", (created.export_id,)).fetchone()[0]
        db.execute("UPDATE dataset_exports SET state='cancelled' WHERE dataset_id=%s AND export_id<>%s", (dataset, created.export_id))
    assert stored == sorted([jobs[0].pk, jobs[2].pk])
    # The server's ZIP worker builds the two-job archive: their four images, job 0's label file, and the job map.
    for _ in range(240):
        with database.comparison_connection() as db:
            row = db.execute("SELECT state,error,s3_key,size_bytes FROM dataset_exports WHERE export_id=%s", (created.export_id,)).fetchone()
        if row[0] in {"ready", "failed"}:
            break
        time.sleep(0.5)
    assert row[0] == "ready", row
    archive = zipfile.ZipFile(io.BytesIO(storage.s3.read_object(storage.s3.bucket, row[2], row[3], "test archive")))
    manifest = json.loads(archive.read("manifest.json"))
    images = [item for item in manifest["files"] if item["annotation_set_id"] is None]
    labels = [item for item in manifest["files"] if item["annotation_set_id"] is not None]
    assert sorted(item["content_sha256"] for item in images) == sorted(hashes[0:2] + hashes[4:6]), images
    # One canonical label file per job, each referencing only that job's images; nothing from job 1.
    covered = sorted(sorted(reference["content_sha256"] for reference in item["references"]) for item in labels)
    assert covered == sorted([sorted(hashes[0:2]), sorted(hashes[4:6])]), labels
    assert {item["path"] for item in manifest["files"]} <= set(archive.namelist())
    assert manifest["cvat_jobs"] == mapping, manifest["cvat_jobs"]
    with database.comparison_connection() as db:
        db.execute("UPDATE dataset_exports SET state='cancelled' WHERE export_id=%s", (created.export_id,))
    # Accepting the last job starts the release worker, which holds the dataset lock; do it after the download.
    patch(0, jobs[1], {"state": "completed"}, 200)
    database.close()
    print("PASS: acceptance pool, distribution, routing, holder gate, transfer, sample, bulk accept, return, job downloads")


if __name__ == "__main__":
    test_acceptance_desk()
