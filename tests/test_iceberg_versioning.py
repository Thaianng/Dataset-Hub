"""Snapshot-backed dataset state on a local Iceberg catalog."""

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pyarrow as pa
import pytest
from pyiceberg.catalog.sql import SqlCatalog

from storage_api.errors import MembersTooLargeError
from storage_api.iceberg import (
    DATASET_STATE_ARROW_SCHEMA,
    DATASET_STATE_TABLE,
    TABLE_PROPERTIES,
    IcebergConnector,
    dataset_state_uri,
    sqlalchemy_url,
)
from storage_api.manifest import build_manifest
from storage_api.models import SplitRatio
from storage_api.db.search import SearchRow
from storage_api.routers.versions import _annotation_set_from_snapshot
from storage_api.version_content import effective_annotation_set_ids, version_annotation_stats
from storage_api.versioning import ALIAS_LOOKUP_CHUNK_SIZE, build_dataset_state

DATASET_ID = "00000000-0000-0000-0000-000000000001"
OTHER_DATASET_ID = "00000000-0000-0000-0000-000000000002"


def content_hash(index: int) -> bytes:
    return hashlib.sha256(f"image-{index}".encode()).digest()


def dataset_state(
    dataset_id: str,
    count: int,
    annotation_set_id: str,
    split: str,
) -> pa.Table:
    rows = [
        {
            "dataset_id": dataset_id,
            "seq": index,
            "content_sha256": content_hash(index),
            "split": split,
            "annotation_set_ids": [annotation_set_id],
            "alias_id": f"00000000-0000-0000-0000-{index:012d}",
            "source_system": "test",
            "original_name": f"image-{index}.png",
            "original_path": None,
            "s3_bucket": "test-bucket",
            "s3_key": f"images/{index}.png",
            "mime": "image/png",
            "size_bytes": index,
            "width": 32,
            "height": 32,
            "phash64": index,
            "attrs_json": "{}",
            "ingested_at": "2026-08-21T00:00:00+00:00",
        }
        for index in range(1, count + 1)
    ]
    return pa.Table.from_pylist(rows, schema=DATASET_STATE_ARROW_SCHEMA)


@pytest.fixture
def connector(tmp_path: Path) -> IcebergConnector:
    catalog = SqlCatalog(
        "test",
        uri=f"sqlite:///{tmp_path}/catalog.db",
        warehouse=f"file://{tmp_path}/warehouse",
    )
    instance = IcebergConnector(catalog)
    instance.ensure_table()
    return instance


def test_snapshot_time_travel_and_restore(connector: IcebergConnector) -> None:
    first_annotation = "00000000-0000-0000-0000-000000000063"
    second_annotation = "00000000-0000-0000-0000-000000000105"
    first_snapshot = connector.write_dataset_state(
        DATASET_ID, dataset_state(DATASET_ID, 63, first_annotation, "train")
    )
    connector.tag_dataset_snapshot(first_snapshot, "dataset-test-v1")
    second_snapshot = connector.write_dataset_state(
        DATASET_ID, dataset_state(DATASET_ID, 105, second_annotation, "train")
    )

    first = connector.read_dataset_state(DATASET_ID, first_snapshot, 1_000)
    second = connector.read_dataset_state(DATASET_ID, second_snapshot, 1_000)
    assert first.num_rows == 63
    assert second.num_rows == 105
    assert {tuple(value) for value in first["annotation_set_ids"].to_pylist()} == {
        (first_annotation,)
    }
    assert {tuple(value) for value in second["annotation_set_ids"].to_pylist()} == {
        (second_annotation,)
    }

    restored_snapshot = connector.write_dataset_state(DATASET_ID, first)
    restored = connector.read_dataset_state(DATASET_ID, restored_snapshot, 1_000)
    assert restored["content_sha256"].to_pylist() == first["content_sha256"].to_pylist()
    assert connector.dataset_state_table().snapshot_by_name("dataset-test-v1") is not None


