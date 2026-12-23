"""Run inside cvat_server against real Hub, S3 and CVAT.

A scan stored upside down (mirrored top to bottom) is corrected from the CVAT editor: CVAT shows the
corrected pixels, boxes and issues move with the image, image decisions keep their verdict, only people who
may edit the job at its stage can turn it, prelabels follow, and exports (live and frozen) hold corrected
pixels with labels that fit them."""

import hashlib
import io
import json
import os
import secrets
import time
import zipfile
from uuid import UUID, uuid4

from test_cvat_orientation_live import checked  # runs django.setup()

import psycopg
import pytest
import requests
from django.contrib.auth import get_user_model
from PIL import Image, ImageDraw
from browser_session import sign_in

from cvat.apps.engine.models import HubFrameReview, Image as CVATImage, Issue, Job
from storage_api.auth import hash_api_key
from storage_api.image_orientation import compose
from storage_api.settings import load_settings

BASE = "http://cvat-server:8080/api"
HUB = BASE + "/dataset-hub/v1"
WIDTH, HEIGHT = 400, 300


def stored_scan() -> bytes:
    """The page as it should look has a black block top left and a red dot top right; the file is stored flipped."""
    page = Image.new("RGB", (WIDTH, HEIGHT), "white")
    draw = ImageDraw.Draw(page)
    draw.rectangle([20, 20, 59, 49], fill="black")
    draw.rectangle([376, 6, 383, 13], fill="red")
    output = io.BytesIO()
    page.transpose(Image.Transpose.FLIP_TOP_BOTTOM).save(output, format="PNG")
    return output.getvalue()


def colour(image: Image.Image, x: int, y: int) -> str:
    red, green, blue = image.convert("RGB").getpixel((x, y))[:3]
    return "black" if red < 60 and green < 60 else "red" if red > 200 and green < 60 else "white" if min(red, green, blue) > 200 else "other"


def chunk_image(session: requests.Session, job: int, quality: str) -> Image.Image:
    for _ in range(30):
        response = session.get(BASE + f"/jobs/{job}/data", params={"type": "chunk", "number": 0, "quality": quality}, timeout=60)
        if response.status_code != 429:
            break
        time.sleep(2)
    with zipfile.ZipFile(io.BytesIO(checked(response, 200).content)) as archive:
        with archive.open(sorted(archive.namelist())[0]) as member:
            image = Image.open(io.BytesIO(member.read()))
            image.load()
    return image


def shapes(api: requests.Session, job: int) -> list[dict]:
    return checked(api.get(BASE + f"/jobs/{job}/annotations", timeout=30), 200).json()["shapes"]


def turn(session: requests.Session, job: int, frame: int, operation: str, code: int = 200) -> dict:
    return checked(session.post(HUB + f"/cvat/jobs/{job}/frames/{frame}/orientation", json={"operation": operation},
        timeout=60), code).json()


def export_archive(api: requests.Session, root: str, version: str | None) -> zipfile.ZipFile:
    for _ in range(10):
        status = checked(api.post(root + "/exports", json={"dataset_version": version}, timeout=60), 202).json()
        for _ in range(120):
            status = checked(api.get(root + f"/exports/{status['export_id']}", timeout=30), 200).json()
            if status["state"] in {"ready", "failed", "cancelled"}:
                break
            time.sleep(2)
        # The CVAT sync worker checkpoints the job a turn just touched and holds the dataset lock meanwhile.
        if status["state"] != "failed" or "version" not in (status["error"] or ""):
            break
        time.sleep(3)
    assert status["state"] == "ready", json.dumps(status)
    content = checked(api.get(root + f"/exports/{status['export_id']}/download", timeout=120), 200).content
    return zipfile.ZipFile(io.BytesIO(content))


