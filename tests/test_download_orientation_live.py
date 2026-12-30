"""`dataset-hub download` turns corrected images the way their boxes were drawn (hubtest databases)."""
import hashlib
import io
import json
import secrets
from uuid import uuid4

from test_acceptance_desk_live import storage_context  # sets up Django first

from fastapi.testclient import TestClient
from PIL import Image as PillowImage

from storage_api.annotation import commit_annotation
from storage_api.app import app
from storage_api.auth import CurrentUser
from storage_api.ingest import run_batch
from storage_api.models import AnnotationCommitRequest, CommitItem, IngestCommitRequest
from storage_api.training_tokens import RUN_TOKEN_PREFIX
from storage_client import dataset_downloader
from storage_client.api import StorageApiConnector

WIDTH, HEIGHT = 80, 60
# The black block of every stored picture, and the same block once the picture is turned clockwise.
STORED, TURNED = [4, 6, 20, 10], [HEIGHT - 16, 4, 10, 20]


class LocalConnector(StorageApiConnector):
    """The CLI connector, with requests going to the app in this process."""

    def _call(self, method, path, body=None):
        return TestClient(app).request(method, path, json=body, headers={"X-API-Key": self.key})

    def __init__(self, api_url, max_attempts, api_key):
        self.key = api_key

    def get_optional(self, path):
        response = self._call("GET", path)
        return None if response.status_code == 404 else response.raise_for_status().json()

    def get_required(self, path):
        return self._call("GET", path).raise_for_status().json()

    get_list = get_required

    def post(self, path, payload):
        return self._call("POST", path, payload).raise_for_status().json()


def test_downloaded_boxes_fit_the_downloaded_pixels(tmp_path, monkeypatch):
    storage = storage_context()
    app.state.storage = storage
    database = storage.database
    monkeypatch.setattr(dataset_downloader, "StorageApiConnector", LocalConnector)
    key, run_key = f"dh_{secrets.token_urlsafe(24)}", f"{RUN_TOKEN_PREFIX}{secrets.token_urlsafe(24)}"
    owner, dataset, tag = uuid4(), uuid4(), uuid4().hex[:8]
    with database.comparison_connection() as db:
        db.execute("INSERT INTO users(user_id,display_name,api_key_hash,is_admin) VALUES(%s,%s,%s,true)",
            (owner, f"dl-{tag}", hashlib.sha256(key.encode()).digest()))
        db.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Download',%s)", (dataset, str(dataset), owner))
    # name: (orientation now, orientation its boxes were drawn at or None for no labels, source of the labels)
    cases = {"plain": (1, 1, "test"), "corrected": (6, 6, "cvat"), "late": (6, 1, "test"), "blank": (6, None, None), "reset": (1, 6, "cvat")}
    items = []
    for index, name in enumerate(cases):
        picture = PillowImage.new("RGB", (WIDTH, HEIGHT), (255, 255, 200 + index * 5))
        picture.putpixel((WIDTH - 1, HEIGHT - 1), tuple(bytes.fromhex(tag)[:3]))
        picture.paste((0, 0, 0), (4, 6, 24, 16))
        output = io.BytesIO()
        picture.save(output, format="PNG")
        landing = f"{storage.s3.raw_root}test/{uuid4().hex}.png"
        storage.s3.put_landing(landing, output.getvalue(), "image/png")
        items.append(CommitItem(landing_key=landing, original_name=f"{name}.png"))
    report = run_batch(storage.s3, database, IngestCommitRequest(batch_id=uuid4().hex, dataset_id=dataset, source_system="test",
        items=items), 1, 1000000)
    hashes = dict(zip(cases, (item.content_sha256 for item in report.items)))
    for name, (current, drawn, source) in cases.items():
        if current != 1:
            database.set_image_orientation(dataset, bytes.fromhex(hashes[name]), current, "test")
        if drawn is None:
            continue
        size = (WIDTH, HEIGHT) if drawn == 1 else (HEIGHT, WIDTH)
        coco = {"images": [{"id": 1, "file_name": f"{name}.png", "width": size[0], "height": size[1]}],
            "categories": [{"id": 1, "name": "block"}],
            "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": STORED if drawn == 1 else TURNED}]}
        landing = f"{storage.s3.raw_root}test/{uuid4().hex}.json"
        storage.s3.put_landing(landing, json.dumps(coco).encode(), "application/json")
        commit_annotation(storage.s3, database, AnnotationCommitRequest(annotation_set_id=uuid4(), dataset_id=dataset,
            task="object-detection", annotation_format="coco", media_type="application/json", source_system=source,
            original_name=f"{name}.json", landing_key=landing, created_by="test", assets=[hashes[name]],
            metadata={} if drawn == 1 else {"image_orientations": {hashes[name]: drawn}}),
            storage.settings.max_annotation_bytes, "accepted")
    client = TestClient(app)
    frozen = client.post("/v1/versions", headers={"X-API-Key": key}, json={"dataset_id": str(dataset),
        "dataset_name": str(dataset), "dataset_version": "v1", "created_by": "test", "selector": {"dataset_id": str(dataset)}})
    assert frozen.status_code == 201, frozen.text

    def check(folder, version, api_key):
        result = dataset_downloader.download_dataset(dataset, folder, "http://unused", api_key, 4, 2, version)
        assert (result.n_images, result.n_rotated_images, result.n_conflicting_images) == (5, 3, 0)
        assert not list(folder.rglob("*.part"))
        sizes = {name: PillowImage.open(folder / f"images/{digest}.png").size for name, digest in hashes.items()}
        assert sizes == {name: (HEIGHT, WIDTH) if name in {"corrected", "blank", "reset"} else (WIDTH, HEIGHT) for name in cases}
        checked = 0
        for path in (folder / "annotations").rglob("*.json"):
            document = json.loads(path.read_text())
            image = document["images"][0]
            with PillowImage.open(folder / image["file_name"]) as picture:
                assert picture.size == (image["width"], image["height"]), path.name
                for annotation in document["annotations"]:
                    x, y, width, height = map(int, annotation["bbox"])
                    inside = [picture.getpixel(point) for point in ((x, y), (x + width - 1, y + height - 1))]
                    assert inside == [(0, 0, 0)] * 2, path.name
                    assert min(picture.getpixel((x - 1, y))) > 100 and min(picture.getpixel((x, y - 1))) > 100, path.name
                    checked += 1
        assert checked == 4

    check(tmp_path / "working", None, key)
    # Turning an image later changes the working data, not the frozen version.
    database.set_image_orientation(dataset, bytes.fromhex(hashes["blank"]), 1, "test")
    check(tmp_path / "v1", "v1", key)

    # A training job downloads the same version with its run token, and nothing else.
    monkeypatch.setattr("storage_api.app.resolve_run_token", lambda pool, raw: (
        CurrentUser(user_id=owner, display_name=f"dl-{tag}", is_admin=True,
            dataset_scope=frozenset({dataset})), frozenset({(dataset, "v1")})) if raw == run_key else None)
    check(tmp_path / "training", "v1", run_key)
    assert client.get(f"/v1/datasets/{dataset}/image-orientations", headers={"X-API-Key": run_key}).status_code == 403

    outsider = f"dh_{secrets.token_urlsafe(24)}"
    with database.comparison_connection() as db:
        db.execute("INSERT INTO users(user_id,display_name,api_key_hash,is_admin) VALUES(%s,%s,%s,false)",
            (uuid4(), f"dl-out-{tag}", hashlib.sha256(outsider.encode()).digest()))
    assert client.get(f"/v1/datasets/{dataset}/image-orientations", headers={"X-API-Key": outsider}).status_code == 403
