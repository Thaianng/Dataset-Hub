"""Annotation sets."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import cast
from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import JsonValue

from storage_api.cursor import (
    AnnotationCursor,
    decode_annotation_cursor,
    encode_annotation_cursor,
)
from storage_api.errors import ConflictError, NotFoundError
from storage_api.models import AnnotationCommitRequest, AnnotationSetSearchRequest
from storage_api.normalization_models import AnnotationArtifact

# "Active" = không có annotation_set nào khác trỏ `supersedes` về nó. Dùng
# lặp lại ở _member_statement() (db_versioning.py), search_annotation_sets()
# và active_sibling_annotation_set() bên dưới — rút thành 1 hằng số để sửa 1
# chỗ không quên chỗ kia, thay vì viết SQL fragment này độc lập nhiều nơi.
def active_annotation_set_condition(eligibility: str) -> str:
    """Apply eligibility to successors and treat the batches of a Prelabel run as one revision."""
    return (
        "{alias}.discarded_at IS NULL AND ({alias}.metadata->>'cvat_retired_snapshot' IS DISTINCT FROM 'true') AND " + eligibility.format(alias="{alias}") + " AND "
        "NOT EXISTS (SELECT 1 FROM annotation_sets newer "
        "WHERE newer.supersedes = {alias}.annotation_set_id AND newer.discarded_at IS NULL AND (newer.metadata->>'cvat_retired_snapshot' IS DISTINCT FROM 'true') AND "
        + eligibility.format(alias="newer") + ") "
        "AND ({alias}.source_system <> 'idp-prelabel' OR NOT EXISTS ("
        "SELECT 1 FROM annotation_sets newer_prelabel "
        "WHERE newer_prelabel.dataset_id = {alias}.dataset_id "
        "AND newer_prelabel.task = {alias}.task "
        "AND newer_prelabel.annotation_format = {alias}.annotation_format "
        "AND newer_prelabel.source_system = {alias}.source_system "
        "AND newer_prelabel.discarded_at IS NULL "
        "AND " + eligibility.format(alias="newer_prelabel") + " "
        "AND COALESCE(newer_prelabel.metadata->>'prelabel_run_id', newer_prelabel.annotation_set_id::text) "
        "IS DISTINCT FROM COALESCE({alias}.metadata->>'prelabel_run_id', {alias}.annotation_set_id::text) "
        "AND newer_prelabel.created_at > {alias}.created_at)) "
        "AND ({alias}.source_system <> 'cvat' OR NOT ({alias}.metadata ? 'cvat_job_id') OR NOT EXISTS ("
        "SELECT 1 FROM annotation_sets newer_cvat "
        "WHERE newer_cvat.dataset_id = {alias}.dataset_id "
        "AND newer_cvat.task = {alias}.task "
        "AND newer_cvat.source_system = 'cvat' AND newer_cvat.discarded_at IS NULL AND (newer_cvat.metadata->>'cvat_retired_snapshot' IS DISTINCT FROM 'true') "
        "AND " + eligibility.format(alias="newer_cvat") + " "
        "AND newer_cvat.metadata->'cvat_job_id' = {alias}.metadata->'cvat_job_id' "
        "AND (newer_cvat.created_at, newer_cvat.annotation_set_id) > "
        "({alias}.created_at, {alias}.annotation_set_id)))"
    )


def effective_annotation_set_condition(active_condition: str) -> str:
    """Prefer the latest eligible CVAT checkpoint per image and task.

    Candidates come from the image's own label sets (= ANY(ARRAY(...)), a primary-key lookup), never
    from the whole dataset and task: with a join the planner, misjudging the 33k checkpoints of
    label-30k as two rows, read every checkpoint of the dataset for each image (2.7x slower overall).
    """
    return (
        "({alias}.metadata->>'label_scope' = 'document' OR NOT EXISTS (SELECT 1 FROM annotation_sets authority "
        "WHERE authority.annotation_set_id = ANY(ARRAY(SELECT authority_asset.annotation_set_id "
        "FROM annotation_set_assets authority_asset WHERE authority_asset.content_sha256 = {asset})) "
        "AND authority.dataset_id = {alias}.dataset_id AND authority.task = {alias}.task "
        "AND authority.source_system = 'cvat' "
        "AND " + active_condition.format(alias="authority") +
        " AND ({alias}.source_system <> 'cvat' OR "
        "(authority.created_at, authority.annotation_set_id) > ({alias}.created_at, {alias}.annotation_set_id))))"
    )


ACTIVE_ANNOTATION_SET_CONDITION = active_annotation_set_condition("TRUE")
EFFECTIVE_ANNOTATION_SET_CONDITION = effective_annotation_set_condition(ACTIVE_ANNOTATION_SET_CONDITION)
USABLE_ANNOTATION_SET_CONDITION = "{alias}.review_status = 'accepted' AND " + ACTIVE_ANNOTATION_SET_CONDITION
# Drafts remain available to workspace rebuilds and history, but never replace accepted version content.
RELEASE_ANNOTATION_SET_CONDITION = active_annotation_set_condition(
    "({alias}.source_system <> 'cvat' OR {alias}.review_status = 'accepted')"
)
EFFECTIVE_RELEASE_ANNOTATION_SET_CONDITION = effective_annotation_set_condition(RELEASE_ANNOTATION_SET_CONDITION)


@dataclass(frozen=True)
class AnnotationSetRow:
    annotation_set_id: UUID
    dataset_id: UUID
    content_sha256: str
    task: str
    annotation_format: str
    media_type: str
    source_system: str
    original_name: str
    original_path: str | None
    landing_key: str
    created_by: str
    metadata: dict[str, JsonValue]
    supersedes: UUID | None
    review_status: str
    reviewed_by: str | None
    reviewed_at: datetime | None
    asset_reference_count: int
    assets: list[str]
    created_at: datetime
    s3_bucket: str
    s3_key: str
    size_bytes: int


@dataclass(frozen=True)
class AnnotationSetPage:
    items: list[AnnotationSetRow]
    next_cursor: str | None


def annotation_set_from_row(row: Mapping[str, object]) -> AnnotationSetRow:
    return AnnotationSetRow(
        annotation_set_id=cast(UUID, row["annotation_set_id"]),
        dataset_id=cast(UUID, row["dataset_id"]),
        content_sha256=str(row["content_sha256"]),
        task=str(row["task"]),
        annotation_format=str(row["annotation_format"]),
        media_type=str(row["media_type"]),
        source_system=str(row["source_system"]),
        original_name=str(row["original_name"]),
        original_path=None if row["original_path"] is None else str(row["original_path"]),
        landing_key=str(row["landing_key"]),
        created_by=str(row["created_by"]),
        metadata=cast(dict[str, JsonValue], row["metadata"]),
        supersedes=cast(UUID | None, row["supersedes"]),
        review_status=str(row["review_status"]),
        reviewed_by=None if row["reviewed_by"] is None else str(row["reviewed_by"]),
        reviewed_at=cast(datetime | None, row["reviewed_at"]),
        asset_reference_count=int(cast(int, row["asset_reference_count"])),
        assets=[str(value) for value in cast(list[object], row["assets"])],
        created_at=cast(datetime, row["created_at"]),
        s3_bucket=str(row["s3_bucket"]),
        s3_key=str(row["s3_key"]),
        size_bytes=int(cast(int, row["size_bytes"])),
    )


def active_sibling_annotation_set(
    pool: ConnectionPool, dataset_id: UUID, task: str, original_name: str
) -> UUID | None:
    """1 annotation_set ĐANG ACTIVE (chưa bị supersede) cùng dataset_id +
    task + original_name, nếu có — dùng để tự động suy ra `supersedes`
    khi client nộp nhãn trùng tên mà không tự khai. Cùng điều kiện
    "active" đã dùng ở dataset_readiness/_member_statement (NOT EXISTS
    annotation_sets newer trỏ supersedes về nó).
    """
    with pool.connection() as connection:
        row = connection.execute(
            f"""
            SELECT s.annotation_set_id
            FROM annotation_sets s
            WHERE s.dataset_id = %s AND s.task = %s AND (s.original_name = %s
                OR s.metadata->'hub_normalization'->>'source_name' = %s)
              AND {USABLE_ANNOTATION_SET_CONDITION.format(alias="s")}
            ORDER BY s.created_at DESC
            LIMIT 1
            """,
            (dataset_id, task, original_name, original_name),
        ).fetchone()
    return None if row is None else cast(UUID, row[0])


def active_coco_annotation_set_locations(
    pool: ConnectionPool, dataset_id: UUID, task: str
) -> list[tuple[str, str]]:
    """Return every accepted active COCO artifact for a dataset task."""
    with pool.connection() as connection:
        rows = connection.execute(
            f"""
            SELECT b.s3_bucket, b.s3_key
            FROM annotation_sets s
            JOIN blobs b ON b.content_sha256 = s.content_sha256
            WHERE s.dataset_id = %s AND s.task = %s AND s.annotation_format = 'coco'
              AND {USABLE_ANNOTATION_SET_CONDITION.format(alias="s")}
            ORDER BY s.created_at, s.annotation_set_id
            """,
            (dataset_id, task),
        ).fetchall()
    return [(str(row[0]), str(row[1])) for row in rows]


def working_annotation_files(
    pool: ConnectionPool, dataset_id: UUID, tasks: list[str]
) -> list[tuple[str, str, str, str, str, int]]:
    """Every distinct file behind the dataset's working labels: (task, format, bucket, key, sha256, size)."""
    with pool.connection() as connection:
        return connection.execute(
            f"""
            SELECT DISTINCT s.task, s.annotation_format, b.s3_bucket, b.s3_key,
                   encode(b.content_sha256, 'hex'), b.size_bytes
            FROM annotation_sets s
            JOIN blobs b ON b.content_sha256 = s.content_sha256
            WHERE s.dataset_id = %s AND s.task = ANY(%s) AND s.review_status IN ('accepted', 'pending')
              AND {ACTIVE_ANNOTATION_SET_CONDITION.format(alias="s")}
            """,
            (dataset_id, tasks),
        ).fetchall()