def archived_image(archive: zipfile.ZipFile) -> tuple[Image.Image, dict]:
    manifest = json.loads(archive.read("manifest.json"))
    entry = next(item for item in manifest["files"] if item["annotation_set_id"] is None)
    image = Image.open(io.BytesIO(archive.read(entry["path"])))
    image.load()
    return image, entry


@pytest.mark.usefixtures("active_workforce_quota")
def test_corrected_orientation_reaches_editor_labels_and_exports() -> None:
    from cvat.apps.dataset_hub.frame_review import annotation_fingerprints
    from cvat.apps.dataset_hub.merge_cvat_labels import hub_storage

    hub_storage()
    token = os.environ["CVAT_ACCESS_TOKEN"]
    api = requests.Session()
    api.headers["Authorization"] = ("Bearer " if "." in token else "Token ") + token
    dataset = str(uuid4())
    slug = "orientation-" + dataset
    root = HUB + "/datasets/" + dataset
    url = load_settings().database_url
    identities: list[UUID] = []
    accounts: list = []
    checked(api.post(HUB + "/datasets", json={"dataset_id": dataset, "slug": slug,
        "pretty_name": "Image orientation", "task_categories": ["object-detection"]}, timeout=30), 201)
    try:
        content = stored_scan()
        digest = hashlib.sha256(content).hexdigest()
        item = checked(api.post(HUB + "/uploads/direct", data={"dataset_id": dataset, "source_system": "orientation",
            "expand_archives": "false"}, files={"files": ("scan.png", content, "image/png")}, timeout=30), 200).json()["items"][0]
        checked(api.post(HUB + "/ingest/commit", json={"dataset_id": dataset, "batch_id": str(uuid4()), "source_system": "orientation",
            "items": [{"landing_key": item["landing_key"], "original_name": item["original_name"]}]}, timeout=30), 200)
        # The prelabel was drawn on the stored (flipped) file: the block sits at the bottom.
        coco = {"images": [{"id": 1, "file_name": "scan.png", "width": WIDTH, "height": HEIGHT}],
            "categories": [{"id": 1, "name": "Paragraph"}],
            "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [20, 250, 40, 30], "area": 1200, "iscrowd": 0,
                "text": "<p>Block</p>"}]}
        prelabel = checked(api.post(HUB + "/uploads/direct", data={"dataset_id": dataset, "source_system": "orientation",
            "expand_archives": "false"}, files={"files": ("prelabel.json", json.dumps(coco).encode(), "application/json")},
            timeout=30), 200).json()["items"][0]
        checked(api.post(HUB + "/annotations/commit", json={"annotation_set_id": str(uuid4()), "dataset_id": dataset,
            "task": "object-detection", "annotation_format": "coco", "media_type": "application/json", "source_system": "orientation",
            "original_name": "prelabel.json", "landing_key": prelabel["landing_key"], "created_by": "test",
            "assets": [digest], "metadata": {}}, timeout=60), 201)
        task = checked(api.post(root + "/cvat/provision", json={"task": "object-detection", "labels": [], "capacity": 10},
            timeout=180), 201).json()[0]["task_id"]
        job = Job.objects.get(segment__task_id=task)
        frame = 0
        meta = checked(api.get(BASE + f"/tasks/{task}/data/meta", timeout=30), 200).json()["frames"][frame]
        assert digest in meta["name"] and (meta["width"], meta["height"]) == (WIDTH, HEIGHT)
        assert [shape["points"] for shape in shapes(api, job.pk)] == [[20, 250, 60, 280]]
        assert colour(chunk_image(api, job.pk, "original"), 40, 265) == "black"

        with psycopg.connect(url) as db:
            manager = db.execute("SELECT user_id FROM users WHERE cvat_user_id=%s",
                (checked(api.get(BASE + "/users/self", timeout=30), 200).json()["id"],)).fetchone()
        people: dict[str, tuple[UUID, object, requests.Session]] = {}
        for role in ("annotator", "reviewer", "outsider"):
            user = get_user_model().objects.create_user(username=f"turn-{role}-{uuid4().hex}", password=secrets.token_urlsafe(24))
            accounts.append(user)
            identity = uuid4()
            identities.append(identity)
            with psycopg.connect(url) as db:
                db.execute("INSERT INTO users(user_id,display_name,cvat_user_id,is_admin,is_annotator,api_key_hash) VALUES(%s,%s,%s,false,%s,%s)",
                    (identity, user.username, user.pk, role == "annotator", hash_api_key("dh_" + secrets.token_urlsafe(32))))
            session = requests.Session()
            sign_in(session, user)
            people[role] = (identity, user, session)
        checked(api.put(root + "/workforce/planning/team", json={"revision": 0, "manager_id": str(manager[0]),
            "reviewer_ids": [str(people["reviewer"][0])], "annotator_ids": [str(people["annotator"][0])]}, timeout=30), 200)
        Job.objects.filter(pk=job.pk).update(assignee=people["annotator"][1])
        annotator, reviewer, outsider = (people[role][2] for role in ("annotator", "reviewer", "outsider"))
        assert outsider.post(HUB + f"/cvat/jobs/{job.pk}/frames/{frame}/orientation", json={"operation": "flip_vertical"},
            timeout=30).status_code in {403, 404}
        checked(api.post(BASE + "/issues", json={"job": job.pk, "frame": frame, "position": [20, 250, 60, 280],
            "message": "Check this block"}, timeout=30), 201)
        HubFrameReview.objects.create(job=job, frame=frame, fingerprint=annotation_fingerprints(job)[frame], decision="accepted",
            reason="", workspace_generation=hub_storage().database.working_state(UUID(dataset)).generation, actor_id=1,
            annotator_id=None, reviewed_at=__import__("django.utils.timezone", fromlist=["now"]).now())
        revision = Job.objects.get(pk=job.pk).hub_assignment_revision
        print("PASS 1: the flipped scan is shown as stored and only team members may turn it", flush=True)

        # The annotator flips it upright: block top left, red dot top right, box and issue move with it.
        assert turn(annotator, job.pk, frame, "flip_vertical") == {"orientation": 4, "width": WIDTH, "height": HEIGHT}
        assert [shape["points"] for shape in shapes(api, job.pk)] == [[20, 20, 60, 50]]
        assert shapes(api, job.pk)[0]["attributes"][0]["value"] == "<p>Block</p>"
        assert list(Issue.objects.get(job_id=job.pk).position) == [20, 20, 60, 50]
        for quality in ("original", "compressed"):
            # Partner accounts only get the copy made for viewing, so an administrator checks the original.
            shown = chunk_image(api if quality == "original" else annotator, job.pk, quality)
            assert shown.size == (WIDTH, HEIGHT)
            assert (colour(shown, 40, 35), colour(shown, 379, 9), colour(shown, 40, 265)) == ("black", "red", "white"), quality
        current = Job.objects.get(pk=job.pk)
        assert current.hub_assignment_revision == revision + 1
        assert HubFrameReview.objects.get(job=job, frame=frame).fingerprint == annotation_fingerprints(current)[frame]
        with psycopg.connect(url) as db:
            assert db.execute("SELECT orientation FROM image_orientations WHERE dataset_id=%s", (dataset,)).fetchall() == [(4,)]
        handoff = checked(api.get(HUB + f"/cvat/jobs/{job.pk}/handoff-shapes", params={"name": meta["name"]}, timeout=60), 200).json()
        assert [shape["points"] for shape in handoff["shapes"]] == [[20, 20, 60, 50]], handoff
        print("PASS 2: flipping moves the box, its text, the issue, chunks of both qualities, the decision and the hand-off prelabel", flush=True)

        # Submitted: the annotator is locked out, the reviewer may still turn it.
        checked(annotator.patch(BASE + f"/jobs/{job.pk}", json={"stage": "validation", "state": "new"}, timeout=30), 200)
        turn(annotator, job.pk, frame, "rotate_clockwise", 403)
        before_meta = checked(reviewer.get(BASE + f"/jobs/{job.pk}/data/meta", timeout=30), 200).json()
        rotated = compose(4, 6)
        assert turn(reviewer, job.pk, frame, "rotate_clockwise") == {"orientation": rotated, "width": HEIGHT, "height": WIDTH}
        assert [shape["points"] for shape in shapes(api, job.pk)] == [[250, 20, 280, 60]]
        shown = chunk_image(api, job.pk, "original")
        assert shown.size == (HEIGHT, WIDTH) and (colour(shown, 265, 40), colour(shown, 290, 380)) == ("black", "red")
        meta = checked(api.get(BASE + f"/tasks/{task}/data/meta", timeout=30), 200).json()["frames"][frame]
        assert (meta["width"], meta["height"]) == (HEIGHT, WIDTH)
        # What the editor reads when it reopens the job: frame size, a newer chunk date, the moved box.
        job_meta = checked(reviewer.get(BASE + f"/jobs/{job.pk}/data/meta", timeout=30), 200).json()
        print("job meta", job_meta["frames"][0], job_meta.get("chunks_updated_date"), before_meta.get("chunks_updated_date"), flush=True)
        assert (job_meta["frames"][0]["width"], job_meta["frames"][0]["height"]) == (HEIGHT, WIDTH), job_meta["frames"]
        assert job_meta["chunks_updated_date"] > before_meta["chunks_updated_date"]
        job_labels = checked(reviewer.get(BASE + f"/jobs/{job.pk}/annotations", timeout=30), 200).json()
        assert [shape["points"] for shape in job_labels["shapes"]] == [[250, 20, 280, 60]], job_labels["shapes"]
        print("PASS 3: at review the annotator is locked out; the reviewer's rotation swaps the frame size", flush=True)

        for issue in Issue.objects.filter(job_id=job.pk):
            checked(api.patch(BASE + f"/issues/{issue.pk}", json={"resolved": True}, timeout=30), 200)
        review_url = HUB + f"/cvat/jobs/{job.pk}/frames/{frame}/review"
        current = checked(reviewer.get(review_url, timeout=30), 200).json()
        if frame in current.get("pending", []):
            checked(reviewer.post(review_url, json={"revision": current["revision"], "action": "accepted", "reason": ""}, timeout=30), 200)
        checked(reviewer.patch(BASE + f"/jobs/{job.pk}", json={"stage": "acceptance", "state": "new"}, timeout=30), 200)
        checked(api.patch(BASE + f"/jobs/{job.pk}", json={"state": "completed"}, timeout=30), 200)
        version = checked(api.post(HUB + "/versions", json={"dataset_id": dataset, "dataset_name": slug, "dataset_version": "turned",
            "created_by": "orientation", "selector": {"dataset_id": dataset}}, timeout=180), 201).json()

        archive = export_archive(api, root, None)
        image, entry = archived_image(archive)
        assert image.size == (HEIGHT, WIDTH) and (colour(image, 265, 40), colour(image, 290, 380)) == ("black", "red")
        assert entry["orientation"] == rotated and entry["content_sha256"] == digest
        assert entry["exported_sha256"] == hashlib.sha256(archive.read(entry["path"])).hexdigest()
        labels = [name for name in archive.namelist() if name.startswith("annotations/")]
        assert len(labels) == 1, labels  # the accepted CVAT labels are the image's authority
        cvat_coco = json.loads(archive.read(labels[0]))
        assert (cvat_coco["images"][0]["width"], cvat_coco["images"][0]["height"]) == (HEIGHT, WIDTH), cvat_coco["images"]
        assert [annotation["bbox"] for annotation in cvat_coco["annotations"]] == [[250, 20, 30, 40]], cvat_coco["annotations"]
        print("PASS 4: the live export holds the corrected pixels and the accepted box fits them", flush=True)

        # The administrator accepting the job turns it back a step: the job stays at acceptance, the image stays accepted.
        assert turn(api, job.pk, frame, "rotate_counterclockwise")["orientation"] == 4
        current = Job.objects.get(pk=job.pk)
        assert current.stage == "acceptance"
        assert HubFrameReview.objects.get(job=job, frame=frame).fingerprint == annotation_fingerprints(current)[frame]
        frozen, frozen_entry = archived_image(export_archive(api, root, version["dataset_version"]))
        assert frozen.size == (HEIGHT, WIDTH) and frozen_entry["orientation"] == rotated
        live, live_entry = archived_image(export_archive(api, root, None))
        assert live.size == (WIDTH, HEIGHT) and live_entry["orientation"] == 4 and colour(live, 40, 35) == "black"
        print("PASS 5: acceptance keeps its verdict; a frozen version exports the orientation it pinned", flush=True)

        # A task that receives the image later (provision, rebuild) is given the recorded orientation before
        # any label lands on it, and prelabels drawn on the stored file are moved onto the corrected frame.
        from cvat.apps.dataset_hub.frame_orientation import sync_task_orientations
        from cvat.apps.engine.models import LabeledShape, LabeledShapeAttributeVal
        from storage_api.cvat_annotations import coco_to_annotations
        from storage_api.cvat_revert import native_meta
        from storage_api.routers.cvat import load_documents
        LabeledShapeAttributeVal.objects.filter(shape__job_id=job.pk).delete()
        LabeledShape.objects.filter(job_id=job.pk).delete()
        CVATImage.objects.filter(data__task__id=task).update(hub_orientation=1, width=WIDTH, height=HEIGHT)
        storage = hub_storage()
        sync_task_orientations(storage, UUID(dataset), task)
        assert list(CVATImage.objects.filter(data__task__id=task).values_list("hub_orientation", "width", "height")) == [(4, WIDTH, HEIGHT)]
        documents, references, _, _ = load_documents(storage, UUID(dataset), "object-detection", [digest])
        # The latest checkpoint (taken by the live export) records the orientation its labels were drawn at.
        assert [(document.images[0].hub_orientation, [a.bbox for a in document.annotations]) for document in documents] == \
            [(4, [[20, 20, 40, 30]])], documents
        # A prelabel drawn on the stored file (orientation 1) lands on the corrected frame.
        from storage_api.coco_document import CocoAnnotation, CocoCategory, CocoDocument, CocoImage
        stored = CocoDocument(images=[CocoImage(id=0, file_name=digest, width=WIDTH, height=HEIGHT)],
            annotations=[CocoAnnotation(id=1, image_id=0, category_id=0, bbox=[20, 250, 40, 30], text="<p>Block</p>")],
            categories=[CocoCategory(id=0, name="Paragraph")])
        for document in (*documents, stored):
            converted = coco_to_annotations([document], references, native_meta(task).frames, {"Paragraph": 1}, "object-detection",
                {"Paragraph": 2}, {})
            assert [shape.points for shape in converted.shapes] == [[20, 20, 60, 50]], document
        print("PASS 6: a task receiving the image is turned before labels land, and labels drawn at another orientation follow", flush=True)
    finally:
        for attempt in range(5):
            response = api.delete(root, timeout=120)
            if response.status_code != 409 or attempt == 4:
                checked(response, 204)
                break
            time.sleep(2)
        with psycopg.connect(url) as db:
            db.execute("DELETE FROM workforce_team_drafts WHERE dataset_id=%s", (dataset,))
            db.execute("DELETE FROM dataset_members WHERE user_id=ANY(%s)", (identities,))
            db.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            db.execute("DELETE FROM audit_log WHERE actor_id=ANY(%s)", (identities,))
            db.execute("DELETE FROM users WHERE user_id=ANY(%s)", (identities,))
        for account in accounts:
            account.delete()
