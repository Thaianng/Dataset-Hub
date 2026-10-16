"""Ánh xạ project Label Studio -> dataset, và hàng đợi sync.

Xem schema.sql section 8f và storage_api/routers/labelstudio_bridge.py cho lý
do các bảng này tồn tại. Hai nhóm chức năng:

1. **Phân mảnh (shard)**: một dataset lớn được cắt thành nhiều project, mỗi
   project giữ tối đa N ảnh. `unassigned_dataset_image_hashes()` +
   `assign_project_assets()` đảm bảo provision chạy lại chỉ đẩy ảnh MỚI, không
   đẩy trùng ảnh đã giao cho project khác.
2. **Dirty state**: the webhook only updates `sync_requested_at`. Dataset
   version creation is the sole checkpoint that commits dirty projects.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

CHECKPOINT_LOCK_NAMESPACE = "dataset-version-checkpoint"

# Template chứ không phải chuỗi cố định: câu list JOIN thêm bảng khác nên cột
# phải mang alias, còn câu tra 1 dòng thì không có gì để mơ hồ. Viết hai danh
# sách cột song song là hai chỗ để quên sửa một chỗ.
PROJECT_COLUMNS = """
    {p}project_id, {p}dataset_id, {p}task, {p}created_by, {p}shard_index,
    {p}title, {p}webhook_id, {p}created_at, {p}last_synced_at,
    {p}sync_requested_at, {p}last_annotation_set_id,
    {p}last_error
"""


def try_acquire_checkpoint_lock(pool: ConnectionPool, dataset_id: UUID) -> Any | None:
    connection = pool.getconn()
    row = connection.execute(
        "SELECT pg_try_advisory_lock(hashtext(%s), hashtext(%s))",
        (CHECKPOINT_LOCK_NAMESPACE, str(dataset_id)),
    ).fetchone()
    connection.commit()
    if row and row[0]:
        return connection
    pool.putconn(connection)
    return None


def release_checkpoint_lock(
    pool: ConnectionPool, connection: Any, dataset_id: UUID
) -> None:
    connection.execute(
        "SELECT pg_advisory_unlock(hashtext(%s), hashtext(%s))",
        (CHECKPOINT_LOCK_NAMESPACE, str(dataset_id)),
    )
    connection.commit()
    pool.putconn(connection)


# ── Project rows ────────────────────────────────────────────────────────────
def create_labelstudio_project(
    pool: ConnectionPool,
    project_id: int,
    dataset_id: UUID,
    task: str,
    created_by: str,
    shard_index: int,
    title: str,
) -> None:
    with pool.connection() as connection:
        connection.execute(
            """
            INSERT INTO labelstudio_projects
                (project_id, dataset_id, task, created_by, shard_index, title)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (project_id, dataset_id, task, created_by, shard_index, title),
        )


def labelstudio_project(pool: ConnectionPool, project_id: int) -> dict[str, Any] | None:
    """Load ownership, task, and checkpoint state in one database round-trip."""
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            f"SELECT {PROJECT_COLUMNS.format(p='')} FROM labelstudio_projects WHERE project_id = %s",
            (project_id,),
        ).fetchone()


def labelstudio_project_dataset_id(pool: ConnectionPool, project_id: int) -> UUID | None:
    with pool.connection() as connection:
        row = connection.execute(
            "SELECT dataset_id FROM labelstudio_projects WHERE project_id = %s",
            (project_id,),
        ).fetchone()
    return None if row is None else UUID(str(row[0]))