def test_dataset_partitions_are_isolated(connector: IcebergConnector) -> None:
    annotation = "00000000-0000-0000-0000-000000000001"
    first_snapshot = connector.write_dataset_state(
        DATASET_ID, dataset_state(DATASET_ID, 8, annotation, "train")
    )
    second_snapshot = connector.write_dataset_state(
        OTHER_DATASET_ID, dataset_state(OTHER_DATASET_ID, 3, annotation, "test")
    )
    assert connector.read_dataset_state(DATASET_ID, first_snapshot, 100).num_rows == 8
    assert connector.read_dataset_state(DATASET_ID, second_snapshot, 100).num_rows == 8
    assert connector.read_dataset_state(OTHER_DATASET_ID, second_snapshot, 100).num_rows == 3


def test_snapshot_pagination_and_split_filter(connector: IcebergConnector) -> None:
    annotation = "00000000-0000-0000-0000-000000000001"
    train = dataset_state(DATASET_ID, 6, annotation, "train")
    test = dataset_state(DATASET_ID, 4, annotation, "test").set_column(
        1,
        DATASET_STATE_ARROW_SCHEMA.field("seq"),
        pa.array([7, 8, 9, 10], pa.int64()),
    )
    snapshot = connector.write_dataset_state(DATASET_ID, pa.concat_tables([train, test]))

    first_page = connector.read_dataset_state_page(DATASET_ID, snapshot, None, 3, "train")
    second_page = connector.read_dataset_state_page(DATASET_ID, snapshot, 3, 3, "train")
    test_page = connector.read_dataset_state_page(DATASET_ID, snapshot, None, 10, "test")
    assert first_page["seq"].to_pylist() == [1, 2, 3, 4]
    assert second_page["seq"].to_pylist() == [4, 5, 6]
    assert test_page["seq"].to_pylist() == [7, 8, 9, 10]


def test_full_read_enforces_memory_limit(connector: IcebergConnector) -> None:
    annotation = "00000000-0000-0000-0000-000000000001"
    snapshot = connector.write_dataset_state(
        DATASET_ID, dataset_state(DATASET_ID, 5, annotation, "train")
    )
    with pytest.raises(MembersTooLargeError, match="members=5, limit=4"):
        connector.read_dataset_state(DATASET_ID, snapshot, 4)


def test_unknown_snapshot_fails_explicitly(connector: IcebergConnector) -> None:
    with pytest.raises(ValueError, match="snapshot does not exist"):
        connector.read_dataset_state(DATASET_ID, 123, 100)


def test_table_bootstrap_is_idempotent(connector: IcebergConnector) -> None:
    connector.ensure_table()
    connector.check()
    table = connector.dataset_state_table()
    assert ".".join(table.name()) == DATASET_STATE_TABLE
    for key, value in TABLE_PROPERTIES.items():
        assert table.properties[key] == value


def test_sqlalchemy_url_uses_psycopg3() -> None:
    assert sqlalchemy_url("postgresql://user:pass@db/name") == (
        "postgresql+psycopg://user:pass@db/name"
    )


def test_manifest_digests_remain_stable() -> None:
    rows = [
        (index, content_hash(index), [], None)
        for index in range(1, 5)
    ]
    arguments = {
        "dataset_name": "test",
        "dataset_version": "v1",
        "created_by": "test",
        "selector": {"dataset_id": DATASET_ID},
        "split": SplitRatio(),
        "seq_watermark": 4,
        "members_uri": dataset_state_uri(DATASET_ID),
        "annotation_set_lookup": lambda ids: {},
    }
    first = build_manifest([rows], **arguments)
    second = build_manifest([rows], **arguments)
    assert first.content_digest == second.content_digest
    assert first.manifest_sha256 == second.manifest_sha256
    assert first.members_table.column_names == [
        "seq",
        "content_sha256",
        "split",
        "annotation_set_ids",
    ]


