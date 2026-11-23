"""Run inside cvat_server against real PostgreSQL and S3.

Upload rules for custom label attributes: callers cannot set the definitions themselves, and a
partial update keeps the definitions of labels it did not touch.
"""

import json
import os
from uuid import UUID, uuid4

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

import pytest

from storage_api.annotation import commit_annotation
from storage_api.cvat_attributes import ATTRIBUTE_DEFINITIONS_KEY
from storage_api.database import DatabaseConnector
from storage_api.errors import AnnotationValidationError
from storage_api.models import AnnotationCommitRequest
from storage_api.s3 import S3Connector
from storage_api.settings import load_settings

QUALITY = {"name": "quality", "input_type": "select", "mutable": True, "default_value": "clear", "values": ["clear", "blurry"]}
INK = {"name": "ink", "input_type": "radio", "mutable": True, "default_value": "red", "values": ["red", "blue"]}
LANGUAGE = {"name": "language", "input_type": "select", "mutable": True, "default_value": "vi", "values": ["vi", "en"]}
URGENT = {"name": "urgent", "input_type": "checkbox", "mutable": True, "default_value": "false", "values": ["false"]}


def coco(category: dict, annotations: list[tuple[int, dict]], names: list[str]) -> bytes:
    return json.dumps({"images": [{"id": index, "file_name": name} for index, name in enumerate(names, 1)],
        "categories": [category],
        "annotations": [{"id": number, "image_id": image_id, "category_id": 1, **fields}
                        for number, (image_id, fields) in enumerate(annotations, 1)]}).encode()


