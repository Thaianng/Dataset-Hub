"""Freeze and restore self-contained dataset versions with Iceberg snapshots.

PostgreSQL stores version metadata and the Iceberg snapshot pointer. Image
identity, split, annotation-set IDs, alias metadata, and S3 object location are
materialized in the dataset state table. A version row is inserted only after
the state commit, snapshot tag, and S3 manifest all exist.
"""

import hashlib
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pyarrow as pa

from storage_api.database import DatabaseConnector
from storage_api.errors import ConflictError
from storage_api.iceberg import (
    DATASET_STATE_ARROW_SCHEMA,
    MAX_MEMBERS_IN_MEMORY,
    IcebergConnector,
    dataset_state_uri,
)
from storage_api.manifest import build_manifest
from storage_api.models import (
    FreezeVersionRequest,
    RestoreVersionRequest,
    VersionResponse,
)
from storage_api.s3 import S3Connector, safe_segment
from storage_api.version_content import read_manifest

MEMBER_CHUNK_SIZE = 50_000
ALIAS_LOOKUP_CHUNK_SIZE = 10_000


def version_prefix(curated_root: str, dataset_name: str, dataset_version: str) -> str:
    return (
        f"{curated_root}warehouse/{safe_segment(dataset_name)}/{safe_segment(dataset_version)}"
    )


def snapshot_tag(dataset_id: UUID, dataset_version: str) -> str:
    version_digest = hashlib.sha256(dataset_version.encode("utf-8")).hexdigest()[:16]
    return f"dataset_{dataset_id.hex}_{version_digest}"


def build_dataset_state(
    database: DatabaseConnector,
    dataset_id: UUID,
    members: pa.Table,
) -> pa.Table:
    state_batches: list[pa.RecordBatch] = []
    member_columns = ["seq", "content_sha256", "split", "annotation_set_ids"]
    for member_batch in members.select(member_columns).to_batches(
        max_chunksize=ALIAS_LOOKUP_CHUNK_SIZE
    ):
        member_rows = member_batch.to_pylist()
        content_hashes = [bytes(row["content_sha256"]) for row in member_rows]
        aliases = database.aliases_by_content(dataset_id, content_hashes)
        alias_by_hash = {alias.content_sha256: alias for alias in aliases}
        missing = [
            value.hex()
            for value in content_hashes
            if value.hex() not in alias_by_hash
        ]
        if missing:
            raise RuntimeError(
                "cannot freeze a self-contained dataset state because aliases are missing: "
                f"dataset_id={dataset_id}, missing_count={len(missing)}, sample={missing[:5]}"
            )

        state_rows: list[dict[str, object]] = []
        for row in member_rows:
            content_hash = bytes(row["content_sha256"])
            alias = alias_by_hash[content_hash.hex()]
            state_rows.append(
                {
                    "dataset_id": str(dataset_id),
                    "seq": int(row["seq"]),
                    "content_sha256": content_hash,
                    "split": row["split"],
                    "annotation_set_ids": list(row["annotation_set_ids"]),
                    "alias_id": str(alias.alias_id),
                    "source_system": alias.source_system,
                    "original_name": alias.original_name,
                    "original_path": alias.original_path,
                    "s3_bucket": alias.s3_bucket,
                    "s3_key": alias.s3_key,
                    "mime": alias.mime,
                    "size_bytes": alias.size_bytes,
                    "width": alias.width,
                    "height": alias.height,
                    "phash64": alias.phash64,
                    "attrs_json": json.dumps(alias.attrs, sort_keys=True),
                    "ingested_at": alias.ingested_at.isoformat(),
                }
            )
        state_batches.extend(
            pa.Table.from_pylist(
                state_rows, schema=DATASET_STATE_ARROW_SCHEMA
            ).to_batches()
        )
    return pa.Table.from_batches(state_batches, schema=DATASET_STATE_ARROW_SCHEMA)


