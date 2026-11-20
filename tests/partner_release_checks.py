"""Real local CVAT HTTP, S3 and Iceberg checks for an isolated accepted engagement."""

import io
import os
import time
from threading import Thread
from uuid import uuid4
from wsgiref.simple_server import make_server, WSGIRequestHandler

from django.core.wsgi import get_wsgi_application
from django.utils import timezone
from PIL import Image as PillowImage
from rest_framework.authtoken.models import Token

from cvat.apps.dataset_hub.engagement_release import release_engagement
from cvat.apps.engine.models import HubDatasetEngagement, Image, Job, Segment
from storage_api.cvat_sync import checkpoint_cvat, native_task_revision, task_revision
from storage_api.cvat_client import configured_cvat
from storage_api.ingest import run_batch
from storage_api.models import CommitItem, IngestCommitRequest, VersionSelector
from storage_api.version_content import read_manifest


class QuietRequests(WSGIRequestHandler):
    def log_message(self, format, *args):
        pass


def verify_release(storage, dataset, task, job, engagement_id, admin, review_frame):
    assert "partner_review_metadata_test" in storage.settings.database_url
    assert storage.s3.raw_root.startswith("partner-release-test/")
    items = []
    for frame in range(3):
        output = io.BytesIO()
        PillowImage.new("RGB", (32, 32), (frame * 80, 31, 127)).save(output, format="PNG")
        key = f"{storage.s3.raw_root}test/{uuid4().hex}.png"
        storage.s3.put_landing(key, output.getvalue(), "image/png")
        items.append(CommitItem(landing_key=key, original_name=f"page-{frame}.png"))
    report = run_batch(storage.s3, storage.database, IngestCommitRequest(batch_id=uuid4().hex,
        dataset_id=dataset, source_system="test", items=items), 1, 1000000)
    assert all(item.content_sha256 is not None for item in report.items), report
    hashes = [item.content_sha256 for item in report.items]
    Image.objects.filter(data=task.data).delete()
    Image.objects.bulk_create([Image(data=task.data, path=f"{digest}.png", frame=i, width=32, height=32)
        for i, digest in enumerate(hashes)])
    task.data.size = 3
    task.data.stop_frame = 2
    task.data.save()
    extra = Job.objects.create(segment=Segment.objects.create(task=task, start_frame=2, stop_frame=2),
        type="annotation", stage="annotation", state="new", assignee=job.assignee)
    with storage.database.comparison_connection() as db:
        for digest in hashes:
            db.execute("INSERT INTO cvat_task_assets(task_id,content_sha256) VALUES(%s,%s) ON CONFLICT DO NOTHING", (task.pk,bytes.fromhex(digest)))
    task.updated_date = timezone.now()
    task.save(update_fields=["updated_date"])
    token = Token.objects.get_or_create(user=admin)[0].key
    server = make_server("127.0.0.1", 0, get_wsgi_application(), handler_class=QuietRequests)
    os.environ["CVAT_URL"] = f"http://127.0.0.1:{server.server_port}"
    os.environ["CVAT_ACCESS_TOKEN"] = token
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = configured_cvat()
        assert native_task_revision(task.pk) == task_revision(client.task(task.pk), client.jobs(task.pk))
        release_engagement(storage, engagement_id)
        assert HubDatasetEngagement.objects.get(pk=engagement_id).released_version is None
        # The additional job is not accepted; its draft must not enter any version selection.
        lock = storage.database.wait_for_dataset_version_lock(dataset,30)
        try:
            checkpoint_cvat(storage,dataset,"test-admin")
        finally:
            storage.database.release_dataset_version_lock(lock,dataset)
        from fastapi import HTTPException
        from starlette.requests import Request
        from storage_api.app import app
        from storage_api.routers.versions import freeze
        from storage_api.models import FreezeVersionRequest
        request = Request({"type":"http","app":app,"state":{"current_user":storage.database.resolve_cvat_user(admin.pk)}})
        from storage_api.routers import versions as version_routes
        def checkpoint_must_not_run(*args):
            raise AssertionError("Manual freeze checkpointed CVAT before rejecting the active engagement")
        version_routes.checkpoint_cvat, original_checkpoint = checkpoint_must_not_run, version_routes.checkpoint_cvat
        try:
            freeze(FreezeVersionRequest(dataset_id=dataset,dataset_name=str(dataset),dataset_version="premature",
                created_by=admin.username,selector=VersionSelector(dataset_id=dataset)),request)
            raise AssertionError("Manual freeze bypassed partner acceptance")
        except HTTPException as error:
            assert error.status_code == 409 and "active partner engagement" in error.detail, error
        finally:
            version_routes.checkpoint_cvat = original_checkpoint
        selected = list(storage.database.stream_members(VersionSelector(dataset_id=dataset), storage.database.sequence_watermark(),100))
        assert len(selected[0]) == 3
        assert selected[0][-1][2] == []
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user=job.assignee)
        response=client.patch(f"/api/jobs/{extra.pk}", {"stage":"validation","state":"new"},format="json")
        assert response.status_code == 200, response.content
        review_frame(extra.pk,2)
        response=client.patch(f"/api/jobs/{extra.pk}", {"stage":"acceptance","state":"new"},format="json")
        assert response.status_code == 200, response.content
        storage.iceberg.ensure_table()
        # An unfinished provisioning run must block publication. Insert it before the last acceptance,
        # because the server's background publisher releases as soon as every job is accepted. Use a
        # failed run: the server's provisioning worker would finish a queued one within two seconds.
        from psycopg.types.json import Jsonb
        from storage_api.errors import ConflictError
        with storage.database.comparison_connection() as db:
            db.execute("INSERT INTO cvat_provision_runs(dataset_id,configuration,cvat_user_id,actor,state,error) VALUES(%s,%s,%s,'test','failed','test')",
                (dataset, Jsonb({"task": "object-detection", "labels": [], "target_jobs": 2,
                    "initial_task_count": 0, "engagement_id": engagement_id}), admin.pk))
        client.force_authenticate(user=admin)
        response=client.patch(f"/api/jobs/{extra.pk}", {"state":"completed"},format="json")
        assert response.status_code == 200, response.content
        # release_engagement returns quietly while the server's publisher holds the dataset lock; retry.
        for _ in range(40):
            try:
                release_engagement(storage, engagement_id)
            except ConflictError as error:
                assert "Job creation is failed" in str(error), error
                break
            assert HubDatasetEngagement.objects.get(pk=engagement_id).released_version is None, "Unfinished provisioning must block accepted publication"
            time.sleep(0.25)
        else:
            raise AssertionError("Publication never reached the provisioning check")
        with storage.database.comparison_connection() as db:
            db.execute("UPDATE cvat_provision_runs SET state='completed' WHERE dataset_id=%s", (dataset,))
        release_engagement(storage, engagement_id)
        state=HubDatasetEngagement.objects.get(pk=engagement_id)
        assert state.released_version == f"cvat-engagement-{engagement_id}"
        version=storage.database.version_by_dataset(dataset,state.released_version)
        assert version["member_count"] == 3 and version["release_status"] == "approved", version
        manifest=read_manifest(storage.s3, version["manifest_uri"])
        assert all(row["review_status"] == "accepted" for row in manifest["annotation_sets_snapshot"].values())
        # Simulate a crash after metadata committed but before the native pointer committed.
        HubDatasetEngagement.objects.filter(pk=engagement_id).update(released_version=None)
        release_engagement(storage, engagement_id)
        replay=storage.database.version_by_dataset(dataset,state.released_version)
        assert replay["members_snapshot_id"] == version["members_snapshot_id"]
        from storage_api.db.annotations import ACTIVE_ANNOTATION_SET_CONDITION, RELEASE_ANNOTATION_SET_CONDITION
        with storage.database.comparison_connection() as db:
            with db.transaction(force_rollback=True):
                original=db.execute("SELECT annotation_set_id FROM annotation_sets WHERE dataset_id=%s AND review_status='accepted' AND discarded_at IS NULL LIMIT 1",(dataset,)).fetchone()[0]
                draft=uuid4()
                db.execute("""INSERT INTO annotation_sets(annotation_set_id,dataset_id,content_sha256,task,annotation_format,
                    media_type,source_system,original_name,landing_key,created_by,metadata,supersedes,review_status,asset_reference_count)
                    SELECT %s,dataset_id,content_sha256,task,annotation_format,media_type,source_system,original_name,
                    landing_key,created_by,metadata,annotation_set_id,'pending',asset_reference_count
                    FROM annotation_sets WHERE annotation_set_id=%s""",(draft,original))
                assert db.execute(f"SELECT annotation_set_id FROM annotation_sets s WHERE s.annotation_set_id=%s AND {RELEASE_ANNOTATION_SET_CONDITION.format(alias='s')}",(original,)).fetchone()
                assert not db.execute(f"SELECT annotation_set_id FROM annotation_sets s WHERE s.annotation_set_id=%s AND {RELEASE_ANNOTATION_SET_CONDITION.format(alias='s')}",(draft,)).fetchone()
                assert db.execute(f"SELECT annotation_set_id FROM annotation_sets s WHERE s.annotation_set_id=%s AND {ACTIVE_ANNOTATION_SET_CONDITION.format(alias='s')}",(draft,)).fetchone()
        response=client.patch(f"/api/jobs/{job.pk}", {"stage":"validation","state":"new"},format="json")
        assert response.status_code == 409, response.content
        print("PASS: partial engagement blocked, draft labels excluded, real S3/Iceberg release approved once, published engagement immutable")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
