"""Run against disposable PostgreSQL databases; exercise actual DRF and native job serializers."""
import os
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
import django
django.setup()

from django.contrib.auth import get_user_model
from rest_framework.test import APIRequestFactory, APIClient, force_authenticate
from cvat.apps.engine.models import Data, Image, Task, Segment, Job, HubFrameReviewEvent, Label, HubFrameProgress
from cvat.apps.dataset_hub.frame_review_views import frame_review
from cvat.apps.dataset_hub.partner_views import partners, engagements, manage_engagement, person_quota
from storage_api.app import app, DatabaseConnector, StorageContext, S3Connector, IcebergConnector, sql_catalog
from storage_api.settings import load_settings


HUB_BINDING = "Dataset Hub Viettel S3"


@contextmanager
def isolated_cloud_binding() -> Iterator[None]:
    """The server keeps one Hub cloud binding and refuses a different prefix, so park the stack's own
    binding while this test binds its isolated prefix, then put the stack's binding back."""
    from cvat.apps.engine.models import CloudStorage
    parked = list(CloudStorage.objects.filter(display_name=HUB_BINDING).values_list("pk", flat=True))
    CloudStorage.objects.filter(pk__in=parked).update(display_name=f"{HUB_BINDING} (parked by test)")
    try:
        yield
    finally:
        for binding in CloudStorage.objects.filter(display_name=HUB_BINDING).exclude(pk__in=parked):
            if Data.objects.filter(cloud_storage=binding).exists():
                binding.display_name = f"Dataset Hub test binding {binding.pk}"
                binding.save(update_fields=["display_name"])
            else:
                binding.delete()
        CloudStorage.objects.filter(pk__in=parked).update(display_name=HUB_BINDING)


def test_workflow():
    with isolated_cloud_binding():
        run_workflow()


