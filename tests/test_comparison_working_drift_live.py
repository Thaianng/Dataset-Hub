"""A working index that falls behind while it builds is still published; a restore discards it.

A dataset being labelled moves its revision every few seconds, so a large build always ends
behind it. Failing such builds left label-30k with no coverage at all and rebuilt it forever.
"""

import os
from uuid import uuid4

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from threading import Event

import pytest

from storage_api.comparison_builder import build_index, working_key
from storage_api.database import DatabaseConnector
from storage_api.db.comparisons import get_index
from storage_api.deps import StorageContext
from storage_api.iceberg import IcebergConnector, sql_catalog
from storage_api.s3 import S3Connector
from storage_api.settings import load_settings


@pytest.fixture
def storage():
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
    yield StorageContext(settings, database, s3, iceberg)
    database._pool.close()


@pytest.fixture
def dataset(storage):
    dataset = uuid4()
    with storage.database.comparison_connection() as connection:
        owner = connection.execute("SELECT user_id FROM users WHERE is_admin LIMIT 1").fetchone()
        images = connection.execute("SELECT content_sha256 FROM images LIMIT 3").fetchall()
        if owner is None or len(images) < 3:
            pytest.skip("hubtest needs an admin and three images")
        connection.execute("INSERT INTO datasets(dataset_id,slug,pretty_name,owner_id) VALUES(%s,%s,'Working drift',%s)",
            (dataset, "working-drift-" + dataset.hex, owner[0]))
        for number, (image,) in enumerate(images):
            connection.execute("""INSERT INTO image_aliases(alias_id,content_sha256,dataset_id,source_system,
                original_name,original_path,landing_key,batch_id,attrs,ingest_date)
                VALUES(%s,%s,%s,'test',%s,%s,%s,'working-drift','{}',CURRENT_DATE)""",
                (uuid4(), image, dataset, f"{number}.png", f"{number}.png", f"working-drift/{dataset.hex}/{number}"))
    yield dataset
    with storage.database.comparison_connection() as connection:
        connection.execute("DELETE FROM comparison_indexes WHERE dataset_id=%s", (dataset,))
        connection.execute("DELETE FROM image_aliases WHERE dataset_id=%s", (dataset,))
        connection.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
        connection.execute("DELETE FROM audit_log WHERE dataset_id=%s", (dataset,))
        connection.execute("DELETE FROM datasets WHERE dataset_id=%s", (dataset,))


def queued_behind(storage, dataset, key: str):
    """Insert as failed so the running worker never picks it; build_index does not look at state."""
    with storage.database.comparison_connection() as connection:
        connection.execute("INSERT INTO comparison_indexes(index_key,dataset_id,kind,revision,total,state) "
            "VALUES (%s,%s,'working',0,3,'failed')", (key, dataset))
    return get_index(storage.database, key)


def test_a_build_that_fell_behind_the_revision_is_published(storage, dataset):
    current, revision = working_key(storage, dataset)
    stale = current.rsplit(":", 1)[0] + f":{revision - 1}"
    build_index(storage, queued_behind(storage, dataset, stale), Event())
    index = get_index(storage.database, stale)
    assert (index.state, index.processed) == ("ready", 3)
    with storage.database.comparison_connection() as connection:
        assert connection.execute("SELECT task_coverage IS NOT NULL FROM comparison_indexes WHERE index_key=%s", (stale,)).fetchone()[0]


def test_a_build_from_an_earlier_generation_is_discarded(storage, dataset):
    current, _ = working_key(storage, dataset)
    prefix, generation, revision = current.rsplit(":", 2)
    replaced = f"{prefix}:{int(generation) - 1}:{revision}"
    with pytest.raises(ValueError, match="restored or replaced"):
        build_index(storage, queued_behind(storage, dataset, replaced), Event())
