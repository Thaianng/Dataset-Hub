"""When a sprint ends the partner becomes read-only and unfinished jobs move to acceptance, once per sprint."""
import io
from datetime import timedelta
from uuid import uuid4

from test_acceptance_desk_live import storage_context  # sets up Django first

from django.contrib.auth import get_user_model
from PIL import Image as PillowImage
from rest_framework.exceptions import APIException
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from cvat.apps.dataset_hub.frame_review import invalidate_reviews
from cvat.apps.dataset_hub.partner_views import engagements, partners
from cvat.apps.dataset_hub.sprint_lock import engagement_locked, hand_over_ended_sprints, job_locked, sprint_today
from cvat.apps.engine.models import (
    Data, HubJobHandover, HubPartnerMember, HubPartnerSprint, HubSprintHandover, Image, Issue, Job, Segment, Task,
)
from cvat.apps.engine.serializers import JobWriteSerializer
from storage_api.app import app
from storage_api.ingest import run_batch
from storage_api.models import CommitItem, IngestCommitRequest


def move(job: Job, actor: int, **values: str) -> int | None:
    """Apply a workflow change the way the acceptance desk does; return the HTTP status of a refusal."""
    try:
        serializer = JobWriteSerializer(Job.objects.get(pk=job.pk), data=values, partial=True, context={"hub_actor_id": actor})
        serializer.is_valid(raise_exception=True)
        serializer.save()
    except APIException as error:
        return error.status_code
    return None