def run_workflow():
    os.environ["S3_KEY_PREFIX"] = "partner-release-test/" + uuid4().hex
    settings = load_settings()
    assert "partner_review_metadata_test" in settings.database_url
    from django.conf import settings as django_settings
    assert django_settings.DATABASES["default"]["NAME"] == "partner_review_cvat_test"
    database = DatabaseConnector(settings.database_url, 1, 3)
    database.open()
    s3 = S3Connector(internal_endpoint=settings.s3_internal_endpoint, public_endpoint=settings.s3_public_endpoint,
        access_key_id=settings.s3_access_key_id, secret_access_key=settings.s3_secret_access_key,
        region=settings.s3_region, addressing_style=settings.s3_addressing_style, bucket=settings.s3_bucket,
        key_prefix=settings.s3_key_prefix, presigned_url_ttl_seconds=settings.presigned_url_ttl_seconds, max_pool_connections=2)
    iceberg = IcebergConnector(sql_catalog(database_url=settings.database_url, warehouse=f"s3://{settings.s3_bucket}/{s3.curated_root}iceberg",
        s3_endpoint=settings.s3_internal_endpoint, access_key_id=settings.s3_access_key_id,
        secret_access_key=settings.s3_secret_access_key, region=settings.s3_region, addressing_style=settings.s3_addressing_style))
    app.state.storage = StorageContext(settings, database, s3, iceberg)
    users = [get_user_model().objects.create_user(username=f"partner-check-{uuid4().hex}", is_superuser=i == 0, is_staff=i == 0) for i in range(4)]
    ids = [uuid4() for user in users]
    dataset = uuid4()
    with database.comparison_connection() as db:
        for i, user in enumerate(users):
            db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator) VALUES(%s,%s,%s,%s,%s)",
                (ids[i], user.username, user.pk, i == 0, i != 0))
        db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Partner fixture',%s)", (dataset, str(dataset), ids[0]))
    data = Data.objects.create(size=2, stop_frame=1, image_quality=100, chunk_size=2)
    Image.objects.bulk_create([Image(data=data, path=f"page-{i}.png", frame=i, width=32, height=32) for i in range(2)])
    task = Task.objects.create(name="Partner fixture", owner=users[0], data=data, mode="annotation", media_type="image")
    job = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=0, stop_frame=1),
        type="annotation", stage="annotation", state="new")
    with database.comparison_connection() as db:
        db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','fixture','test',true)", (task.pk,dataset))
    factory = APIRequestFactory()
    def call(view, actor, method, body, status, **kwargs):
        request = getattr(factory, method)("/", body, format="json")
        force_authenticate(request, user=users[actor])
        response = view(request, **kwargs)
        assert response.status_code == status, (response.status_code, response.data)
        return response.data
    def transition(actor, body, status):
        workflow_client = APIClient()
        workflow_client.force_authenticate(user=users[actor])
        response = workflow_client.patch(f"/api/jobs/{job.pk}", body, format="json")
        assert response.status_code == status, (response.status_code, response.content)
        job.refresh_from_db()
    partner_name = str(uuid4())
    partner = next(item for item in call(partners, 0, "post", {"name":partner_name, "members":[{"user_id":users[1].pk,"reviewer":True},
        {"user_id":users[2].pk,"reviewer":False}]},200) if item["name"] == partner_name)
    call(partners, 2, "get", {},403)
    page = call(engagements,0,"post", {"dataset_id":str(dataset),"partner_id":partner["id"],"max_active_jobs":2,"max_rejections":1},200)
    engagement = next(item for item in page["items"] if item["dataset_id"]==str(dataset))
    call(engagements,0,"post", {"dataset_id":str(dataset),"partner_id":partner["id"],"max_active_jobs":2,"max_rejections":1},409)
    call(person_quota,3,"put",{"user_id":users[2].pk,"max_active_jobs":1,"max_rejections":1},403,engagement_id=engagement["id"])
    call(person_quota,1,"put",{"user_id":users[2].pk,"max_active_jobs":1,"max_rejections":1},200,engagement_id=engagement["id"])
    call(manage_engagement,3,"post",{"job_id":job.pk,"user_id":users[2].pk},403,engagement_id=engagement["id"])
    call(manage_engagement,1,"post",{"job_id":job.pk,"user_id":users[2].pk},200,engagement_id=engagement["id"])
    job.refresh_from_db()
    from partner_activity_checks import isolated_activity_events, verify_activity
    with isolated_activity_events() as events:
        verify_activity(events, engagement["id"], job, users[:3])
        from partner_sprint_checks import verify_sprints
        verify_sprints(events, engagement["id"], job, users)
    from audit_checks import verify_audit
    verify_audit(engagement["id"], job, users)
    client = APIClient()
    client.force_authenticate(user=users[1])
    assert client.get("/api/dataset-hub/v1/engagements").status_code == 200
    assert client.get(f"/api/jobs/{job.pk}").status_code == 200
    response = client.get("/api/jobs")
    assert response.status_code == 200, response.content
    assert job.pk in [row["id"] for row in response.data["results"]]
    outsider_client = APIClient()
    outsider_client.force_authenticate(user=users[3])
    assert outsider_client.get(f"/api/jobs/{job.pk}").status_code == 403
    assert outsider_client.get("/api/dataset-hub/v1/engagements").data["items"] == []
    label = Label.objects.create(task=task, name="paragraph", type="rectangle")
    shape = {"type":"rectangle","frame":0,"label_id":label.pk,"points":[0,0,10,10],
        "occluded":False,"outside":False,"z_order":0,"rotation":0,"group":0,"attributes":[]}
    response = client.patch(f"/api/jobs/{job.pk}/annotations?action=create", {"version":0,"tags":[],"shapes":[shape],"tracks":[]}, format="json")
    assert response.status_code == 200, (response.status_code, response.content)
    assert HubFrameProgress.objects.get(job=job,frame=0).edited_by == users[1].pk
    # The native Save button updates a new job's state after saving its annotations.
    transition(1, {"state": "in progress"}, 200)
    assert job.assignee_id == users[2].pk
    transition(1, {"stage": "validation", "state": "new"}, 403)
    transition(3, {"state": "in progress"}, 403)
    transition(2,{"stage":"validation","state":"new"},200)
    from partner_issue_checks import verify_issues
    verify_issues(app.state.storage, dataset, task, users)
    from partner_job_return_checks import verify_job_return
    verify_job_return(app.state.storage, dataset, task, users)
    from partner_notification_checks import verify_notifications
    verify_notifications(app.state.storage, dataset, task, users)
    from partner_question_checks import verify_questions
    verify_questions(app.state.storage, dataset, task, users)
    from job_loading_checks import verify_job_loading
    verify_job_loading(task, users[0], users[1], users[2], partner["id"])
    # The reviewer may correct submitted labels in place; the annotator is locked out until the job is returned.
    response = client.patch(f"/api/jobs/{job.pk}/annotations?action=create", {"version":0,"tags":[],"shapes":[],"tracks":[]}, format="json")
    assert response.status_code == 200, (response.status_code, response.content)
    annotator_client = APIClient()
    annotator_client.force_authenticate(user=users[2])
    response = annotator_client.patch(f"/api/jobs/{job.pk}/annotations?action=create", {"version":0,"tags":[],"shapes":[],"tracks":[]}, format="json")
    assert response.status_code == 403, (response.status_code, response.content)
    transition(1,{"stage":"acceptance","state":"new"},409)
    def get(frame, actor): return call(frame_review,actor,"get",{},200,job_id=job.pk,frame=frame)
    review = get(0,1)
    call(frame_review,2,"post",{"revision":review["revision"],"action":"accepted","reason":""},403,job_id=job.pk,frame=0)
    call(frame_review,1,"post",{"revision":review["revision"],"action":"approve_all","reason":""},403,job_id=job.pk,frame=0)
    call(frame_review,1,"post",{"revision":review["revision"],"action":"rejected","reason":""},400,job_id=job.pk,frame=0)
    def simultaneous_review(_):
        request = factory.post("/", {"revision":review["revision"],"action":"accepted","reason":""}, format="json")
        force_authenticate(request, user=users[1])
        return frame_review(request, job_id=job.pk, frame=0).status_code
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(simultaneous_review, range(2))) == [200, 409]
    issue_response = client.post("/api/issues", {"job": job.pk, "frame": 0,
        "position": [1, 1, 10, 10], "message": "Wrong box"}, format="json")
    assert issue_response.status_code == 201, issue_response.content
    issue_id = issue_response.data["id"]
    review=get(0,1)
    call(frame_review,1,"post",{"revision":review["revision"],"action":"rejected","reason":"Wrong box"},200,job_id=job.pk,frame=0)
    call(frame_review,1,"post",{"revision":review["revision"],"action":"accepted","reason":""},409,job_id=job.pk,frame=0)
    review=get(1,1)
    call(frame_review,1,"post",{"revision":review["revision"],"action":"accepted","reason":""},200,job_id=job.pk,frame=1)
    transition(1,{"stage":"annotation","state":"rejected","hub_rejected_frames":[0]},200)
    assert job.assignee_id is None
    call(manage_engagement,1,"post",{"job_id":job.pk,"user_id":users[2].pk},409,engagement_id=engagement["id"])
    call(manage_engagement,1,"post",{"job_id":job.pk,"user_id":users[1].pk},200,engagement_id=engagement["id"])
    job.refresh_from_db()
    transition(1,{"stage":"validation","state":"new"},200)
    resolved = client.patch(f"/api/issues/{issue_id}", {"resolved": True}, format="json")
    assert resolved.status_code == 200, resolved.content
    review=get(0,1)
    call(frame_review,1,"post",{"revision":review["revision"],"action":"accepted","reason":""},200,job_id=job.pk,frame=0)
    totals = next(item for item in call(engagements,0,"get",{},200)["items"] if item["id"]==engagement["id"])
    contributor = next(member for member in totals["members"] if member["id"]==users[1].pk)
    original_assignee = next(member for member in totals["members"] if member["id"]==users[2].pk)
    assert contributor["worked"] == contributor["accepted"] == 1
    assert original_assignee["worked"] == original_assignee["accepted"] == 0
    assert original_assignee["returned"] == 1
    transition(1,{"stage":"acceptance","state":"new"},200)
    transition(1,{"state":"completed"},403)
    transition(0,{"state":"completed"},200)
    assert HubFrameReviewEvent.objects.filter(job=job).count()==5
    from cvat.apps.dataset_hub.frame_review import invalidate_reviews
    invalidate_reviews(job,{0},users[0].pk,"Saved annotations changed")
    job.refresh_from_db()
    assert job.stage=="validation"
    assert get(0,1)["accepted"]==1
    assert HubFrameReviewEvent.objects.filter(job=job,decision="invalidated").count()==2
    with database.comparison_connection() as db:
        db.execute("UPDATE datasets SET working_generation=working_generation+1 WHERE dataset_id=%s", (dataset,))
    assert get(0,1)["accepted"] == 0, "Workspace changes must invalidate old reviews, including shared document labels"
    review=get(0,0)
    call(frame_review,0,"post",{"revision":review["revision"],"action":"approve_all","reason":"Admin acceptance"},200,job_id=job.pk,frame=0)
    transition(0,{"stage":"acceptance","state":"new"},200)
    transition(0,{"state":"completed"},200)
    call(manage_engagement,0,"delete",{},409,engagement_id=engagement["id"])
    from partner_release_checks import verify_release
    def approve_extra(job_id, frame):
        current=call(frame_review,1,"get",{},200,job_id=job_id,frame=frame)
        call(frame_review,1,"post",{"revision":current["revision"],"action":"accepted","reason":""},200,job_id=job_id,frame=frame)
    verify_release(app.state.storage, dataset, task, job, engagement["id"], users[0], approve_extra)
    call(manage_engagement,0,"delete",{},200,engagement_id=engagement["id"])
    closed = next(item for item in call(engagements,0,"get",{},200)["items"] if item["id"]==engagement["id"])
    assert closed["image_stats"]["delivered"] == 3
    assert next(item for item in call(engagements,1,"get",{},200)["items"] if item["id"]==engagement["id"]) == closed
    HubFrameProgress.objects.filter(job=job).update(edited_by=users[2].pk)
    assert next(item for item in call(engagements,0,"get",{},200)["items"] if item["id"]==engagement["id"]) == closed
    assert not call(engagements,3,"get",{},200)["items"]
    print("PASS: partner isolation, assignment, review gates, per-image reasons, stale decision, self-review, manual reassignment, admin acceptance, audit invalidation")
    from dataset_lock_checks import verify_lock_queue
    verify_lock_queue(app.state.storage)
    from partner_portal_checks import verify_portal
    verify_portal(app.state.storage, users[0], users[1], task)
    from partner_statistics_checks import verify_image_statistics
    verify_image_statistics(app.state.storage, users[0])
    from partner_group_checks import verify_groups
    verify_groups(app.state.storage, users[0])
    from dataset_example_checks import verify_examples
    verify_examples(app.state.storage, users[0])
    database.close()


if __name__ == "__main__":
    test_workflow()
