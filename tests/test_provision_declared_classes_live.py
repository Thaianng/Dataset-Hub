"""Run inside cvat_server against real CVAT, PostgreSQL and S3.

The first CVAT task of a dataset fixes its class list. That list comes from the classes every label file
declares, so a later task never stops on a class the first few images happened not to use.
"""

import hashlib
import io
import json
import os
from uuid import uuid4

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

import pytest
from PIL import Image

from storage_api.annotation import commit_annotation
from storage_api.cvat_annotations import CVATAnnotationError
from storage_api.cvat_client import configured_cvat
from storage_api.cvat_projects import ensure_project
from storage_api.cvat_provision_labels import declared_classes, file_classes
from storage_api.database import DatabaseConnector
from storage_api.deps import StorageContext
from storage_api.iceberg import IcebergConnector, sql_catalog
from storage_api.models import AnnotationCommitRequest
from storage_api.routers.cvat import provision_batch
from storage_api.s3 import S3Connector
from storage_api.settings import load_settings

TASK = "object-detection"


def coco(file_name: str, used: str, declared: list[str]) -> bytes:
    return json.dumps({"images": [{"id": 1, "file_name": file_name}],
        "annotations": [{"id": 1, "image_id": 1, "category_id": declared.index(used), "bbox": [1, 2, 30, 40]}],
        "categories": [{"id": index, "name": name} for index, name in enumerate(declared)]}).encode()


def test_coco_header_lists_unused_classes() -> None:
    assert file_classes(coco("a.png", "Header", ["Header", "Footer", " "]), "coco") == {"Header", "Footer"}


def test_unused_roboflow_parent_is_not_a_class() -> None:
    document = {"images": [], "annotations": [{"category_id": 1}], "categories": [
        {"id": 0, "name": "news", "supercategory": "none"}, {"id": 1, "name": "cat", "supercategory": "news"},
        {"id": 2, "name": "dog", "supercategory": "news"}]}
    assert file_classes(json.dumps(document).encode(), "coco") == {"cat", "dog"}
    document["annotations"].append({"category_id": 0})
    assert file_classes(json.dumps(document).encode(), "coco") == {"news", "cat", "dog"}


def test_record_files_name_classes_row_by_row() -> None:
    rows = [{"file_name": "a.png", "labels": ["Invoice"]}, {"file_name": "b.png", "labels": ["Receipt", "Invoice"]}]
    assert file_classes("\n".join(map(json.dumps, rows)).encode(), "jsonl") == {"Invoice", "Receipt"}