def test_dataset_state_loads_aliases_in_bounded_batches() -> None:
    dataset_id = UUID(DATASET_ID)
    member_count = ALIAS_LOOKUP_CHUNK_SIZE + 1
    hashes = [content_hash(index) for index in range(member_count)]
    members = pa.Table.from_pydict(
        {
            "seq": list(range(member_count)),
            "content_sha256": hashes,
            "split": ["train"] * member_count,
            "annotation_set_ids": [[] for _ in range(member_count)],
        }
    )

    class Database:
        def __init__(self) -> None:
            self.batch_sizes: list[int] = []

        def aliases_by_content(
            self, requested_dataset_id: UUID, content_hashes: list[bytes]
        ) -> list[SearchRow]:
            assert requested_dataset_id == dataset_id
            self.batch_sizes.append(len(content_hashes))
            return [
                SearchRow(
                    alias_id=UUID(int=index + 1),
                    dataset_id=dataset_id,
                    content_sha256=content_hash.hex(),
                    source_system="test",
                    original_name=f"image-{index}.png",
                    original_path=None,
                    s3_bucket="test-bucket",
                    s3_key=f"images/{index}.png",
                    mime="image/png",
                    size_bytes=100,
                    width=32,
                    height=32,
                    phash64=index,
                    attrs={},
                    ingested_at=datetime(2026, 9, 3, tzinfo=UTC),
                )
                for index, content_hash in enumerate(content_hashes)
            ]

    database = Database()
    state = build_dataset_state(database, dataset_id, members)  # type: ignore[arg-type]

    assert state.num_rows == member_count
    assert database.batch_sizes == [ALIAS_LOOKUP_CHUNK_SIZE, 1]


def test_compact_snapshot_descriptor_does_not_require_assets() -> None:
    annotation_set_id = UUID("00000000-0000-0000-0000-000000000010")
    row = _annotation_set_from_snapshot(
        annotation_set_id,
        {
            "dataset_id": DATASET_ID,
            "content_sha256": content_hash(1).hex(),
            "task": "object-detection",
            "annotation_format": "coco",
            "media_type": "application/json",
            "source_system": "labelstudio",
            "original_name": "labels.json",
            "landing_key": "landing/labels.json",
            "created_by": "test",
            "created_at": "2026-09-03T00:00:00+00:00",
            "asset_reference_count": 1_000_000,
            "s3_bucket": "test-bucket",
            "s3_key": "annotations/labels.json",
            "size_bytes": 100,
        },
    )

    assert row.assets == []
    assert row.asset_reference_count == 1_000_000


def test_effective_prelabel_uses_latest_set() -> None:
    old_id = "00000000-0000-0000-0000-000000000001"
    new_id = "00000000-0000-0000-0000-000000000002"
    snapshot = {
        old_id: {
            "task": "object-detection",
            "annotation_format": "coco",
            "source_system": "idp-prelabel",
            "created_at": "2026-08-21T01:00:00+00:00",
        },
        new_id: {
            "task": "object-detection",
            "annotation_format": "coco",
            "source_system": "idp-prelabel",
            "created_at": "2026-08-21T02:00:00+00:00",
        },
    }
    assert effective_annotation_set_ids(snapshot) == {new_id}
    table = dataset_state(DATASET_ID, 3, new_id, "train")
    assert version_annotation_stats(table, {new_id}) == (3, 1)


def test_concurrent_dataset_commits_keep_both_partitions(connector: IcebergConnector) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    start = Barrier(2)
    annotation_id = "00000000-0000-0000-0000-000000000063"

    def write(dataset_id: str) -> tuple[str, int]:
        state = dataset_state(dataset_id, 50, annotation_id, "train")
        start.wait(timeout=10)
        snapshot_id = connector.write_dataset_state(dataset_id, state)
        connector.tag_dataset_snapshot(snapshot_id, f"concurrent-{dataset_id}")
        return dataset_id, snapshot_id

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(write, [DATASET_ID, OTHER_DATASET_ID]))
    latest = connector.dataset_state_table().current_snapshot()
    assert latest is not None
    for dataset_id, snapshot_id in results:
        assert connector.read_dataset_state(dataset_id, snapshot_id, 100).num_rows == 50
        assert connector.read_dataset_state(dataset_id, latest.snapshot_id, 100).num_rows == 50
