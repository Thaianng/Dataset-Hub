"""Example library: an ordinary dataset linked as another dataset's reference pages, admin-only linking,
readers scoped to active partner engagements, boxes and transcriptions from the working COCO labels."""

import io
import json
from uuid import uuid4

from django.contrib.auth import get_user_model
from PIL import Image as PillowImage
from rest_framework.test import APIClient
from storage_api.annotation import commit_annotation
from storage_api.deps import StorageContext
from storage_api.ingest import run_batch
from storage_api.models import AnnotationCommitRequest, CommitItem, IngestCommitRequest

from cvat.apps.engine import models


def make_dataset(storage: StorageContext, owner, name: str):
    dataset = uuid4()
    with storage.database.comparison_connection() as db:
        db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,%s,%s)",
            (dataset, str(dataset), name, storage.database.resolve_cvat_user(owner.pk).user_id))
    return dataset


def fill_examples(storage: StorageContext, dataset) -> list[str]:
    items = []
    for index, size in enumerate([(200, 100), (120, 240)]):
        buffer = io.BytesIO()
        PillowImage.new("RGB", size, (index * 90, 120, 200)).save(buffer, format="PNG")
        key = f"{storage.s3.raw_root}example-check/{uuid4().hex}.png"
        storage.s3.put_landing(key, buffer.getvalue(), "image/png")
        items.append(CommitItem(landing_key=key, original_name=f"images/page-{index}.png"))
    report = run_batch(storage.s3, storage.database, IngestCommitRequest(batch_id=uuid4().hex,
        dataset_id=dataset, source_system="test", items=items), 1, 10_000_000)
    hashes = [item.content_sha256 for item in report.items]
    assert all(hashes), report
    coco = {"images": [{"id": 1, "file_name": "images/page-0.png"}, {"id": 2, "file_name": "images/page-1.png"}],
        "categories": [{"id": 1, "name": "Title"}, {"id": 2, "name": "QR Code"}],
        "annotations": [
            {"id": 1, "image_id": 1, "category_id": 1, "bbox": [4, 1, 10, 5], "text": "<p><b>Báo cáo</b></p>"},
            {"id": 2, "image_id": 1, "category_id": 2, "bbox": [0, 0, 200, 100]},
            {"id": 3, "image_id": 2, "category_id": 1, "bbox": [0, 120, 60, 120], "text": "Tiêu đề"}]}
    identifier = uuid4()
    key = f"{storage.s3.raw_root}example-check/{identifier}.json"
    storage.s3.put_landing(key, json.dumps(coco).encode(), "application/json")
    commit_annotation(storage.s3, storage.database, AnnotationCommitRequest(annotation_set_id=identifier,
        dataset_id=dataset, task="object-detection", annotation_format="coco", media_type="application/json",
        source_system="test", original_name="coco.json", landing_key=key, created_by="example-check",
        assets=hashes), storage.settings.max_annotation_bytes, "accepted")
    return hashes