def list_labelstudio_projects(
    pool: ConnectionPool, dataset_id: UUID, task: str | None = None
) -> list[dict[str, Any]]:
    """Mọi phần của một dataset, kèm số ảnh đã giao và số thứ tự version của
    annotation set mới nhất.

    `annotation_version` đếm độ dài chuỗi `supersedes` (v1 là lần chốt đầu
    tiên của CHÍNH phần này) — mỗi phần có chuỗi riêng vì `original_name` khác
    nhau, đúng ý "mỗi project update đánh một version nhỏ". Đếm bằng recursive
    CTE thay vì lưu sẵn cột số thứ tự: chuỗi supersedes là nguồn sự thật duy
    nhất, thêm cột đếm là thêm chỗ để hai giá trị lệch nhau.
    """
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            f"""
                WITH RECURSIVE chain AS (
                    SELECT p.project_id, s.annotation_set_id, s.supersedes, 1 AS depth
                    FROM labelstudio_projects p
                    JOIN annotation_sets s
                      ON s.annotation_set_id = p.last_annotation_set_id
                    WHERE p.dataset_id = %(dataset_id)s
                    UNION ALL
                    SELECT c.project_id, s.annotation_set_id, s.supersedes, c.depth + 1
                    FROM chain c
                    JOIN annotation_sets s ON s.annotation_set_id = c.supersedes
                ),
                depths AS (
                    SELECT project_id, max(depth) AS annotation_version
                    FROM chain GROUP BY project_id
                )
                SELECT {PROJECT_COLUMNS.format(p='p.')},
                       (SELECT count(*) FROM labelstudio_project_assets a
                         WHERE a.project_id = p.project_id) AS asset_count,
                       d.annotation_version
                FROM labelstudio_projects p
                LEFT JOIN depths d ON d.project_id = p.project_id
                WHERE p.dataset_id = %(dataset_id)s
                  AND (%(task)s::text IS NULL OR p.task = %(task)s)
                ORDER BY p.task, p.shard_index
                """,
            {"dataset_id": dataset_id, "task": task},
        ).fetchall()


def set_project_webhook(pool: ConnectionPool, project_id: int, webhook_id: int) -> None:
    with pool.connection() as connection:
        connection.execute(
            "UPDATE labelstudio_projects SET webhook_id = %s WHERE project_id = %s",
            (webhook_id, project_id),
        )


def set_project_error(pool: ConnectionPool, project_id: int, error: str | None) -> None:
    """Persist a project integration error for an actionable UI message."""
    with pool.connection() as connection:
        connection.execute(
            "UPDATE labelstudio_projects SET last_error = %s WHERE project_id = %s",
            (error, project_id),
        )


def delete_labelstudio_project(pool: ConnectionPool, project_id: int) -> None:
    with pool.connection() as connection:
        connection.execute(
            "DELETE FROM labelstudio_projects WHERE project_id = %s", (project_id,)
        )


# ── Phân mảnh ───────────────────────────────────────────────────────────────
def open_shard(pool: ConnectionPool, dataset_id: UUID, task: str) -> dict[str, Any] | None:
    """Phần MỚI NHẤT còn chỗ trống, nếu có.

    Thêm ảnh vào dataset rồi provision lại thì đổ tiếp vào phần đang dở thay vì
    đẻ ra một phần mới 3 ảnh — không thì mỗi lần NiFi kéo về một mẻ nhỏ lại
    sinh thêm một project rời rạc cho annotator phải mở riêng.
    """
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            """
                SELECT p.project_id, p.shard_index,
                       (SELECT count(*) FROM labelstudio_project_assets a
                         WHERE a.project_id = p.project_id) AS asset_count
                FROM labelstudio_projects p
                WHERE p.dataset_id = %s AND p.task = %s
                ORDER BY p.shard_index DESC
                LIMIT 1
                """,
            (dataset_id, task),
        ).fetchone() or None


def next_shard_index(pool: ConnectionPool, dataset_id: UUID, task: str) -> int:
    with pool.connection() as connection:
        row = connection.execute(
            "SELECT coalesce(max(shard_index) + 1, 0) FROM labelstudio_projects "
            "WHERE dataset_id = %s AND task = %s",
            (dataset_id, task),
        ).fetchone()
    return int(row[0]) if row is not None else 0