def freeze_version(
    s3: S3Connector,
    database: DatabaseConnector,
    iceberg: IcebergConnector,
    request: FreezeVersionRequest,
) -> VersionResponse:
    """Chốt một version bất biến: quét member theo selector tại một watermark
    cố định, ghi manifest + dataset state vào Iceberg, rồi ghi dòng
    `dataset_versions`.

    Ảnh không mang split gốc được chia theo `request.split` bằng hash nội dung
    (xem manifest.py::resolve_split) — người gọi POST /v1/versions đã tự khai
    tỷ lệ nên chia là đúng ý định.

    KHÔNG gọi hàm này ngoài route đã bọc hàng rào: version phải đi qua
    dataset-version lock + checkpoint Label Studio + kiểm prelabel đang chạy,
    xem tests/test_version_creation_is_guarded.py."""
    if request.selector.dataset_id != request.dataset_id:
        raise ValueError(
            "version selector must target the same dataset as the version: "
            f"dataset_id={request.dataset_id}, selector_dataset_id={request.selector.dataset_id}"
        )
    if database.version(request.dataset_name, request.dataset_version) is not None:
        raise ConflictError(
            "dataset version is already frozen: "
            f"dataset_name={request.dataset_name!r}, "
            f"dataset_version={request.dataset_version!r}"
        )

    # Watermark chốt trước khi quét: ảnh ingest trong lúc đóng gói không lọt vào
    # version này, nên chạy lại cùng selector + watermark cho ra đúng tập cũ.
    watermark = database.sequence_watermark()
    prefix = version_prefix(s3.curated_root, request.dataset_name, request.dataset_version)
    manifest_key = f"{prefix}/manifest.json"
    members_uri = dataset_state_uri(str(request.dataset_id))
    selector: dict[str, Any] = request.selector.model_dump(mode="json", exclude_none=True)

    artifacts = build_manifest(
        database.stream_members(request.selector, watermark, MEMBER_CHUNK_SIZE),
        dataset_name=request.dataset_name,
        dataset_version=request.dataset_version,
        created_by=request.created_by,
        selector=selector,
        split=request.split,
        seq_watermark=watermark,
        members_uri=members_uri,
        annotation_set_lookup=lambda ids: database.annotation_sets_snapshot(list(ids)),
    )

    state = build_dataset_state(database, request.dataset_id, artifacts.members_table)
    manifest_document = artifacts.manifest_document
    manifest_sha256 = artifacts.manifest_sha256
    content_digest = artifacts.content_digest
    member_count = artifacts.member_count
    split_counts = artifacts.split_counts
    del artifacts
    pa.default_memory_pool().release_unused()
    members_snapshot_id = iceberg.write_dataset_state(str(request.dataset_id), state)
    del state
    pa.default_memory_pool().release_unused()
    tag = snapshot_tag(request.dataset_id, request.dataset_version)
    iceberg.tag_dataset_snapshot(members_snapshot_id, tag)
    manifest = json.loads(manifest_document)
    manifest["members_snapshot_id"] = members_snapshot_id
    manifest["snapshot_tag"] = tag
    manifest["created_at"] = datetime.now(UTC).isoformat()
    manifest_uri = s3.put_curated(
        manifest_key,
        json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8"),
        "application/json",
    )
    # Ghi PostgreSQL sau cùng: dòng này xuất hiện là version đã có đủ dữ liệu
    # trên object store, không bao giờ ngược lại.
    database.insert_version(
        dataset_name=request.dataset_name,
        dataset_version=request.dataset_version,
        manifest_uri=manifest_uri,
        members_uri=members_uri,
        manifest_sha256=manifest_sha256,
        content_digest=content_digest,
        member_count=member_count,
        seq_watermark=watermark,
        split_counts=split_counts,
        selector=selector,
        created_by=request.created_by,
        dataset_id=request.dataset_id,
        members_snapshot_id=members_snapshot_id,
        snapshot_tag=tag,
    )
    row = database.version(request.dataset_name, request.dataset_version)
    if row is None:
        raise RuntimeError(
            "dataset version disappeared right after insert: "
            f"dataset_name={request.dataset_name!r}, "
            f"dataset_version={request.dataset_version!r}"
        )
    return describe_version(row)