def test_sprint_end_locks_partner_and_hands_over():
    storage = storage_context()
    app.state.storage = storage
    database = storage.database
    tag = uuid4().hex[:6]
    roles = ["admin", "annotator", "reviewer", "partner_admin"]
    users = {role: get_user_model().objects.create_user(username=f"lock-{role}-{tag}", is_superuser=role == "admin",
        is_staff=role == "admin") for role in roles}
    dataset = uuid4()
    with database.comparison_connection() as db:
        for role, user in users.items():
            db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator) VALUES(%s,%s,%s,%s,%s)",
                (uuid4(), user.username, user.pk, role == "admin", role != "admin"))
        owner = db.execute("SELECT user_id FROM users WHERE cvat_user_id=%s", (users["admin"].pk,)).fetchone()[0]
        db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Sprint lock',%s)", (dataset, str(dataset), owner))
    items = []
    for page in range(8):
        output = io.BytesIO()
        PillowImage.new("RGB", (40, 30), (page * 30, 90, 140)).save(output, format="PNG")
        key = f"{storage.s3.raw_root}test/{uuid4().hex}.png"
        storage.s3.put_landing(key, output.getvalue(), "image/png")
        items.append(CommitItem(landing_key=key, original_name=f"lock-{page}.png"))
    report = run_batch(storage.s3, database, IngestCommitRequest(batch_id=uuid4().hex, dataset_id=dataset, source_system="test",
        items=items), 1, 1000000)
    hashes = [item.content_sha256 for item in report.items]
    data = Data.objects.create(size=8, stop_frame=7, image_quality=100, chunk_size=2)
    Image.objects.bulk_create([Image(data=data, path=f"{digest}.png", frame=index, width=40, height=30)
        for index, digest in enumerate(hashes)])
    task = Task.objects.create(name="Sprint lock", owner=users["admin"], data=data, mode="annotation", media_type="image")
    with database.comparison_connection() as db:
        db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','lock','test',true)",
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

    name = f"Sprint lock {tag}"
    members = [{"user_id": users[role].pk, "reviewer": role != "annotator"} for role in roles if role != "admin"]
    partner = next(row for row in admin_call(partners, {"name": name, "members": members}) if row["name"] == name)
    page = admin_call(engagements, {"dataset_id": str(dataset), "partner_id": partner["id"], "max_active_jobs": 5, "max_rejections": 3})
    engagement_id = next(item for item in page["items"] if item["dataset_id"] == str(dataset))["id"]
    HubPartnerMember.objects.filter(partner_id=partner["id"], user=users["partner_admin"]).update(administrator=True)

    def job(index: int, stage: str, state: str = "in progress") -> Job:
        return Job.objects.create(segment=Segment.objects.create(task=task, start_frame=2 * index, stop_frame=2 * index + 1),
            type="annotation", stage=stage, state=state, assignee=users["annotator"])

    annotating, reviewing, accepting, returning = job(0, "annotation"), job(1, "validation", "new"), job(2, "acceptance", "new"), job(3, "annotation")
    issue = Issue.objects.create(job=reviewing, frame=2, position=[0, 0, 10, 10], owner=users["reviewer"], resolved=False)

    today = sprint_today()
    sprint = HubPartnerSprint.objects.create(partner_id=partner["id"], name=f"S1 {tag}", starts_on=today - timedelta(days=10),
        ends_on=today - timedelta(days=1))
    sprint.engagements.set([engagement_id])
    assert engagement_locked(engagement_id)
    assert job_locked(users["annotator"].pk, annotating) and not job_locked(users["admin"].pk, annotating)

    def client(role: str) -> APIClient:
        result = APIClient()
        result.force_authenticate(user=users[role])
        return result

    # Partner accounts keep reading but cannot label, review, raise issues or assign once the sprint ended.
    reviewer, partner_admin, annotator = client("reviewer"), client("partner_admin"), client("annotator")
    assert reviewer.get(f"/api/jobs/{reviewing.pk}").status_code == 200
    assert reviewer.get(f"/api/jobs/{reviewing.pk}/annotations").status_code == 200
    assert reviewer.put(f"/api/jobs/{reviewing.pk}/annotations", {"version": 0, "tags": [], "shapes": [], "tracks": []},
        format="json").status_code == 403
    assert annotator.put(f"/api/jobs/{annotating.pk}/annotations", {"version": 0, "tags": [], "shapes": [], "tracks": []},
        format="json").status_code == 403
    assert annotator.patch(f"/api/jobs/{annotating.pk}", {"stage": "validation"}, format="json").status_code == 403
    assert reviewer.post(f"/api/dataset-hub/v1/cvat/jobs/{reviewing.pk}/frames/2/review",
        {"action": "accepted", "revision": "x"}, format="json").status_code == 403
    assert reviewer.post("/api/issues", {"job": reviewing.pk, "frame": 2, "position": [0, 0, 5, 5],
        "message": "late"}, format="json").status_code == 403
    assert partner_admin.post(f"/api/dataset-hub/v1/engagements/{engagement_id}",
        {"job_id": returning.pk, "user_id": users["annotator"].pk}, format="json").status_code == 403

    # The worker hands the engagement over once: unfinished jobs go to acceptance, accepted ones stay put.
    hand_over_ended_sprints()
    moved = {annotating.pk, reviewing.pk, returning.pk}
    assert set(HubSprintHandover.objects.get(sprint=sprint).job_ids) == moved
    assert {row.pk: (row.stage, row.state) for row in Job.objects.filter(pk__in=moved | {accepting.pk})} == {
        **{pk: ("acceptance", "new") for pk in moved}, accepting.pk: ("acceptance", "new")}
    assert set(HubJobHandover.objects.filter(sprint=sprint).values_list("job_id", flat=True)) == moved
    assert not set(hand_over_ended_sprints()) & moved
    listed = next(row for row in client("admin").get("/api/dataset-hub/v1/partner-sprints").json() if row["id"] == sprint.pk)
    assert listed["locked"] is True and listed["handover"]["jobs"] == 3, listed

    # Acceptance fixes handed-over jobs in place: edits keep them in acceptance, open issues still block,
    # partner approvals are not required.
    admin = users["admin"].pk
    invalidate_reviews(Job.objects.get(pk=reviewing.pk), {2}, admin, "Fixed in acceptance")
    assert Job.objects.get(pk=reviewing.pk).stage == "acceptance"
    assert move(reviewing, admin, state="completed") == 409
    Issue.objects.filter(pk=issue.pk).update(resolved=True)
    assert move(reviewing, admin, state="completed") is None
    assert move(annotating, admin, state="completed") is None
    assert move(accepting, admin, state="completed") == 409  # a normal job still needs the partner's approvals

    # A returned job is partner work again although the sprint is over: the reviewer sends it to the annotator,
    # who corrects and resubmits it, and the reviewer approves it back into acceptance.
    empty = {"version": 0, "tags": [], "shapes": [], "tracks": []}
    path = f"/api/jobs/{returning.pk}"

    def stage() -> tuple[str, str]:
        row = Job.objects.get(pk=returning.pk)
        return row.stage, row.state

    def review(action: str) -> None:
        for frame in (6, 7):
            url = f"/api/dataset-hub/v1/cvat/jobs/{returning.pk}/frames/{frame}/review"
            answer = reviewer.post(url, {"action": action, "revision": reviewer.get(url).json()["revision"]}, format="json")
            assert answer.status_code == 200, answer.content

    assert reviewer.put(f"{path}/annotations", empty, format="json").status_code == 403  # still in acceptance
    assert move(returning, admin, stage="validation", state="new") is None
    assert not HubJobHandover.objects.filter(job=returning).exists()
    assert engagement_locked(engagement_id)
    assert reviewer.put(f"{path}/annotations", empty, format="json").status_code == 200
    raised = reviewer.post("/api/issues", {"job": returning.pk, "frame": 6, "position": [0, 0, 5, 5],
        "message": "Box is loose"}, format="json")
    assert raised.status_code == 201, raised.content
    answer = reviewer.post(f"/api/dataset-hub/v1/cvat/jobs/{returning.pk}/frames/6/review", {"action": "reject_all",
        "reason": "Fix the boxes", "revision": reviewer.get(
            f"/api/dataset-hub/v1/cvat/jobs/{returning.pk}/frames/6/review").json()["revision"]}, format="json")
    assert answer.status_code == 200, answer.content
    if stage()[0] == "validation":
        assert reviewer.patch(path, {"state": "rejected"}, format="json").status_code == 200
    assert stage() == ("annotation", "rejected")
    assert partner_admin.post(f"/api/dataset-hub/v1/engagements/{engagement_id}",
        {"job_id": returning.pk, "user_id": users["annotator"].pk}, format="json").status_code == 200
    assert annotator.put(f"{path}/annotations", empty, format="json").status_code == 200
    assert reviewer.patch(f"/api/issues/{raised.json()['id']}", {"resolved": True}, format="json").status_code == 200
    submitted = annotator.patch(path, {"stage": "validation"}, format="json")
    assert submitted.status_code == 200, submitted.content
    review("accepted")
    if stage()[0] == "validation":
        sent = reviewer.patch(path, {"stage": "acceptance"}, format="json")
        assert sent.status_code == 200, sent.content
    assert stage() == ("acceptance", "new")
    assert reviewer.put(f"{path}/annotations", empty, format="json").status_code == 403

    # Everything else stays locked: work created after the handover, and engagement-wide changes.
    late = job(0, "annotation")
    assert annotator.put(f"/api/jobs/{late.pk}/annotations", empty, format="json").status_code == 403
    assert partner_admin.put(f"/api/dataset-hub/v1/engagements/{engagement_id}",
        {"max_active_jobs": 9, "max_rejections": 3}, format="json").status_code == 403

    # A new sprint lifts the lock.
    current = HubPartnerSprint.objects.create(partner_id=partner["id"], name=f"S2 {tag}", starts_on=today, ends_on=today + timedelta(days=7))
    current.engagements.set([engagement_id])
    assert not engagement_locked(engagement_id) and not job_locked(users["reviewer"].pk, late)
    assert annotator.put(f"/api/jobs/{late.pk}/annotations", empty, format="json").status_code == 200