def test_attribute_upload_rules() -> None:
    settings = load_settings()
    database = DatabaseConnector(settings.database_url, 1, 4)
    database._pool.open(wait=True, timeout=30)
    s3 = S3Connector(settings.s3_internal_endpoint, settings.s3_public_endpoint,
        settings.s3_access_key_id, settings.s3_secret_access_key, settings.s3_region,
        settings.s3_addressing_style, settings.s3_bucket, settings.s3_key_prefix,
        settings.presigned_url_ttl_seconds, 4)
    dataset = uuid4()
    images = [uuid4().bytes + uuid4().bytes for _ in range(2)]
    try:
        with database.comparison_connection() as connection:
            owner = connection.execute("SELECT user_id, display_name FROM users ORDER BY display_name LIMIT 1").fetchone()
            connection.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Attribute upload fixture',%s)",
                (dataset, "attribute-upload-" + dataset.hex, owner[0]))
            for index, digest in enumerate(images, 1):
                connection.execute("INSERT INTO blobs(content_sha256,kind,s3_bucket,s3_key,size_bytes,mime,status,ingest_date) "
                    "VALUES(%s,'image',%s,%s,1,'image/png','active',CURRENT_DATE)", (digest, settings.s3_bucket, 'attribute-upload/' + digest.hex()))
                connection.execute("INSERT INTO images(content_sha256,width,height,channels,phash64) VALUES(%s,120,120,3,0)", (digest,))
                connection.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,
                    original_name,original_path,landing_key,batch_id,attrs,ingest_date)
                    VALUES(%s,%s,%s,'test',%s,%s,%s,'attribute-upload','{}',CURRENT_DATE)""",
                    (uuid4(), digest, dataset, f'page{index}.png', f'page{index}.png', f'attribute-upload/{dataset.hex}/{index}'))

        def commit(task: str, content: bytes, name: str, assets: list[bytes], supersedes: UUID | None = None,
                   metadata: dict | None = None) -> UUID:
            identifier = uuid4()
            key = s3.raw_root + 'attribute-upload/' + str(identifier) + '.json'
            s3.put_landing(key, content, 'application/json')
            return commit_annotation(s3, database, AnnotationCommitRequest(annotation_set_id=identifier,
                dataset_id=dataset, task=task, annotation_format='coco', media_type='application/json',
                source_system='test', original_name=name, landing_key=key, created_by=owner[1],
                assets=[digest.hex() for digest in assets], supersedes=supersedes, metadata=metadata or {}),
                settings.max_annotation_bytes, 'accepted').annotation_set.annotation_set_id

        def definitions(annotation_set_id: UUID) -> object:
            row = database.annotation_set(annotation_set_id)
            assert row is not None
            return row.metadata.get(ATTRIBUTE_DEFINITIONS_KEY)

        both = ['page1.png', 'page2.png']
        with pytest.raises(AnnotationValidationError, match="attribute_definitions is set by the server"):
            commit('object-detection', coco({"id": 1, "name": "paragraph"}, [], both), 'forged.json', images,
                   metadata={ATTRIBUTE_DEFINITIONS_KEY: {"paragraph": [QUALITY]}})

        # COCO kept as COCO: page 1 keeps its paragraph, page 2 is replaced by a stamp.
        first = commit('object-detection', coco({"id": 1, "name": "paragraph", "attributes": [QUALITY]},
            [(1, {"bbox": [1, 1, 9, 9], "attributes": {"quality": "blurry"}}), (2, {"bbox": [1, 1, 9, 9]})], both), 'boxes.json', images)
        partial = commit('object-detection', coco({"id": 1, "name": "stamp", "attributes": [INK]},
            [(1, {"bbox": [2, 2, 8, 8], "attributes": {"ink": "blue"}})], ['page2.png']), 'boxes.json', images[1:], first)
        assert definitions(partial) == {"paragraph": [QUALITY], "stamp": [INK]}

        # Classification stored as JSONL rows: same rule.
        first = commit('image-classification', coco({"id": 1, "name": "invoice", "attributes": [LANGUAGE]},
            [(1, {"attributes": {"language": "en"}}), (2, {})], both), 'classes.json', images)
        partial = commit('image-classification', coco({"id": 1, "name": "receipt", "attributes": [URGENT]},
            [(1, {"attributes": {"urgent": True}})], ['page2.png']), 'classes.json', images[1:], first)
        assert definitions(partial) == {"invoice": [LANGUAGE], "receipt": [URGENT]}

        # Redefining a label differently in a partial update is refused instead of silently picking one.
        widened = {**LANGUAGE, "values": ["vi", "en", "fr"]}
        with pytest.raises(AnnotationValidationError, match="'invoice' has different attribute definitions"):
            commit('image-classification', coco({"id": 1, "name": "invoice", "attributes": [widened]},
                [(1, {"attributes": {"language": "fr"}})], ['page2.png']), 'classes.json', images[1:], partial)

        # Clients pass the id they uploaded; it names the COCO source of the JSONL labels in Live.
        row = database.annotation_set(partial)
        assert row is not None
        source = UUID(row.metadata["hub_normalization"]["source_annotation_set_id"])
        replaced = database.annotation_set(commit('image-classification', coco({"id": 1, "name": "receipt"},
            [(1, {}), (2, {})], both), 'classes.json', images, source))
        assert replaced is not None and replaced.annotation_format == 'jsonl'
        uploaded = database.annotation_set(replaced.supersedes)
        assert uploaded is not None and uploaded.supersedes == partial
    finally:
        with database.comparison_connection() as connection:
            connection.execute('DELETE FROM annotation_sets WHERE dataset_id=%s', (dataset,))
            connection.execute('DELETE FROM image_aliases WHERE dataset_id=%s', (dataset,))
            connection.execute('DELETE FROM images WHERE content_sha256=ANY(%s)', (images,))
            connection.execute('DELETE FROM blobs WHERE content_sha256=ANY(%s)', (images,))
            connection.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            connection.execute('DELETE FROM audit_log WHERE dataset_id=%s', (dataset,))
            connection.execute('DELETE FROM datasets WHERE dataset_id=%s', (dataset,))
        database._pool.close()
