"""Run inside cvat_server against real CVAT, PostgreSQL, S3 and Iceberg.

Custom CVAT label attributes survive the whole loop: upload COCO with attribute definitions,
provision a CVAT task, sync back, edit in CVAT, freeze a version and restore it into CVAT.
"""

import json
import os
from uuid import uuid4

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from django.db import transaction

from cvat.apps.engine.models import AttributeSpec
from storage_api.annotation import commit_annotation
from storage_api.cvat_attributes import ATTRIBUTE_DEFINITIONS_KEY, AttributeDefinition, merged_definitions, specs_by_name
from storage_api.cvat_client import configured_cvat
from storage_api.cvat_content import ensure_custom_attributes
from storage_api.cvat_revert import apply_native_tasks, prepare_tasks
from storage_api.cvat_sync import sync_task
from storage_api.database import DatabaseConnector
from storage_api.deps import StorageContext
from storage_api.iceberg import IcebergConnector, sql_catalog
from storage_api.label_semantics import label_content
from storage_api.models import AnnotationCommitRequest, FreezeVersionRequest, VersionSelector
from storage_api.routers.asset_workspace import read_labels, selected_assets
from storage_api.routers.cvat import load_documents, provision_batch
from storage_api.s3 import S3Connector
from storage_api.settings import load_settings
from storage_api.versioning import freeze_version
from storage_api.workspace_models import WorkspaceSelection

PARAGRAPH = [
    {"name": "quality", "input_type": "select", "mutable": True, "default_value": "clear", "values": ["clear", "blurry"]},
    {"name": "handwritten", "input_type": "checkbox", "mutable": True, "default_value": "false", "values": ["false"]},
    {"name": "angle", "input_type": "number", "mutable": True, "default_value": "0", "values": ["-90", "90", "1"]},
    {"name": "note", "input_type": "text", "mutable": True, "default_value": "", "values": []},
]
INVOICE = [{"name": "language", "input_type": "select", "mutable": True, "default_value": "vi", "values": ["vi", "en"]}]
UPLOADED = {"quality": "blurry", "handwritten": True, "angle": -45, "note": "Ghi chú có dấu"}


def native_values(item: dict, specs: dict[str, tuple[int, AttributeDefinition]]) -> dict[str, str]:
    names = {spec_id: name for name, (spec_id, _) in specs.items()}
    return {names[value["spec_id"]]: value["value"] for value in item["attributes"] if value["spec_id"] in names}


