"""Run inside cvat_server: every box class of a dataset whose boxes carry text gets the text field in CVAT."""

import json
import os
from uuid import UUID, uuid4

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from cvat.apps.engine.models import Label, LabeledShape
from storage_api.annotation import commit_annotation
from storage_api.cvat_client import configured_cvat
from storage_api.cvat_content import content_attributes
from storage_api.cvat_projects import ensure_provision_project
from storage_api.database import DatabaseConnector
from storage_api.deps import StorageContext
from storage_api.iceberg import IcebergConnector, sql_catalog
from storage_api.models import AnnotationCommitRequest
from storage_api.routers.cvat import provision_batch
from storage_api.s3 import S3Connector
from storage_api.settings import load_settings


@pytest.mark.parametrize("classified", [False, True], ids=["boxes-only", "with-whole-image-classes"])
def test_text_field(classified: bool) -> None:
    settings = load_settings()
    database = DatabaseConnector(settings.database_url, 1, 4)
    database._pool.open(wait=True, timeout=30)
    s3 = S3Connector(settings.s3_internal_endpoint, settings.s3_public_endpoint,
        settings.s3_access_key_id, settings.s3_secret_access_key, settings.s3_region,
        settings.s3_addressing_style, settings.s3_bucket, settings.s3_key_prefix,
        settings.presigned_url_ttl_seconds, 4)
    iceberg = IcebergConnector(sql_catalog(settings.database_url,
        f"s3://{settings.s3_bucket}/{s3.curated_root}iceberg", settings.s3_internal_endpoint,
        settings.s3_access_key_id, settings.s3_secret_access_key, settings.s3_region, settings.s3_addressing_style))
    storage = StorageContext(settings, database, s3, iceberg)
    client = configured_cvat()
    native_id = client.request("GET", "users/self", None).json()["id"]
    dataset = uuid4()
    slug = "text-field-" + dataset.hex
    lock = None
    try:
        binding = client.cloud_binding()
        with database.comparison_connection() as connection:
            owner = connection.execute("SELECT user_id,display_name FROM users WHERE cvat_user_id=%s AND is_admin", (native_id,)).fetchone()
            assert owner is not None, "Integration credential must belong to a Hub admin"
            images = [row[0] for row in connection.execute("""SELECT i.content_sha256 FROM images i JOIN blobs b USING(content_sha256)
                WHERE b.s3_bucket=%s AND b.s3_key LIKE %s AND b.status='active'
                AND i.width>=100 AND i.height>=100 ORDER BY b.size_bytes LIMIT 2""", (binding.bucket, binding.prefix + '%')).fetchall()]
            assert len(images) == 2, "Two existing cloud-backed images are required"
            connection.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Text field fixture',%s)",
                (dataset, slug, owner[0]))
            for image in images:
                connection.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,
                    original_name,original_path,landing_key,batch_id,attrs,ingest_date)
                    VALUES(%s,%s,%s,'test',%s,%s,%s,'text-field-test','{}',CURRENT_DATE)""",
                    (uuid4(), image, dataset, image.hex() + '.png', image.hex() + '.png', 'text-field-test/' + dataset.hex + image.hex()))
        lock = database.wait_for_dataset_version_lock(dataset, 30)

        def upload(image: bytes, task: str, annotations: list[tuple[str, dict]]) -> UUID:
            identifier = uuid4()
            names = sorted({name for name, _ in annotations})
            content = json.dumps({"images": [{"id": 1, "file_name": image.hex() + ".png"}],
                "categories": [{"id": index + 1, "name": name} for index, name in enumerate(names)],
                "annotations": [{"id": index + 1, "image_id": 1, "category_id": names.index(name) + 1, **values}
                    for index, (name, values) in enumerate(annotations)]}).encode()
            key = s3.raw_root + 'text-field-test/' + str(identifier) + '.json'
            s3.put_landing(key, content, 'application/json')
            commit_annotation(s3, database, AnnotationCommitRequest(annotation_set_id=identifier, dataset_id=dataset, task=task,
                annotation_format='coco', media_type='application/json', source_system='test', original_name=str(identifier) + '.json',
                landing_key=key, created_by=owner[1], assets=[image.hex()], metadata={}), settings.max_annotation_bytes, 'accepted')
            return identifier

        upload(images[0], 'object-detection', [("Paragraph", {"bbox": [10, 10, 50, 20], "text": "Xin chào"}),
            ("Image", {"bbox": [5, 5, 20, 20]})])
        upload(images[1], 'object-detection', [("Paragraph", {"bbox": [10, 10, 50, 20], "text": "Trang hai"})])
        if classified:
            upload(images[0], 'image-classification', [("Invoice", {})])
            upload(images[1], 'image-classification', [("Invoice", {})])

        def texted() -> set[str]:
            return set(content_attributes(client.project_labels(database.cvat_project(dataset).project_id)))

        # Title is typed in the job form: no prelabel names it, yet people must be able to enter its text.
        provision_batch(storage, dataset, slug, 'object-detection', ["Title"], [images[0]], native_id, owner[1])
        if classified:
            # A whole-image tag holds no text, so only the class with text gets the field.
            assert texted() == {"Paragraph"}, texted()
            return
        assert texted() == {"Paragraph", "Title", "Image"}, texted()

        # A class added later is covered by the next batch; one drawn without the field keeps its saved boxes as they are.
        project = ensure_provision_project(storage, dataset, slug, ["Stamp", "Logo"])
        drawn = Label.objects.get(project_id=project.project_id, name="Logo")
        shape = LabeledShape.objects.filter(label__project_id=project.project_id).first()
        LabeledShape.objects.create(job=shape.job, label=drawn, frame=shape.frame, type="rectangle", points=[1, 1, 9, 9],
            source="manual", group=0, occluded=False, outside=False, z_order=0, rotation=0)
        provision_batch(storage, dataset, slug, 'object-detection', [], [images[1]], native_id, owner[1])
        assert all(row.ready for row in database.cvat_tasks(dataset))
        assert texted() == {"Paragraph", "Title", "Image", "Stamp"}, texted()
    finally:
        if lock is not None:
            database.release_dataset_version_lock(lock, dataset)
        project = database.cvat_project(dataset)
        if project is not None:
            client.delete_project(project.project_id)
        iceberg.delete_dataset_state(str(dataset))
        with database.comparison_connection() as connection:
            connection.execute('DELETE FROM cvat_tasks WHERE dataset_id=%s', (dataset,))
            connection.execute('DELETE FROM annotation_sets WHERE dataset_id=%s', (dataset,))
            connection.execute('DELETE FROM image_aliases WHERE dataset_id=%s', (dataset,))
            connection.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            connection.execute('DELETE FROM audit_log WHERE dataset_id=%s', (dataset,))
            connection.execute('DELETE FROM datasets WHERE dataset_id=%s', (dataset,))
        database._pool.close()
