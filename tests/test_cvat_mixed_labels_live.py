"""Run inside cvat_server against real CVAT, PostgreSQL, S3 and Iceberg.

Creates two isolated datasets sharing one existing image. The mixed dataset
exercises native provisioning, Save, deletion, history and immutable versions.
"""

import hashlib
import json
import os
from uuid import uuid4

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from cvat.apps.engine.models import Job
from storage_api.annotation import commit_annotation
from storage_api.cvat_annotations import CVATAnnotations
from storage_api.cvat_client import configured_cvat
from storage_api.cvat_sync import sync_task
from storage_api.database import DatabaseConnector
from storage_api.deps import StorageContext
from storage_api.iceberg import IcebergConnector, sql_catalog
from storage_api.label_semantics import label_content
from storage_api.errors import AnnotationValidationError
from storage_api.models import AnnotationCommitRequest, FreezeVersionRequest, VersionSelector
from storage_api.routers.asset_workspace import read_labels, selected_assets
from storage_api.routers.cvat import load_documents, provision_batch
from storage_api.s3 import S3Connector
from storage_api.settings import load_settings
from storage_api.versioning import freeze_version
from storage_api.workspace_models import WorkspaceSelection


def test_mixed_labels() -> None:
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
    datasets = [uuid4(), uuid4(), uuid4()]  # labelled, foreign, replacement guard
    second = hashlib.sha256(b'mixed-labels-second-image-' + datasets[2].bytes).digest()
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
            for dataset in datasets:
                connection.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Mixed labels fixture',%s)",
                    (dataset, 'mixed-' + dataset.hex, owner[0]))
                connection.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,
                    original_name,original_path,landing_key,batch_id,attrs,ingest_date)
                    VALUES(%s,%s,%s,'test','page.png','page.png',%s,'mixed-test','{}',CURRENT_DATE)""",
                    (uuid4(), image[0], dataset, 'mixed-test/' + dataset.hex))
            # A second image, outside the cloud binding prefix, lets one label file cover two images.
            connection.execute("INSERT INTO blobs(content_sha256,kind,s3_bucket,s3_key,size_bytes,mime,status,ingest_date) "
                "VALUES(%s,'image',%s,%s,1,'image/png','active',CURRENT_DATE)", (second, binding.bucket, 'mixed-test-guard/' + second.hex()))
            connection.execute("INSERT INTO images(content_sha256,width,height,channels,phash64) VALUES(%s,120,120,3,0)", (second,))
            connection.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,
                original_name,original_path,landing_key,batch_id,attrs,ingest_date)
                VALUES(%s,%s,%s,'test','second.png','second.png',%s,'mixed-test','{}',CURRENT_DATE)""",
                (uuid4(), second, datasets[2], 'mixed-test/second-' + datasets[2].hex))
        lock = database.wait_for_dataset_version_lock(datasets[0], 30)
        ocr_text = 'Tiếng Việt có dấu\nĐây là đoạn văn OCR.'
        examples = [
            (datasets[0], 'object-detection', 'Table', {"bbox": [1, 2, 30, 40], "text": '<table>before</table>'}),
            (datasets[0], 'image-segmentation', 'Region', {"bbox": [1, 1, 9, 9], "segmentation": [[1, 1, 10, 1, 10, 10]]}),
            (datasets[0], 'key-information-extraction', 'KIE', {"text": 'ABC', "document_annotation": {"kind": 'kie', "key": 'Name'}}),
            (datasets[0], 'visual-question-answering', 'QA', {"text": '42', "document_annotation": {"kind": 'qa', "key": 'Total?'}}),
            (datasets[0], 'text-recognition', 'OCR', {"text": ocr_text}),
            (datasets[0], 'image-classification', 'Invoice', {}),
            (datasets[0], 'text-detection', 'Text', {"bbox": [1, 2, 30, 10], "text": 'Vùng chữ'}),
            (datasets[1], 'visual-question-answering', 'QA', {"text": 'FOREIGN', "document_annotation": {"kind": 'qa', "key": 'Other dataset'}}),
        ]
        for dataset, task, category, annotation in examples:
            identifier = uuid4()
            content = json.dumps({"images": [{"id": 1, "file_name": "page.png"}],
                "categories": [{"id": 1, "name": category}],
                "annotations": [{"id": 1, "image_id": 1, "category_id": 1, **annotation}]}).encode()
            annotation_format = 'jsonl' if task in {'text-recognition', 'image-classification', 'visual-question-answering'} and dataset == datasets[0] else 'coco'
            media_type = 'application/x-ndjson' if task in {'text-recognition', 'image-classification', 'visual-question-answering'} and dataset == datasets[0] else 'application/json'
            if task == 'text-recognition':
                content = (json.dumps({'file_name': 'page.png', 'text': ocr_text}, ensure_ascii=False) + '\n').encode()
            if task == 'image-classification':
                content = (json.dumps({'file_name': 'page.png', 'labels': ['Invoice']}) + '\n').encode()
            if task == 'visual-question-answering' and dataset == datasets[0]:
                content = (json.dumps({'file_name': 'page.png', 'question': 'Total?', 'answer': '42'}) + '\n').encode()
            key = s3.raw_root + 'mixed-test/' + str(identifier) + '.json'
            s3.put_landing(key, content, media_type)
            body = AnnotationCommitRequest(annotation_set_id=identifier,
                dataset_id=dataset, task=task, annotation_format=annotation_format, media_type=media_type,
                source_system='test', original_name=str(identifier) + '.json', landing_key=key,
                created_by=owner[1], assets=[digest], metadata={})
            commit_annotation(s3, database, body, settings.max_annotation_bytes, 'accepted')
        # Replacing an OCR file with one that covers fewer images must not drop the other images' labels.
        guard_rows = [{'file_name': 'page.png', 'text': ocr_text}, {'file_name': 'second.png', 'text': 'Trang hai'}]
        guard = None
        for rows, assets in ((guard_rows, [digest, second.hex()]), (guard_rows[:1], [digest])):
            identifier = uuid4()
            key = s3.raw_root + 'mixed-test/' + str(identifier) + '.jsonl'
            s3.put_landing(key, b''.join((json.dumps(row, ensure_ascii=False) + '\n').encode() for row in rows), 'application/x-ndjson')
            body = AnnotationCommitRequest(annotation_set_id=identifier, dataset_id=datasets[2], task='text-recognition',
                annotation_format='jsonl', media_type='application/x-ndjson', source_system='test',
                original_name='ocr.jsonl', landing_key=key, created_by=owner[1], assets=assets, metadata={},
                supersedes=guard)
            if guard is None:
                guard = commit_annotation(s3, database, body, settings.max_annotation_bytes, 'accepted').annotation_set.annotation_set_id
                continue
            try:
                commit_annotation(s3, database, body, settings.max_annotation_bytes, 'accepted')
            except AnnotationValidationError as error:
                assert 'would remove labels for 1 images' in str(error)
            else:
                raise AssertionError('Partial replacement removed existing OCR labels')
            assert database.annotation_set_metadata(identifier) is None
        documents, _, scopes, _ = load_documents(storage, datasets[0], 'object-detection', [digest])
        assert sum(len(document.annotations) for document in documents) == 7
        assert 'FOREIGN' not in str(documents)
        # The text-region file was uploaded as text-detection and is stored as object-detection.
        assert sorted(scopes) == ['image-classification', 'image-segmentation', 'key-information-extraction',
            'object-detection', 'text-recognition', 'visual-question-answering']
        assets, descriptors = selected_assets(storage, datasets[0], WorkspaceSelection(hashes=[digest], version=None))
        original_content = label_content(read_labels(storage, assets, descriptors, None)[digest])
        provision_batch(storage, datasets[0], 'mixed-' + datasets[0].hex, 'object-detection', [], [image[0]], native_id, owner[1])
        row = database.cvat_tasks(datasets[0])[0]
        project_id = row.project_id
        assert row.ready
        assert database.cvat_pending_assets(datasets[0], 'visual-question-answering', 10) == []
        job = client.jobs(row.task_id)[0]
        native = client.request('GET', f'jobs/{job.id}/annotations', None).json()
        assert len(native['shapes']) == 3 and len(native['tags']) == 4
        assert 'FOREIGN' not in json.dumps(native)
        sync_task(storage, row, owner[1])
        assets, descriptors = selected_assets(storage, datasets[0], WorkspaceSelection(hashes=[digest], version=None))
        saved = read_labels(storage, assets, descriptors, None)[digest]
        assert len(saved) == 6 and len(label_content(saved)) == 7  # one synced set per task
        assert label_content(saved) == original_content
        bundle = database.cvat_job_sync(row.task_id)[0].annotation_set_id
        historical = client.request('GET', f'dataset-hub/v1/cvat/tasks/{row.task_id}/history-shapes?name={digest}&revision={bundle}', None).json()
        assert len(historical['shapes']) == 3 and len(historical['tags']) == 4
        version = freeze_version(s3, database, iceberg, FreezeVersionRequest(dataset_id=datasets[0],
            dataset_name='mixed-' + datasets[0].hex, dataset_version='before', created_by=owner[1],
            selector=VersionSelector(dataset_id=datasets[0])))
        assert version.member_count == 1
        definitions = {label.name: label.id for label in client.labels(row.task_id)}
        assert next(tag for tag in native['tags'] if tag['label_id'] == definitions['OCR'])['attributes'][0]['value'] == ocr_text
        native['tags'] = [tag for tag in native['tags'] if tag['label_id'] != definitions['QA']]
        for tag in native['tags']:
            if tag['label_id'] == definitions['OCR']:
                tag['attributes'][0]['value'] = 'Nội dung đã sửa\nGiữ xuống dòng.'
        for shape in native['shapes']:
            if shape['label_id'] == definitions['Table']:
                shape['attributes'][0]['value'] = '<table>after</table>'
        native = {**native, **{kind: [{key: value for key, value in item.items() if key != 'id'}
            for item in native[kind]] for kind in ('shapes', 'tags')}}
        client.request('PUT', f'jobs/{job.id}/annotations', native)
        sync_task(storage, database.cvat_tasks(datasets[0])[0], owner[1])
        assets, descriptors = selected_assets(storage, datasets[0], WorkspaceSelection(hashes=[digest], version=None))
        saved = read_labels(storage, assets, descriptors, None)[digest]
        assert len(label_content(saved)) == 6
        assert 'Nội dung đã sửa' in str(saved) and 'Đây là đoạn văn OCR.' not in str(saved)
        assert '<table>after</table>' in str(saved) and '<table>before</table>' not in str(saved)
        assert label_content([entry for entry in saved if entry.task == 'visual-question-answering']) == []
        assets, descriptors = selected_assets(storage, datasets[0], WorkspaceSelection(hashes=[digest], version='before'))
        frozen = read_labels(storage, assets, descriptors, None)[digest]
        assert len(label_content(frozen)) == 7
        assert '<table>before</table>' in str(frozen)
        assets, descriptors = selected_assets(storage, datasets[1], WorkspaceSelection(hashes=[digest], version=None))
        other = read_labels(storage, assets, descriptors, None)[digest]
        assert len(other) == 1 and 'FOREIGN' in str(other)
        restored = CVATAnnotations.model_validate({**historical, "version": 0, "tracks": []})
        client.request('PUT', f'jobs/{job.id}/annotations', restored.model_dump(mode='json', exclude_none=True))
        sync_task(storage, database.cvat_tasks(datasets[0])[0], owner[1])
        assets, descriptors = selected_assets(storage, datasets[0], WorkspaceSelection(hashes=[digest], version=None))
        assert len(label_content(read_labels(storage, assets, descriptors, None)[digest])) == 7
        Job.objects.filter(pk=job.id).update(stage='acceptance', state='completed')
        sync_task(storage, database.cvat_tasks(datasets[0])[0], owner[1])
        reviewed = freeze_version(s3, database, iceberg, FreezeVersionRequest(dataset_id=datasets[0],
            dataset_name='mixed-' + datasets[0].hex, dataset_version='reviewed', created_by=owner[1],
            selector=VersionSelector(dataset_id=datasets[0], cvat_reviewed_only=True)))
        assert reviewed.member_count == 1
        assets, descriptors = selected_assets(storage, datasets[0], WorkspaceSelection(hashes=[digest], version='reviewed'))
        assert len(label_content(read_labels(storage, assets, descriptors, None)[digest])) == 7
        print('PASS: classification JSONL and VQA JSONL -> native tags; text detection bbox/text; OCR JSONL -> editable native tag -> Save, multiline Vietnamese, immutable history and restore; provision mixed labels; dataset isolation; no duplicate assignment; Save; delete QA; complete history; freeze including reviewed-only; restore; no duplicate labels')
    finally:
        if lock is not None:
            database.release_dataset_version_lock(lock, datasets[0])
        if project_id is None:
            project = database.cvat_project(datasets[0])
            project_id = project.project_id if project else None
        if project_id is not None:
            client.delete_project(project_id)
        for dataset in datasets:
            iceberg.delete_dataset_state(str(dataset))
        with database.comparison_connection() as connection:
            connection.execute('DELETE FROM cvat_tasks WHERE dataset_id=ANY(%s)', (datasets,))
            connection.execute('DELETE FROM dataset_versions WHERE dataset_id=ANY(%s)', (datasets,))
            connection.execute('DELETE FROM annotation_sets WHERE dataset_id=ANY(%s)', (datasets,))
            connection.execute('DELETE FROM image_aliases WHERE dataset_id=ANY(%s)', (datasets,))
            connection.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            connection.execute('DELETE FROM audit_log WHERE dataset_id=ANY(%s)', (datasets,))
            connection.execute('DELETE FROM datasets WHERE dataset_id=ANY(%s)', (datasets,))
            connection.execute('DELETE FROM images WHERE content_sha256=%s', (second,))
            connection.execute('DELETE FROM blobs WHERE content_sha256=%s', (second,))
        database._pool.close()


if __name__ == '__main__':
    test_mixed_labels()