def unassigned_dataset_image_hashes(
    pool: ConnectionPool, dataset_id: UUID, task: str, limit: int
) -> list[bytes]:
    """Ảnh đang active trong dataset mà CHƯA thuộc project nào của (dataset, task).

    Theo thứ tự nạp vào bộ (ingested_at, alias_id) để phần 1 là những ảnh vào
    trước — annotator mở phần 1 thấy đúng mẻ đầu tiên, không phải một tập ngẫu
    nhiên theo hash.
    """
    with pool.connection() as connection:
        rows = connection.execute(
            """
            SELECT a.content_sha256
            FROM image_aliases a
            JOIN blobs b ON b.content_sha256 = a.content_sha256
            WHERE a.dataset_id = %(dataset_id)s
              AND a.superseded_by IS NULL AND a.discarded_at IS NULL
              AND b.kind = 'image' AND b.status = 'active'
              AND NOT EXISTS (
                  SELECT 1
                  FROM labelstudio_project_assets pa
                  JOIN labelstudio_projects p ON p.project_id = pa.project_id
                  WHERE pa.content_sha256 = a.content_sha256
                    AND p.dataset_id = %(dataset_id)s
                    AND p.task = %(task)s
              )
            ORDER BY a.ingested_at, a.alias_id
            LIMIT %(limit)s
            """,
            {"dataset_id": dataset_id, "task": task, "limit": limit},
        ).fetchall()
    # DISTINCT không dùng được cùng ORDER BY trên cột không select; hai alias
    # active khác tên nhưng cùng nội dung là hợp lệ (cùng ảnh nộp hai tên) —
    # khử trùng ở Python, giữ nguyên thứ tự.
    seen: set[bytes] = set()
    result: list[bytes] = []
    for row in rows:
        value = bytes(row[0])
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def assign_project_assets(
    pool: ConnectionPool, project_id: int, content_hashes: list[bytes]
) -> None:
    if not content_hashes:
        return
    with pool.connection() as connection, connection.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO labelstudio_project_assets (project_id, content_sha256) "
            "VALUES (%s, %s) ON CONFLICT DO NOTHING",
            [(project_id, value) for value in content_hashes],
        )


def project_asset_hashes(pool: ConnectionPool, project_id: int) -> list[bytes]:
    with pool.connection() as connection:
        rows = connection.execute(
            "SELECT content_sha256 FROM labelstudio_project_assets WHERE project_id = %s",
            (project_id,),
        ).fetchall()
    return [bytes(row[0]) for row in rows]


def image_dimensions(
    pool: ConnectionPool, content_hashes: list[bytes]
) -> dict[str, tuple[int, int]]:
    """content_sha256 hex -> (width, height).

    Label Studio để `width`/`height` = null trong COCO export cho ảnh mà
    annotation không mang kích thước (đã gặp thật: annotation `result: []` sau
    khi annotator xoá hết box). build_hub đã đo sẵn kích thước lúc ingest nên
    điền lại được, thay vì lưu một file COCO có null.
    """
    if not content_hashes:
        return {}
    with pool.connection() as connection:
        rows = connection.execute(
            "SELECT encode(content_sha256, 'hex'), width, height FROM display_images "
            "WHERE content_sha256 = ANY(%s)",
            (content_hashes,),
        ).fetchall()
    return {str(row[0]): (int(row[1]), int(row[2])) for row in rows}


# ── Dirty checkpoint state ──────────────────────────────────────────────────
def request_sync(pool: ConnectionPool, project_id: int, moment: datetime) -> None:
    """Mark the latest draft change for the next dataset checkpoint."""
    with pool.connection() as connection:
        connection.execute(
            "UPDATE labelstudio_projects SET sync_requested_at = %s WHERE project_id = %s",
            (moment, project_id),
        )


def finish_sync(
    pool: ConnectionPool,
    project_id: int,
    claimed_request_at: datetime,
    moment: datetime,
    annotation_set_id: UUID | None,
    error: str | None,
) -> None:
    """Finish one shard checkpoint without clearing a newer webhook event."""
    with pool.connection() as connection:
        connection.execute(
            """
            UPDATE labelstudio_projects
            SET -- Advance only when the checkpoint committed a revision.
                last_synced_at = CASE WHEN %(set_id)s::uuid IS NOT NULL
                                      THEN %(moment)s ELSE last_synced_at END,
                last_annotation_set_id = coalesce(%(set_id)s, last_annotation_set_id),
                last_error = %(error)s,
                sync_requested_at = CASE WHEN sync_requested_at = %(claimed)s
                                         THEN NULL ELSE sync_requested_at END
            WHERE project_id = %(project_id)s
            """,
            {
                "project_id": project_id,
                "claimed": claimed_request_at,
                "moment": moment,
                "set_id": annotation_set_id,
                "error": error,
            },
        )