def verify_examples(storage: StorageContext, admin) -> None:
    users = [get_user_model().objects.create_user(username="examples-" + uuid4().hex) for _ in range(3)]
    reviewer, annotator, outsider = users
    with storage.database.comparison_connection() as db:
        for user in users:
            db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator) VALUES(%s,%s,%s,false,true)",
                (uuid4(), user.username, user.pk))
    target = make_dataset(storage, admin, "Example target")
    library = make_dataset(storage, admin, "Example pages")
    hashes = fill_examples(storage, library)
    partner = models.HubAnnotationPartner.objects.create(name="examples-" + uuid4().hex)
    other = models.HubAnnotationPartner.objects.create(name="examples-other-" + uuid4().hex)
    models.HubPartnerMember.objects.create(partner=partner, user=reviewer, reviewer=True, administrator=False)
    models.HubPartnerMember.objects.create(partner=partner, user=annotator, reviewer=False, administrator=False)
    models.HubPartnerMember.objects.create(partner=other, user=outsider, reviewer=True, administrator=False)
    engagement = models.HubDatasetEngagement.objects.create(dataset_id=target, partner=partner, created_by=admin.pk,
        max_active_jobs=2, max_rejections=1)
    project = models.Project.objects.create(name="Example labels", owner=admin)
    models.Label.objects.create(project=project, name="title")
    with storage.database.comparison_connection() as db:
        db.execute("INSERT INTO cvat_projects(dataset_id,project_id) VALUES(%s,%s)", (target, project.pk))
    data = models.Data.objects.create(size=1, stop_frame=0, image_quality=100, chunk_size=1)
    task = models.Task.objects.create(name="Example target task", owner=admin, data=data, mode="annotation", media_type="image")
    job = models.Job.objects.create(segment=models.Segment.objects.create(task=task, start_frame=0, stop_frame=0),
        type="annotation", stage="annotation", state="new", assignee=annotator)
    with storage.database.comparison_connection() as db:
        db.execute("INSERT INTO cvat_tasks(task_id,dataset_id,task,title,created_by,ready) VALUES(%s,%s,'object-detection','examples','test',true)",
            (task.pk, target))
    job_url = f"/api/dataset-hub/v1/cvat/jobs/{job.pk}/example-library"
    clients = {}
    for name, user in (("admin", admin), ("reviewer", reviewer), ("annotator", annotator), ("outsider", outsider)):
        clients[name] = APIClient()
        clients[name].force_authenticate(user=user)
    base = f"/api/dataset-hub/v1/datasets/{target}/examples"
    try:
        empty = clients["annotator"].get(base)
        assert empty.status_code == 200 and empty.data["example"] is None and empty.data["pages"] == [], empty.data
        assert clients["annotator"].get(job_url).status_code == 404
        assert clients["reviewer"].put(base, {"example_dataset_id": str(library)}, format="json").status_code == 403
        assert clients["admin"].put(base, {"example_dataset_id": str(target)}, format="json").status_code == 400
        assert clients["admin"].put(base, {"example_dataset_id": str(uuid4())}, format="json").status_code == 400
        chosen = clients["admin"].put(base, {"example_dataset_id": str(library)}, format="json")
        assert chosen.status_code == 200 and chosen.data["example"] == {"id": str(library), "name": "Example pages"}, chosen.data

        # The annotation page of a job finds its dataset's library; other partners do not.
        found = clients["annotator"].get(job_url)
        assert found.status_code == 200 and found.data == {"dataset_id": str(target)}, found.content
        assert clients["outsider"].get(job_url).status_code == 404
        assert clients["annotator"].get("/api/dataset-hub/v1/cvat/jobs/999999999/example-library").status_code == 404
        listed = clients["annotator"].get(base)
        assert listed.status_code == 200 and listed.data["can_edit"] is False, listed.content
        assert listed.data["dataset_name"] == "Example target"
        assert listed.data["labels"] == [{"name": "Title", "count": 2, "in_dataset": True},
            {"name": "QR Code", "count": 1, "in_dataset": False}], listed.data["labels"]
        first = next(page for page in listed.data["pages"] if page["id"] == hashes[0])
        assert first["stem"] == "images/page-0.png" and (first["width"], first["height"]) == (200, 100), first
        # The list carries geometry only; transcriptions come with the page.
        assert first["boxes"][0] == {"label": "Title", "box": [4.0, 1.0, 10.0, 5.0]}, first["boxes"]
        detail = clients["reviewer"].get(f"{base}/{hashes[0]}")
        assert detail.status_code == 200 and detail.data["boxes"][0]["content"] == "<p><b>Báo cáo</b></p>", detail.data
        preview = clients["annotator"].get(f"{base}/{hashes[0]}/image")
        assert preview.status_code == 200 and preview["Content-Type"] == "image/jpeg", preview
        assert PillowImage.open(io.BytesIO(preview.content)).size == (200, 100)
        cached = clients["annotator"].get(f"{base}/{hashes[0]}/image")
        assert cached.content == preview.content
        original = clients["annotator"].get(f"{base}/{hashes[0]}/image?variant=original")
        assert original.status_code == 200 and original.content == preview.content, "partners never receive the original file"

        # Images outside the example dataset, other partners and closed engagements see nothing.
        assert clients["annotator"].get(f"{base}/{'0' * 64}/image").status_code == 404
        assert clients["annotator"].get(f"{base}/../image").status_code == 404
        for path in (base, f"{base}/{hashes[0]}", f"{base}/{hashes[0]}/image"):
            assert clients["outsider"].get(path).status_code == 404, path
        models.HubDatasetEngagement.objects.filter(pk=engagement.pk).update(closed_at="2026-01-01T00:00:00Z")
        assert clients["annotator"].get(base).status_code == 404
        models.HubDatasetEngagement.objects.filter(pk=engagement.pk).update(closed_at=None)
        # The library is read-only for partners: their access stops at these endpoints.
        assert clients["annotator"].get(f"/api/dataset-hub/v1/datasets/{library}").status_code in (401, 403, 404)

        # Removing a page from the example dataset (a workspace update) reaches readers past the page cache.
        assert len(clients["annotator"].get(base).data["pages"]) == 2
        hub = f"/api/dataset-hub/v1/datasets/{library}/workspace"
        preflight = clients["admin"].post(f"{hub}/preflight", {"task": "object-detection", "annotation_references": [],
            "remove_hashes": [hashes[1]]}, format="json")
        assert preflight.status_code == 200, preflight.content
        removed = clients["admin"].post(f"{hub}/updates", {"update_id": str(uuid4()),
            "expected_generation": json.loads(preflight.content)["generation"], "remove_hashes": [hashes[1]],
            "annotation_set_ids": []}, format="json")
        assert removed.status_code == 200, removed.content
        remaining = clients["annotator"].get(base).data
        assert [page["id"] for page in remaining["pages"]] == [hashes[0]], remaining["pages"]
        assert remaining["labels"] == [{"name": "QR Code", "count": 1, "in_dataset": False},
            {"name": "Title", "count": 1, "in_dataset": True}], remaining["labels"]
        assert clients["annotator"].get(f"{base}/{hashes[1]}").status_code == 404

        unlinked = clients["admin"].put(base, {"example_dataset_id": None}, format="json")
        assert unlinked.status_code == 200 and unlinked.data["example"] is None, unlinked.data
        assert clients["annotator"].get(f"{base}/{hashes[0]}").status_code == 404
        assert clients["annotator"].get(job_url).status_code == 404
        changes = models.HubAuditEvent.objects.filter(action="dataset.example_library_changed", target=f"dataset {target}")
        assert changes.count() == 2, list(changes.values_list("detail", flat=True))
    finally:
        models.HubDatasetExampleLink.objects.filter(dataset_id=target).delete()
        with storage.database.comparison_connection() as db:
            db.execute("DELETE FROM cvat_projects WHERE dataset_id=%s", (target,))
            db.execute("DELETE FROM cvat_tasks WHERE task_id=%s", (task.pk,))
        task.delete()
        project.delete()
    print("PASS: example library links an ordinary dataset admin-only, serves its boxes, text and images to active partner members only")