def annotation_set(pool: ConnectionPool, annotation_set_id: UUID) -> AnnotationSetRow | None:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                """
                SELECT s.annotation_set_id, s.dataset_id,
                       encode(s.content_sha256, 'hex') AS content_sha256,
                       s.task, s.annotation_format, s.media_type, s.source_system,
                       s.original_name, s.original_path, s.landing_key,
                       s.created_by, s.metadata, s.supersedes,
                       s.review_status, s.reviewed_by, s.reviewed_at,
                       s.asset_reference_count, s.created_at,
                       b.s3_bucket, b.s3_key, b.size_bytes,
                       coalesce(
                           (SELECT array_agg(encode(a.content_sha256, 'hex')
                                             ORDER BY a.asset_index)
                            FROM annotation_set_assets a
                            WHERE a.annotation_set_id = s.annotation_set_id),
                           ARRAY[]::text[]
                       ) AS assets
                FROM annotation_sets s
                JOIN blobs b ON b.content_sha256 = s.content_sha256
                WHERE s.annotation_set_id = %s AND b.kind = 'annotation'
                """,
                (annotation_set_id,),
            ).fetchone()
    if row is None:
        return None
    return annotation_set_from_row(row)


def annotation_set_metadata(
    pool: ConnectionPool, annotation_set_id: UUID
) -> AnnotationSetRow | None:
    """Load one annotation descriptor without its potentially huge asset list."""
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                """
                SELECT s.annotation_set_id, s.dataset_id,
                       encode(s.content_sha256, 'hex') AS content_sha256,
                       s.task, s.annotation_format, s.media_type, s.source_system,
                       s.original_name, s.original_path, s.landing_key,
                       s.created_by, s.metadata, s.supersedes,
                       s.review_status, s.reviewed_by, s.reviewed_at,
                       s.asset_reference_count, s.created_at,
                       b.s3_bucket, b.s3_key, b.size_bytes,
                       ARRAY[]::text[] AS assets
                FROM annotation_sets s
                JOIN blobs b ON b.content_sha256 = s.content_sha256
                WHERE s.annotation_set_id = %s AND b.kind = 'annotation'
                """,
                (annotation_set_id,),
            ).fetchone()
    if row is None:
        return None
    return annotation_set_from_row(row)


