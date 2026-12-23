"""Partner accounts read job content only where their work needs it: annotators while annotating, partner admins never task-wide."""
import io
from uuid import uuid4

from test_acceptance_desk_live import storage_context  # sets up Django first

from django.contrib.auth import get_user_model
from PIL import Image as PillowImage
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from cvat.apps.dataset_hub.partner_views import engagements, partners
from cvat.apps.engine.models import Data, HubPartnerGroup, HubPartnerGroupMember, HubPartnerMember, Image, Job, Segment, Task
from storage_api.app import app
from storage_api.ingest import run_batch
from storage_api.models import CommitItem, IngestCommitRequest

ALLOWED = "allowed"  # the request passed authorization (fixture media may still fail to render)


def status(client: APIClient, method: str, url: str) -> int | str:
    try:
        response = getattr(client, method)(url, format="json")
    except Exception:  # noqa: BLE001 - an error after the permission check still means access was granted
        return ALLOWED
    return response.status_code


def test_partner_data_access():
    storage = storage_context()
    app.state.storage = storage
    database = storage.database
    tag = uuid4().hex[:6]
    roles = ["admin", "annotator", "reviewer", "partner_admin"]
    users = {role: get_user_model().objects.create_user(username=f"pda-{role}-{tag}", is_superuser=role == "admin",
        is_staff=role == "admin") for role in roles}
    dataset = uuid4()
    with database.comparison_connection() as db:
        for role, user in users.items():
            db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator) VALUES(%s,%s,%s,%s,%s)",
                (uuid4(), user.username, user.pk, role == "admin", role != "admin"))
        admin_hub = db.execute("SELECT user_id FROM users WHERE cvat_user_id=%s", (users["admin"].pk,)).fetchone()[0]
        db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Partner access',%s)",
            (dataset, str(dataset), admin_hub))
    items = []
    for page in range(4):
        output = io.BytesIO()
        PillowImage.new("RGB", (40, 30), (page * 50, 80, 120)).save(output, format="PNG")
        key = f"{storage.s3.raw_root}test/{uuid4().hex}.png"
        storage.s3.put_landing(key, output.getvalue(), "image/png")
        items.append(CommitItem(landing_key=key, original_name=f"pda-{page}.png"))
    report = run_batch(storage.s3, database, IngestCommitRequest(batch_id=uuid4().hex, dataset_id=dataset, source_system="test",
        items=items), 1, 1000000)
    hashes = [item.content_sha256 for item in report.items]
    data = Data.objects.create(size=4, stop_frame=3, image_quality=100, chunk_size=2)
    Image.objects.bulk_create([Image(data=data, path=f"{digest}.png", frame=index, width=40, height=30)
        for index, digest in enumerate(hashes)])
    task = Task.objects.create(name="Partner access", owner=users["admin"], data=data, mode="annotation", media_type="image")
    with database.comparison_connection() as db:
        db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','pda','test',true)",
            (task.pk, dataset))
        for digest in hashes:
            db.execute("INSERT INTO cvat_task_assets(task_id,content_sha256) VALUES(%s,%s)", (task.pk, bytes.fromhex(digest)))

    factory = APIRequestFactory()

    def admin_call(view, body):
        request = factory.post("/", body, format="json")
        force_authenticate(request, user=users["admin"])
        response = view(request)
        assert response.status_code == 200, response.data
        return response.data

    name = f"Partner access {tag}"
    members = [{"user_id": users[role].pk, "reviewer": role != "annotator"} for role in roles if role != "admin"]
    partner = next(row for row in admin_call(partners, {"name": name, "members": members}) if row["name"] == name)
    admin_call(engagements, {"dataset_id": str(dataset), "partner_id": partner["id"], "max_active_jobs": 5, "max_rejections": 3})
    HubPartnerMember.objects.filter(partner_id=partner["id"], user=users["partner_admin"]).update(administrator=True)
    group = HubPartnerGroup.objects.create(partner_id=partner["id"], name=f"G {tag}")
    group.reviewers.add(HubPartnerMember.objects.get(partner_id=partner["id"], user=users["reviewer"]))
    HubPartnerGroupMember.objects.create(group=group, member=HubPartnerMember.objects.get(partner_id=partner["id"], user=users["annotator"]))
    working = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=1), type="annotation",
        stage="annotation", state="in progress", assignee=users["annotator"], hub_group=group)
    submitted = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=2, stop_frame=3), type="annotation",
        stage="validation", state="in progress", assignee=users["annotator"], hub_group=group)

    def content(job: Job) -> list[str]:
        frame = job.segment.start_frame
        return [
            f"/api/jobs/{job.pk}/data?type=frame&number={frame}&quality=compressed",
            f"/api/jobs/{job.pk}/data?type=chunk&number=0&quality=compressed",
            f"/api/jobs/{job.pk}/annotations",
            f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/frames/{frame}/document-labels",
            f"/api/jobs/{job.pk}/data/meta",
        ]

    def client_for(role: str) -> APIClient:
        client = APIClient()
        client.force_authenticate(user=users[role])
        return client

    annotator = client_for("annotator")
    # The annotator keeps the job rows for both jobs, but images and labels only while annotating.
    assert status(annotator, "get", "/api/jobs") == 200
    assert annotator.get("/api/jobs", format="json").json()["count"] == 2
    for job in (working, submitted):
        assert status(annotator, "get", f"/api/jobs/{job.pk}") == 200
    assert {url: status(annotator, "get", url) for url in content(working)} == {url: (200 if "annotations" in url or "labels" in url
        or url.endswith("/meta") else ALLOWED) for url in content(working)}
    assert status(annotator, "get", f"/api/jobs/{working.pk}/data?type=frame&number=0&quality=original") == 403
    assert {url: status(annotator, "get", url) for url in content(submitted)} == {url: 403 for url in content(submitted)}
    assert status(annotator, "put", f"/api/jobs/{submitted.pk}/annotations") == 403
    # Pulling the submitted job back into annotation would reopen it, so the stage change is refused too.
    assert annotator.patch(f"/api/jobs/{submitted.pk}", {"stage": "annotation"}, format="json").status_code == 403
    submitted.refresh_from_db()
    assert submitted.stage == "validation"

    # Reviewers of the group still read the submitted job; only the partner admin's task-wide reads closed.
    reviewer = client_for("reviewer")
    for url in content(submitted):
        assert status(reviewer, "get", url) in {200, ALLOWED}, url
    partner_admin = client_for("partner_admin")
    for url in content(submitted):
        assert status(partner_admin, "get", url) in {200, ALLOWED}, url
    assert status(partner_admin, "get", f"/api/tasks/{task.pk}") == 200
    for url in (f"/api/tasks/{task.pk}/data?type=chunk&number=0&quality=compressed", f"/api/tasks/{task.pk}/annotations",
            f"/api/tasks/{task.pk}/data/meta"):
        assert status(partner_admin, "get", url) == 403, url

    # HEAD has no permission mapping on job data: refused with 405 rather than an assertion crash.
    for role in ("annotator", "admin"):
        response = client_for(role).head(f"/api/jobs/{working.pk}/data?type=frame&number=0&quality=original")
        assert response.status_code == 405, (role, response.status_code)