class Dataset:
    """Three images, each with a label file of its own. Files are added one by one."""

    def __init__(self) -> None:
        self.settings = settings = load_settings()
        self.database = DatabaseConnector(settings.database_url, 1, 4)
        self.database._pool.open(wait=True, timeout=30)
        self.s3 = S3Connector(settings.s3_internal_endpoint, settings.s3_public_endpoint,
            settings.s3_access_key_id, settings.s3_secret_access_key, settings.s3_region,
            settings.s3_addressing_style, settings.s3_bucket, settings.s3_key_prefix,
            settings.presigned_url_ttl_seconds, 4)
        self.iceberg = IcebergConnector(sql_catalog(settings.database_url,
            f"s3://{settings.s3_bucket}/{self.s3.curated_root}iceberg", settings.s3_internal_endpoint,
            settings.s3_access_key_id, settings.s3_secret_access_key, settings.s3_region, settings.s3_addressing_style))
        self.storage = StorageContext(settings, self.database, self.s3, self.iceberg)
        self.client = configured_cvat()
        self.native_id = self.client.request("GET", "users/self", None).json()["id"]
        self.id = uuid4()
        self.slug = "declared-" + self.id.hex
        binding = self.client.cloud_binding()
        with self.database.comparison_connection() as connection:
            self.owner = connection.execute("SELECT user_id,display_name FROM users WHERE cvat_user_id=%s AND is_admin",
                (self.native_id,)).fetchone()
            assert self.owner is not None, "Integration credential must belong to a Hub admin"
            self.images = []
            for _ in range(3):
                buffer = io.BytesIO()
                Image.frombytes("RGB", (120, 120), os.urandom(120 * 120 * 3)).save(buffer, "PNG")
                digest = hashlib.sha256(buffer.getvalue()).digest()
                key = f"{self.s3.raw_root}declared-test/{digest.hex()}.png"
                assert key.startswith(binding.prefix)
                self.s3.put_landing(key, buffer.getvalue(), "image/png")
                connection.execute("INSERT INTO blobs(content_sha256,kind,s3_bucket,s3_key,size_bytes,mime,status,ingest_date) "
                    "VALUES(%s,'image',%s,%s,%s,'image/png','active',CURRENT_DATE)", (digest, binding.bucket, key, buffer.tell()))
                connection.execute("INSERT INTO images(content_sha256,width,height,channels,phash64) VALUES(%s,120,120,3,0)", (digest,))
                self.images.append(digest)
            connection.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id,task_categories) VALUES(%s,%s,'Declared classes fixture',%s,%s)",
                (self.id, self.slug, self.owner[0], [TASK]))
            for index, image in enumerate(self.images):
                connection.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,
                    original_name,original_path,landing_key,batch_id,attrs,ingest_date)
                    VALUES(%s,%s,%s,'test',%s,%s,%s,'declared','{}',CURRENT_DATE)""",
                    (uuid4(), image, self.id, f"{index}.png", f"{index}.png", f"declared/{self.id.hex}/{index}"))
        self.lock = self.database.wait_for_dataset_version_lock(self.id, 30)

    def upload(self, index: int, used: str, declared: list[str]) -> None:
        identifier = uuid4()
        key = f"{self.s3.raw_root}declared-test/{identifier}.json"
        self.s3.put_landing(key, coco(f"{index}.png", used, declared), "application/json")
        commit_annotation(self.s3, self.database, AnnotationCommitRequest(annotation_set_id=identifier, dataset_id=self.id,
            task=TASK, annotation_format="coco", media_type="application/json", source_system="test",
            original_name=f"{index}.json", landing_key=key, created_by=self.owner[1],
            assets=[self.images[index].hex()], metadata={}), self.settings.max_annotation_bytes, "accepted")

    def provision(self, index: int, labels: list[str]) -> None:
        provision_batch(self.storage, self.id, self.slug, TASK, labels, [self.images[index]], self.native_id, self.owner[1])

    def classes(self) -> list[str]:
        project = self.database.cvat_project(self.id)
        return sorted(label.name for label in self.client.project_labels(project.project_id)) if project else []

    def close(self) -> None:
        self.database.release_dataset_version_lock(self.lock, self.id)
        project = self.database.cvat_project(self.id)
        if project is not None:
            self.client.delete_project(project.project_id)
        self.iceberg.delete_dataset_state(str(self.id))
        with self.database.comparison_connection() as connection:
            for table in ("cvat_tasks", "annotation_sets", "image_aliases"):
                connection.execute(f"DELETE FROM {table} WHERE dataset_id=%s", (self.id,))
            connection.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            connection.execute("DELETE FROM audit_log WHERE dataset_id=%s", (self.id,))
            connection.execute("DELETE FROM datasets WHERE dataset_id=%s", (self.id,))
            connection.execute("DELETE FROM images WHERE content_sha256=ANY(%s)", (self.images,))
            connection.execute("DELETE FROM blobs WHERE content_sha256=ANY(%s)", (self.images,))
        self.database._pool.close()


@pytest.fixture
def dataset():
    value = Dataset()
    try:
        yield value
    finally:
        value.close()


@pytest.mark.parametrize("labels", [[], ["Stamp"]])
def test_first_task_takes_the_classes_of_every_file(dataset: Dataset, labels: list[str]) -> None:
    declared = ["Header", "Paragraph", "Footer", "Image", "Column 7"]
    dataset.upload(0, "Header", declared)
    dataset.upload(1, "Footer", declared)
    dataset.database.replace_cvat_label_aliases(dataset.id, {"Column 7": None, "Paragraph": "Header"}, dataset.owner[1])
    assert declared_classes(dataset.storage, dataset.id) == {"Header", "Footer", "Image"}
    # The partner's job creation makes the project with the form's classes before the first task.
    ensure_project(dataset.storage, dataset.id, dataset.slug, labels)
    dataset.provision(0, labels)
    assert dataset.classes() == sorted({"Header", "Footer", "Image", *labels})
    dataset.provision(1, labels)
    assert len(dataset.database.cvat_tasks(dataset.id)) == 2

    # A class that arrives after the list is fixed still needs a decision, which the form can give.
    dataset.upload(2, "Chart", ["Header", "Chart"])
    with pytest.raises(CVATAnnotationError, match="'Chart'"):
        dataset.provision(2, labels)
    assert "Chart" not in dataset.classes()
    dataset.provision(2, [*labels, "Chart"])
    assert "Chart" in dataset.classes() and len(dataset.database.cvat_tasks(dataset.id)) == 3