def annotation_sets_snapshot(
    pool: ConnectionPool, annotation_set_ids: list[UUID]
) -> dict[str, dict[str, JsonValue]]:
    """Build compact immutable metadata stored in a frozen manifest.

    Per-asset membership already lives in the Iceberg ``annotation_set_ids``
    column. Repeating every hash here makes a million-image manifest hundreds
    of megabytes without adding information needed to read the snapshot.
    """
    if not annotation_set_ids:
        return {}
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(
                """
                SELECT s.annotation_set_id, s.dataset_id,
                       encode(s.content_sha256, 'hex') AS content_sha256,
                       s.task, s.annotation_format, s.media_type, s.source_system,
                       s.original_name, s.original_path, s.landing_key,
                       s.created_by, s.created_at, s.metadata, s.supersedes,
                       s.review_status, s.reviewed_by, s.reviewed_at,
                       s.asset_reference_count, b.s3_bucket, b.s3_key, b.size_bytes
                FROM annotation_sets s
                JOIN blobs b ON b.content_sha256 = s.content_sha256
                WHERE s.annotation_set_id = ANY(%s) AND b.kind = 'annotation'
                """,
                (annotation_set_ids,),
            ).fetchall()
    return {
        str(row["annotation_set_id"]): {
            "dataset_id": str(row["dataset_id"]),
            "content_sha256": row["content_sha256"],
            "task": row["task"],
            "annotation_format": row["annotation_format"],
            "media_type": row["media_type"],
            "source_system": row["source_system"],
            "created_by": row["created_by"],
            "created_at": row["created_at"].isoformat(),
            "asset_reference_count": row["asset_reference_count"],
            "original_name": row["original_name"],
            "original_path": row["original_path"],
            "landing_key": row["landing_key"],
            "metadata": row["metadata"],
            "supersedes": None if row["supersedes"] is None else str(row["supersedes"]),
            "review_status": row["review_status"],
            "reviewed_by": row["reviewed_by"],
            "reviewed_at": None if row["reviewed_at"] is None else row["reviewed_at"].isoformat(),
            "s3_bucket": row["s3_bucket"],
            "s3_key": row["s3_key"],
            "size_bytes": row["size_bytes"],
        }
        for row in rows
    }