def test_custom_attributes_round_trip() -> None:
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
    slug = "attributes-" + dataset.hex
    project_id = None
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
            digest = image[0].hex()
            connection.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Attributes fixture',%s)",
                (dataset, slug, owner[0]))
            connection.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,
                original_name,original_path,landing_key,batch_id,attrs,ingest_date)
                VALUES(%s,%s,%s,'test','page.png','page.png',%s,'attributes-test','{}',CURRENT_DATE)""",
                (uuid4(), image[0], dataset, 'attributes-test/' + dataset.hex))
        lock = database.wait_for_dataset_version_lock(dataset, 30)
        uploads = [
            ("object-detection", {"id": 1, "name": "paragraph", "attributes": PARAGRAPH},
             {"bbox": [10, 10, 50, 20], "text": "28/12/2015", "attributes": UPLOADED}),
            ("image-classification", {"id": 1, "name": "invoice", "attributes": INVOICE}, {"attributes": {"language": "en"}}),
        ]
        for task, category, annotation in uploads:
            identifier = uuid4()
            content = json.dumps({"images": [{"id": 1, "file_name": "page.png"}], "categories": [category],
                "annotations": [{"id": 1, "image_id": 1, "category_id": 1, **annotation}]}, ensure_ascii=False).encode()
            key = s3.raw_root + 'attributes-test/' + str(identifier) + '.json'
            s3.put_landing(key, content, 'application/json')
            commit_annotation(s3, database, AnnotationCommitRequest(annotation_set_id=identifier,
                dataset_id=dataset, task=task, annotation_format='coco', media_type='application/json',
                source_system='test', original_name=str(identifier) + '.json', landing_key=key,
                created_by=owner[1], assets=[digest], metadata={}), settings.max_annotation_bytes, 'accepted')

        assets, descriptors = selected_assets(storage, dataset, WorkspaceSelection(hashes=[digest], version=None))
        stored = {row.task: row.metadata.get(ATTRIBUTE_DEFINITIONS_KEY) for row in descriptors.values()}
        assert stored == {"object-detection": {"paragraph": PARAGRAPH}, "image-classification": {"invoice": INVOICE}}
        original = read_labels(storage, assets, descriptors, None)[digest]
        classified = next(entry for entry in original if entry.task == "image-classification")
        assert classified.label["attributes"] == {"invoice": {"language": "en"}}
        original_content = label_content(original)
        _, _, _, definitions = load_documents(storage, dataset, 'object-detection', [digest])
        assert {name: [item.model_dump() for item in items] for name, items in definitions.items()} == {
            "paragraph": PARAGRAPH, "invoice": INVOICE}

        # COCO -> CVAT: specs are created on the project labels and every value is written.
        provision_batch(storage, dataset, slug, 'object-detection', [], [image[0]], native_id, owner[1])
        row = database.cvat_tasks(dataset)[0]
        project_id = row.project_id
        assert row.ready
        specs = specs_by_name(client.labels(row.task_id))
        assert {name: [item.model_dump() for _, item in values.values()] for name, values in specs.items()} == {
            "paragraph": PARAGRAPH, "invoice": INVOICE}
        job = client.jobs(row.task_id)[0]
        native = client.request('GET', f'jobs/{job.id}/annotations', None).json()
        assert len(native['shapes']) == 1 and len(native['tags']) == 1
        assert native_values(native['shapes'][0], specs['paragraph']) == {
            "quality": "blurry", "handwritten": "true", "angle": "-45", "note": "Ghi chú có dấu"}
        assert native_values(native['tags'][0], specs['invoice']) == {"language": "en"}

        # Provisioning again never duplicates or changes specs.
        before = AttributeSpec.objects.filter(label__project_id=project_id).count()
        ensure_custom_attributes(row.task_id, definitions)
        assert AttributeSpec.objects.filter(label__project_id=project_id).count() == before

        # CVAT -> COCO: an untouched job syncs back to exactly the uploaded labels.
        sync_task(storage, row, owner[1])
        assets, descriptors = selected_assets(storage, dataset, WorkspaceSelection(hashes=[digest], version=None))
        saved = read_labels(storage, assets, descriptors, None)[digest]
        assert label_content(saved) == original_content
        # Every synced part carries the definitions of the project's labels; together they match the upload.
        merged = merged_definitions([row.metadata.get(ATTRIBUTE_DEFINITIONS_KEY) for row in descriptors.values()])
        assert {name: [item.model_dump() for item in items] for name, items in merged.items()} == {
            "paragraph": PARAGRAPH, "invoice": INVOICE}
        historical = client.request('GET', f'dataset-hub/v1/cvat/tasks/{row.task_id}/history-shapes?name={digest}'
            f'&revision={database.cvat_job_sync(row.task_id)[0].annotation_set_id}', None).json()
        assert native_values(historical['shapes'][0], specs['paragraph'])['quality'] == 'blurry'
        freeze_version(s3, database, iceberg, FreezeVersionRequest(dataset_id=dataset, dataset_name=slug,
            dataset_version='before', created_by=owner[1], selector=VersionSelector(dataset_id=dataset)))

        # Edits made in CVAT reach the Hub with their types.
        quality, angle, language = specs['paragraph']['quality'][0], specs['paragraph']['angle'][0], specs['invoice']['language'][0]
        for item in native['shapes'] + native['tags']:
            for value in item['attributes']:
                value['value'] = {quality: 'clear', angle: '30', language: 'vi'}.get(value['spec_id'], value['value'])
        native = {**native, **{kind: [{key: value for key, value in item.items() if key != 'id'} for item in native[kind]]
            for kind in ('shapes', 'tags')}}
        client.request('PUT', f'jobs/{job.id}/annotations', native)
        sync_task(storage, database.cvat_tasks(dataset)[0], owner[1])
        assets, descriptors = selected_assets(storage, dataset, WorkspaceSelection(hashes=[digest], version=None))
        edited = read_labels(storage, assets, descriptors, None)[digest]
        paragraph = next(entry for entry in edited if entry.task == "object-detection").label["annotations"][0]
        assert paragraph["attributes"] == {"quality": "clear", "handwritten": True, "angle": 30, "note": "Ghi chú có dấu"}
        assert next(entry for entry in edited if entry.task == "image-classification").label["attributes"] == {"invoice": {"language": "vi"}}

        # Restoring the frozen version writes the old values back into the same CVAT task.
        assets, descriptors = selected_assets(storage, dataset, WorkspaceSelection(hashes=[digest], version='before'))
        frozen = read_labels(storage, assets, descriptors, None)
        plans = prepare_tasks(database.cvat_tasks(dataset), frozen)
        with transaction.atomic():
            apply_native_tasks(plans)
        restored = client.request('GET', f'jobs/{job.id}/annotations', None).json()
        assert native_values(restored['shapes'][0], specs['paragraph'])['quality'] == 'blurry'
        assert native_values(restored['tags'][0], specs['invoice']) == {"language": "en"}
        assert AttributeSpec.objects.filter(label__project_id=project_id).count() == before
        sync_task(storage, database.cvat_tasks(dataset)[0], owner[1])
        assets, descriptors = selected_assets(storage, dataset, WorkspaceSelection(hashes=[digest], version=None))
        assert label_content(read_labels(storage, assets, descriptors, None)[digest]) == original_content
        print('PASS: COCO attribute definitions stored; CVAT specs provisioned once; values typed both ways; '
              'CVAT edits synced; history view; version restore writes old values back')
    finally:
        if lock is not None:
            database.release_dataset_version_lock(lock, dataset)
        if project_id is None:
            project = database.cvat_project(dataset)
            project_id = project.project_id if project else None
        if project_id is not None:
            client.delete_project(project_id)
        iceberg.delete_dataset_state(str(dataset))
        with database.comparison_connection() as connection:
            connection.execute('DELETE FROM cvat_tasks WHERE dataset_id=%s', (dataset,))
            connection.execute('DELETE FROM dataset_versions WHERE dataset_id=%s', (dataset,))
            connection.execute('DELETE FROM annotation_sets WHERE dataset_id=%s', (dataset,))
            connection.execute('DELETE FROM image_aliases WHERE dataset_id=%s', (dataset,))
            connection.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            connection.execute('DELETE FROM audit_log WHERE dataset_id=%s', (dataset,))
            connection.execute('DELETE FROM datasets WHERE dataset_id=%s', (dataset,))
        database._pool.close()


if __name__ == '__main__':
    test_custom_attributes_round_trip()