def restore_version(
    s3: S3Connector,
    database: DatabaseConnector,
    iceberg: IcebergConnector,
    source: dict[str, Any],
    request: RestoreVersionRequest,
) -> VersionResponse:
    dataset_id = source.get("dataset_id")
    source_snapshot_id = source.get("members_snapshot_id")
    if not isinstance(dataset_id, UUID) or not isinstance(source_snapshot_id, int):
        raise ValueError(
            "only versions backed by an Iceberg dataset snapshot can be restored: "
            f"dataset_version={source.get('dataset_version')!r}"
        )
    dataset_name = str(source["dataset_name"])
    if database.version(dataset_name, request.dataset_version) is not None:
        raise ConflictError(
            "dataset version is already frozen: "
            f"dataset_name={dataset_name!r}, dataset_version={request.dataset_version!r}"
        )

    source_state = iceberg.read_dataset_state(
        str(dataset_id), source_snapshot_id, MAX_MEMBERS_IN_MEMORY
    )
    restored_snapshot_id = iceberg.write_dataset_state(str(dataset_id), source_state)
    tag = snapshot_tag(dataset_id, request.dataset_version)
    iceberg.tag_dataset_snapshot(restored_snapshot_id, tag)

    restored_manifest = read_manifest(s3, str(source["manifest_uri"]))
    restored_manifest.update(
        {
            "dataset_version": request.dataset_version,
            "created_by": request.created_by,
            "created_at": datetime.now(UTC).isoformat(),
            "members_uri": dataset_state_uri(str(dataset_id)),
            "members_snapshot_id": restored_snapshot_id,
            "snapshot_tag": tag,
            "restored_from": {
                "dataset_version": str(source["dataset_version"]),
                "members_snapshot_id": source_snapshot_id,
            },
        }
    )
    prefix = version_prefix(s3.curated_root, dataset_name, request.dataset_version)
    manifest_uri = s3.put_curated(
        f"{prefix}/manifest.json",
        json.dumps(restored_manifest, indent=2, sort_keys=True).encode("utf-8"),
        "application/json",
    )
    database.insert_version(
        dataset_name=dataset_name,
        dataset_version=request.dataset_version,
        manifest_uri=manifest_uri,
        members_uri=dataset_state_uri(str(dataset_id)),
        manifest_sha256=bytes.fromhex(str(source["manifest_sha256"])),
        content_digest=bytes.fromhex(str(source["content_digest"])),
        member_count=int(source["member_count"]),
        seq_watermark=int(source["seq_watermark"]),
        split_counts=dict(source["split_counts"]),
        selector=dict(source["selector"]),
        created_by=request.created_by,
        dataset_id=dataset_id,
        members_snapshot_id=restored_snapshot_id,
        snapshot_tag=tag,
    )
    restored = database.version(dataset_name, request.dataset_version)
    if restored is None:
        raise RuntimeError(
            "restored dataset version disappeared right after insert: "
            f"dataset_name={dataset_name!r}, dataset_version={request.dataset_version!r}"
        )
    return describe_version(restored)


def describe_version(row: dict[str, Any]) -> VersionResponse:
    """`members_url` cố ý để None kể từ khi member nằm trong Iceberg.

    Trước đây nó là presigned GET tới đúng một file members.parquet. Một
    version giờ là một partition trải trên nhiều data file nên không ký được
    một URL duy nhất cho nó. Đường đọc member là
    /v1/versions/{name}/{version}/members (phân trang) — frontend đã khai
    `members_url: string | null` từ trước nên không có gì phải đổi ở đó.
    """
    snapshot_id = row["members_snapshot_id"]
    response_row = {
        **row,
        "members_snapshot_id": str(snapshot_id),
    }
    return VersionResponse(**response_row, members_url=None)
