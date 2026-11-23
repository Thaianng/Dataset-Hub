"""Run inside cvat_server against real CVAT and PostgreSQL.

Classes entered for a KIE task become field labels (kie_key + content); no reserved
KIE/QA label is created unless a task needs it.
"""

import os
from uuid import uuid4

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

import pytest

from storage_api.cvat_annotations import CVATAnnotationError
from storage_api.cvat_client import configured_cvat
from storage_api.cvat_content import named_fields
from storage_api.cvat_provision_labels import label_options, validate_label_names
from storage_api.database import DatabaseConnector
from storage_api.deps import StorageContext
from storage_api.iceberg import IcebergConnector, sql_catalog
from storage_api.routers.cvat import provision_batch
from storage_api.s3 import S3Connector
from storage_api.settings import load_settings

KIE = "key-information-extraction"


def test_kie_classes_become_field_labels() -> None:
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
    lock = None
    try:
        binding = client.cloud_binding()
        with database.comparison_connection() as connection:
            owner = connection.execute("SELECT user_id,display_name FROM users WHERE cvat_user_id=%s AND is_admin", (native_id,)).fetchone()
            assert owner is not None, "Integration credential must belong to a Hub admin"
            image = connection.execute("""SELECT i.content_sha256 FROM images i JOIN blobs b USING(content_sha256)
                WHERE b.s3_bucket=%s AND b.s3_key LIKE %s AND b.status='active'
                AND i.width>=100 AND i.height>=100 ORDER BY b.size_bytes LIMIT 1""", (binding.bucket, binding.prefix + '%')).fetchone()
            assert image is not None, "An existing cloud-backed image is required"
            connection.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id,task_categories) VALUES(%s,%s,'KIE field fixture',%s,%s)",
                (dataset, 'kie-fields-' + dataset.hex, owner[0], [KIE]))
            connection.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,
                original_name,original_path,landing_key,batch_id,attrs,ingest_date)
                VALUES(%s,%s,%s,'test','page.png','page.png',%s,'kie-fields','{}',CURRENT_DATE)""",
                (uuid4(), image[0], dataset, 'kie-fields/' + dataset.hex))

        options = label_options(storage, dataset)
        assert options.builtin_labels[KIE] == [] and options.builtin_labels["visual-question-answering"] == ["QA"]
        assert options.builtin_labels["text-recognition"] == ["OCR"] and options.builtin_labels["object-detection"] == []
        with pytest.raises(CVATAnnotationError, match="KIE field names"):
            validate_label_names(storage, dataset, KIE, [])

        lock = database.wait_for_dataset_version_lock(dataset, 30)
        provision_batch(storage, dataset, 'kie-fields-' + dataset.hex, KIE, ["so_tien", "ngay_cap"], [image[0]], native_id, owner[1])
        project = database.cvat_project(dataset)
        assert project is not None
        labels = client.project_labels(project.project_id)
        assert sorted(label.name for label in labels) == ["ngay_cap", "so_tien"]
        assert {name: field.key for name, field in named_fields(labels).items()} == {"ngay_cap": "ngay_cap", "so_tien": "so_tien"}
        for label in labels:
            content = next(attribute for attribute in label.attributes if attribute.name == "content")
            assert content.mutable and content.input_type == "text"

        database.release_dataset_version_lock(lock, dataset)
        lock = None
        options = label_options(storage, dataset)
        assert options.kie_fields == ["ngay_cap", "so_tien"] and options.configured_labels == []
        validate_label_names(storage, dataset, KIE, [])
        print("PASS: KIE classes -> field labels with kie_key/content; no reserved KIE/QA label; existing fields satisfy the label check")
    finally:
        if lock is not None:
            database.release_dataset_version_lock(lock, dataset)
        project = database.cvat_project(dataset)
        if project is not None:
            client.delete_project(project.project_id)
        iceberg.delete_dataset_state(str(dataset))
        with database.comparison_connection() as connection:
            connection.execute('DELETE FROM cvat_tasks WHERE dataset_id=%s', (dataset,))
            connection.execute('DELETE FROM image_aliases WHERE dataset_id=%s', (dataset,))
            connection.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            connection.execute('DELETE FROM audit_log WHERE dataset_id=%s', (dataset,))
            connection.execute('DELETE FROM datasets WHERE dataset_id=%s', (dataset,))
        database._pool.close()


if __name__ == '__main__':
    test_kie_classes_become_field_labels()