def search_annotation_sets(
    pool: ConnectionPool,
    request: AnnotationSetSearchRequest,
) -> AnnotationSetPage:
    conditions = ["s.dataset_id = %s", "b.status = 'active'", "NOT (s.metadata @> '{\"cvat_pending_snapshot\":true}'::jsonb)"]
    parameters: list[object] = [request.dataset_id]
    if request.task is not None:
        conditions.append("s.task = %s")
        parameters.append(request.task)
    if request.annotation_format is not None:
        conditions.append("s.annotation_format = %s")
        parameters.append(request.annotation_format)
    if request.source_system is not None:
        conditions.append("s.source_system = %s")
        parameters.append(request.source_system)
    if request.asset_sha256 is not None:
        conditions.append(
            "EXISTS (SELECT 1 FROM annotation_set_assets linked "
            "WHERE linked.annotation_set_id = s.annotation_set_id "
            "AND linked.content_sha256 = %s)"
        )
        parameters.append(bytes.fromhex(request.asset_sha256))
    if request.metadata_contains is not None:
        conditions.append("s.metadata @> %s")
        parameters.append(Jsonb(request.metadata_contains))
    if request.active_only:
        conditions.append(ACTIVE_ANNOTATION_SET_CONDITION.format(alias="s"))
    if request.effective_only:
        conditions.append(ACTIVE_ANNOTATION_SET_CONDITION.format(alias="s"))
        conditions.append("s.review_status IN ('accepted','pending')")
        conditions.append("EXISTS (SELECT 1 FROM annotation_set_assets member WHERE member.annotation_set_id=s.annotation_set_id AND "
            + EFFECTIVE_ANNOTATION_SET_CONDITION.format(alias="s",asset="member.content_sha256")
            + " AND EXISTS (SELECT 1 FROM image_aliases a WHERE a.dataset_id=s.dataset_id AND a.content_sha256=member.content_sha256 AND a.discarded_at IS NULL AND a.superseded_by IS NULL))")
    if request.cursor is not None:
        cursor = decode_annotation_cursor(request.cursor)
        conditions.append("(s.created_at, s.annotation_set_id) < (%s, %s)")
        parameters.extend([cursor.created_at, cursor.annotation_set_id])
    parameters.append(request.limit + 1)
    statement = f"""
        SELECT s.annotation_set_id, s.dataset_id,
               encode(s.content_sha256, 'hex') AS content_sha256,
               s.task, s.annotation_format, s.media_type, s.source_system,
               s.original_name, s.original_path, s.landing_key,
               s.created_by, s.metadata, s.supersedes,
               s.review_status, s.reviewed_by, s.reviewed_at,
               s.asset_reference_count, s.created_at,
               b.s3_bucket, b.s3_key, b.size_bytes,
               ARRAY[]::text[] AS assets
        FROM annotation_sets s
        JOIN blobs b ON b.content_sha256 = s.content_sha256
        WHERE {' AND '.join(conditions)} AND b.kind = 'annotation'
        ORDER BY s.created_at DESC, s.annotation_set_id DESC
        LIMIT %s
    """
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(statement, parameters).fetchall()
    items = [annotation_set_from_row(row) for row in rows[: request.limit]]
    next_cursor = None
    if len(rows) > request.limit and items:
        last = items[-1]
        next_cursor = encode_annotation_cursor(
            AnnotationCursor(
                created_at=last.created_at,
                annotation_set_id=last.annotation_set_id,
            )
        )
    return AnnotationSetPage(items=items, next_cursor=next_cursor)


def active_annotation_asset_count(
    pool: ConnectionPool,
    dataset_id: UUID,
    task: str,
    annotation_format: str,
) -> int:
    with pool.connection() as connection:
        row = connection.execute(
            f"""
            SELECT count(DISTINCT linked.content_sha256)
            FROM annotation_sets s
            JOIN annotation_set_assets linked
              ON linked.annotation_set_id = s.annotation_set_id
            JOIN blobs b ON b.content_sha256 = linked.content_sha256
            WHERE s.dataset_id = %s
              AND s.task = %s
              AND s.annotation_format = %s
              AND b.status = 'active'
              AND {USABLE_ANNOTATION_SET_CONDITION.format(alias="s")}
              AND EXISTS (
                  SELECT 1
                  FROM image_aliases alias
                  WHERE alias.dataset_id = s.dataset_id
                    AND alias.content_sha256 = linked.content_sha256
                    AND alias.superseded_by IS NULL AND alias.discarded_at IS NULL
              )
            """,
            (dataset_id, task, annotation_format),
        ).fetchone()
    return int(row[0]) if row is not None else 0


def commit_annotation_set(
    pool: ConnectionPool, request: AnnotationCommitRequest, content_sha256: bytes,
    s3_bucket: str, s3_key: str, size_bytes: int, assets: list[bytes], review_status: str,
) -> None:
    commit_annotation_artifacts(pool,[AnnotationArtifact(request,content_sha256,s3_bucket,s3_key,size_bytes,assets,review_status)])


def commit_annotation_artifacts(pool: ConnectionPool, artifacts: list[AnnotationArtifact]) -> None:
    try:
        with pool.connection() as connection, connection.transaction():
            for artifact in artifacts:
                register_annotation(connection,artifact)
    except UniqueViolation as error:
        raise ConflictError(f"Annotation registration conflict: ids={[str(item.request.annotation_set_id) for item in artifacts]}, constraint={error.diag.constraint_name}") from error


def register_annotation(connection: Connection, artifact: AnnotationArtifact) -> None:
    request = artifact.request
    content_sha256 = artifact.content_sha256
    s3_bucket,s3_key,size_bytes = artifact.s3_bucket,artifact.s3_key,artifact.size_bytes
    assets,review_status = artifact.assets,artifact.review_status
    if request.supersedes is not None:
        previous = connection.execute(
            """
            SELECT dataset_id, task
            FROM annotation_sets
            WHERE annotation_set_id = %s
            """,
            (request.supersedes,),
        ).fetchone()
        if previous is None:
            raise NotFoundError(
                "superseded annotation set does not exist: "
                f"annotation_set_id={str(request.supersedes)!r}"
            )
        if previous[0] != request.dataset_id or str(previous[1]) != request.task:
            raise ConflictError(
                "superseded annotation set must belong to the same dataset and task: "
                f"supersedes={str(request.supersedes)!r}, "
                f"dataset_id={str(request.dataset_id)!r}, task={request.task!r}"
            )

    connection.execute(
        """
        INSERT INTO blobs (
            content_sha256, kind, s3_bucket, s3_key,
            size_bytes, mime, status, ingest_date
        ) VALUES (%s, 'annotation', %s, %s, %s, %s,
                  'active', CURRENT_DATE)
        ON CONFLICT (content_sha256) DO NOTHING
        """,
        (content_sha256, s3_bucket, s3_key, size_bytes, request.media_type),
    )
    kind_row = connection.execute(
        "SELECT kind FROM blobs WHERE content_sha256 = %s",
        (content_sha256,),
    ).fetchone()
    if kind_row is None or str(kind_row[0]) != "annotation":
        raise ConflictError(
            "annotation bytes collide with a blob registered under another kind: "
            f"content_sha256={content_sha256.hex()!r}"
        )

    connection.execute(
        """
        INSERT INTO annotation_sets (
            annotation_set_id, dataset_id, content_sha256,
            task, schema_version, annotation_format, media_type,
            source_system, original_name,
            original_path, landing_key, created_by, metadata,
            supersedes, review_status, record_count, asset_reference_count, discarded_at
        ) VALUES (%s, %s, %s, %s, NULL, %s, %s, %s, %s,
                  %s, %s, %s, %s, %s, %s, 0, %s, CASE WHEN %s THEN now() ELSE NULL END)
        """,
        (
            request.annotation_set_id,
            request.dataset_id,
            content_sha256,
            request.task,
            request.annotation_format,
            request.media_type,
            request.source_system,
            request.original_name,
            request.original_path,
            request.landing_key,
            request.created_by,
            Jsonb(request.metadata),
            request.supersedes,
            review_status,
            len(assets),
            (request.source_system == "cvat" and request.metadata.get("cvat_staged_snapshot") is True)
            or request.metadata.get("kie_schema_staged") is True
            or (request.source_system == "idp-prelabel" and request.metadata.get("prelabel_staged") is True),
        ),
    )
    if assets:
        with connection.cursor() as cursor:
            with cursor.copy(
                """
                COPY annotation_set_assets (
                    annotation_set_id, asset_index, content_sha256
                ) FROM STDIN
                """
            ) as copy:
                for asset_index, content_hash in enumerate(assets):
                    copy.write_row((request.annotation_set_id, asset_index, content_hash))

    normalization = request.metadata.get("hub_normalization")
    if isinstance(normalization, dict):
        source_id = UUID(str(normalization["source_annotation_set_id"]))
        connection.execute("""
            UPDATE annotation_sets target SET reviewed_by=source.reviewed_by,reviewed_at=source.reviewed_at
            FROM annotation_sets source
            WHERE source.annotation_set_id=%s AND target.annotation_set_id=%s
        """, (source_id,request.annotation_set_id))
        connection.execute("UPDATE cvat_job_sync SET annotation_set_id=%s WHERE annotation_set_id=%s",
            (request.annotation_set_id,source_id))
        connection.execute("UPDATE cvat_tasks SET last_annotation_set_id=%s WHERE last_annotation_set_id=%s",
            (request.annotation_set_id,source_id))


def review_annotation_set(
    pool: ConnectionPool,
    annotation_set_id: UUID,
    decision: str,
    reviewed_by: str,
) -> AnnotationSetRow | None:
    with pool.connection() as connection:
        row = connection.execute(
            """
            UPDATE annotation_sets
            SET review_status = %s,
                reviewed_by = %s,
                reviewed_at = clock_timestamp()
            WHERE annotation_set_id = %s
            RETURNING annotation_set_id
            """,
            (decision, reviewed_by, annotation_set_id),
        ).fetchone()
    if row is None:
        return None
    return annotation_set_metadata(pool, annotation_set_id)
