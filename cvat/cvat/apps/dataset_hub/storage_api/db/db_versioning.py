"""Đóng gói version — freeze/manifest/members.

Đặt tên `db_versioning.py` (không phải `versioning.py`) để tránh đụng
`storage_api/versioning.py` đã tồn tại — module đó xử lý freeze ở tầng ứng
dụng cao hơn (gọi `database.insert_version()` v.v.), còn module này là tầng
data-access thuần.
"""

from collections.abc import Iterator
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from storage_api.db.annotations import ACTIVE_ANNOTATION_SET_CONDITION, USABLE_ANNOTATION_SET_CONDITION, EFFECTIVE_ANNOTATION_SET_CONDITION
from storage_api.errors import ConflictError, NotFoundError
from storage_api.models import VersionSelector, VersionReviewRequest, PendingVersionReview, PendingVersionReviews


def sequence_watermark(pool: ConnectionPool) -> int:
    with pool.connection() as connection:
        row = connection.execute(
            "SELECT coalesce(max(seq), 0) FROM blobs WHERE kind = 'image'"
        ).fetchone()
    return int(row[0]) if row is not None else 0


def review_version(
    pool: ConnectionPool, dataset_id: UUID, dataset_version: str,
    actor_id: UUID, actor_name: str, request: VersionReviewRequest,
) -> None:
    with pool.connection() as connection:
        previous = connection.execute(
            "SELECT release_status, encode(content_digest, 'hex') FROM dataset_versions "
            "WHERE dataset_id = %s AND dataset_version = %s FOR UPDATE",
            (dataset_id, dataset_version),
        ).fetchone()
        if previous is None:
            raise NotFoundError(f"version not found: dataset_id={dataset_id}, version={dataset_version!r}")
        if previous[0] != request.expected_status or previous[0] == request.status:
            raise ConflictError("version review status changed; refresh the version before reviewing again")
        connection.execute(
            "UPDATE dataset_versions SET release_status = %s, reviewed_by = %s, "
            "reviewed_at = clock_timestamp(), review_note = %s "
            "WHERE dataset_id = %s AND dataset_version = %s",
            (request.status, actor_name, request.note.strip(), dataset_id, dataset_version),
        )
        connection.execute(
            "INSERT INTO audit_log (actor_id, action, dataset_id, detail) VALUES (%s, %s, %s, %s)",
            (actor_id, "version.reviewed", dataset_id, Jsonb({
                "dataset_version": dataset_version, "content_digest": previous[1],
                "before": previous[0], "after": request.status, "note": request.note.strip(),
            })),
        )


def _member_statement(
    selector: VersionSelector, watermark: int
) -> tuple[str, list[object]]:
    conditions = ["b.kind = 'image'", "b.status = 'active'", "b.seq <= %s"]
    parameters: list[object] = [watermark]
    if selector.cvat_reviewed_only:
        conditions.append("""EXISTS (
            SELECT 1 FROM cvat_job_sync js JOIN cvat_tasks ct USING(task_id)
            WHERE ct.dataset_id = %s AND b.content_sha256 = ANY(js.assets)
            GROUP BY ct.dataset_id HAVING bool_and(js.approved)
        )""")
        parameters.append(selector.dataset_id)
    if selector.mime is not None:
        conditions.append("b.mime = %s")
        parameters.append(selector.mime)
    if selector.min_width is not None:
        conditions.append("i.width >= %s")
        parameters.append(selector.min_width)
    if selector.min_height is not None:
        conditions.append("i.height >= %s")
        parameters.append(selector.min_height)
    alias_conditions = [
        "a.content_sha256 = b.content_sha256",
        "a.dataset_id = %s",
        "a.superseded_by IS NULL AND a.discarded_at IS NULL",
    ]
    parameters.append(selector.dataset_id)
    if selector.source_system is not None:
        alias_conditions.append("a.source_system = %s")
        parameters.append(selector.source_system)
    conditions.append(
        "EXISTS (SELECT 1 FROM image_aliases a WHERE "
        + " AND ".join(alias_conditions)
        + ")"
    )
    # Annotation set ACTIVE (chưa bị supersede) phủ ảnh này — pin TẤT CẢ,
    # không chỉ set đã approved: version phải ghi đúng sự thật ("nhãn nào
    # đang gắn"), không tự ý lọc bớt. Nếu selector giới hạn dataset_id thì
    # chỉ tính annotation set của đúng dataset đó; nếu selector rộng hơn
    # (không giới hạn dataset), gộp annotation set active của MỌI dataset
    # chứa ảnh — thà thừa còn hơn bỏ sót khi không biết chọn dataset nào.
    # select_parameters phải đứng TRƯỚC parameters trong list cuối: %s được
    # psycopg gán theo thứ tự XUẤT HIỆN TRONG CHUỖI SQL, không theo thứ tự
    # .append() — subquery này nằm trong SELECT, tức là trước WHERE
    # {conditions} về mặt text, nên tham số của nó cũng phải đứng trước.
    select_parameters: list[object] = [selector.dataset_id, selector.dataset_id]
    reviewed_annotations = ""
    annotation_condition = "s.review_status IN ('accepted', 'pending') AND " + ACTIVE_ANNOTATION_SET_CONDITION.format(alias="s")
    if selector.cvat_reviewed_only:
        annotation_condition = USABLE_ANNOTATION_SET_CONDITION.format(alias="s")
        reviewed_annotations = """AND EXISTS (SELECT 1 FROM cvat_job_sync js
            JOIN annotation_sets anchor ON anchor.annotation_set_id=js.annotation_set_id
            WHERE js.approved AND anchor.dataset_id=s.dataset_id AND (
                s.annotation_set_id=anchor.annotation_set_id OR
                s.metadata->>'cvat_bundle_id'=anchor.metadata->>'cvat_bundle_id'))"""
    # original_split: đọc từ image_aliases.attrs->>'split' của alias ACTIVE
    # thuộc ĐÚNG dataset đang freeze — chỉ có ý nghĩa khi selector giới hạn
    # một dataset_id cụ thể (không cố tính split "gộp" khi freeze cắt qua
    # nhiều dataset, vì hai dataset có thể gán ảnh chung hash vào hai split
    # khác nhau, không có giá trị duy nhất đúng). build_members() dùng cột
    # này để GIỮ split gốc của nguồn (vd train-*/test-* của HuggingFace
    # Parquet, xem parquet_split.py) thay vì random-hash khi có; NULL thì
    # vẫn random-hash như hành vi cũ (assign_split trong manifest.py).
    original_split_select = """
                       (
                           SELECT a.attrs->>'split'
                           FROM image_aliases a
                           WHERE a.content_sha256 = b.content_sha256
                             AND a.dataset_id = %s
                             AND a.superseded_by IS NULL AND a.discarded_at IS NULL
                           LIMIT 1
                       ) AS original_split"""
    statement = f"""
        SELECT b.seq, b.content_sha256,
               coalesce(
                   (
                       SELECT array_agg(DISTINCT sa.annotation_set_id)
                       FROM annotation_set_assets sa
                       JOIN annotation_sets s
                         ON s.annotation_set_id = sa.annotation_set_id
                       WHERE sa.content_sha256 = b.content_sha256
                         AND {annotation_condition}
                         AND s.dataset_id = %s
                         AND {EFFECTIVE_ANNOTATION_SET_CONDITION.format(alias='s', asset='b.content_sha256')}
                         {reviewed_annotations}
                   ),
                   ARRAY[]::uuid[]
               ) AS annotation_set_ids,
               {original_split_select}
        FROM blobs b
        JOIN display_images i ON i.content_sha256 = b.content_sha256
        WHERE {' AND '.join(conditions)}
        ORDER BY b.seq
    """
    return statement, select_parameters + parameters


def stream_members(
    pool: ConnectionPool, selector: VersionSelector, watermark: int, chunk_size: int
) -> Iterator[list[tuple[int, bytes, list[UUID], str | None]]]:
    """Cursor phía server: manifest 10M dòng không được nạp hết vào RAM.

    Phần tử thứ 4 (original_split) chỉ khác None khi selector.dataset_id
    được set VÀ alias active của ảnh đó trong dataset có attrs["split"] —
    xem _member_statement."""
    statement, parameters = _member_statement(selector, watermark)
    with pool.connection() as connection:
        with connection.cursor(name="dataset_members") as cursor:
            cursor.itersize = chunk_size
            cursor.execute(statement, parameters)
            while True:
                rows = cursor.fetchmany(chunk_size)
                if not rows:
                    return
                yield [
                    (int(row[0]), bytes(row[1]), list(row[2] or []), row[3])
                    for row in rows
                ]


def stream_members_for_annotation_set(
    pool: ConnectionPool,
    selector: VersionSelector,
    watermark: int,
    annotation_set_id: UUID,
    chunk_size: int,
) -> Iterator[list[tuple[int, bytes, list[UUID], str | None]]]:
    """Stream dataset members while pinning exactly one prelabel revision."""
    conditions = ["b.kind = 'image'", "b.status = 'active'", "b.seq <= %s"]
    where_parameters: list[object] = [watermark]
    if selector.cvat_reviewed_only:
        conditions.append("""EXISTS (
            SELECT 1 FROM cvat_job_sync js JOIN cvat_tasks ct USING(task_id)
            WHERE ct.dataset_id = %s AND b.content_sha256 = ANY(js.assets)
            GROUP BY ct.dataset_id HAVING bool_and(js.approved)
        )""")
        where_parameters.append(selector.dataset_id)
    if selector.mime is not None:
        conditions.append("b.mime = %s")
        where_parameters.append(selector.mime)
    if selector.min_width is not None:
        conditions.append("i.width >= %s")
        where_parameters.append(selector.min_width)
    if selector.min_height is not None:
        conditions.append("i.height >= %s")
        where_parameters.append(selector.min_height)

    alias_conditions = [
        "a.content_sha256 = b.content_sha256",
        "a.dataset_id = %s",
        "a.superseded_by IS NULL AND a.discarded_at IS NULL",
    ]
    where_parameters.append(selector.dataset_id)
    if selector.source_system is not None:
        alias_conditions.append("a.source_system = %s")
        where_parameters.append(selector.source_system)
    conditions.append(
        "EXISTS (SELECT 1 FROM image_aliases a WHERE "
        + " AND ".join(alias_conditions)
        + ")"
    )

    statement = f"""
        SELECT b.seq, b.content_sha256,
               coalesce(
                   (
                       SELECT array_agg(sa.annotation_set_id)
                       FROM annotation_set_assets sa
                       WHERE sa.content_sha256 = b.content_sha256
                         AND sa.annotation_set_id = %s
                   ),
                   ARRAY[]::uuid[]
               ) AS annotation_set_ids,
               (
                   SELECT a.attrs->>'split'
                   FROM image_aliases a
                   WHERE a.content_sha256 = b.content_sha256
                     AND a.dataset_id = %s
                     AND a.superseded_by IS NULL AND a.discarded_at IS NULL
                   LIMIT 1
               ) AS original_split
        FROM blobs b
        JOIN display_images i ON i.content_sha256 = b.content_sha256
        WHERE {' AND '.join(conditions)}
        ORDER BY b.seq
    """
    parameters: list[object] = [annotation_set_id, selector.dataset_id, *where_parameters]
    with pool.connection() as connection:
        with connection.cursor(name="prelabel_release_members") as cursor:
            cursor.itersize = chunk_size
            cursor.execute(statement, parameters)
            while True:
                rows = cursor.fetchmany(chunk_size)
                if not rows:
                    return
                yield [
                    (int(row[0]), bytes(row[1]), list(row[2] or []), row[3])
                    for row in rows
                ]


def insert_version(
    pool: ConnectionPool,
    dataset_name: str,
    dataset_version: str,
    manifest_uri: str,
    members_uri: str,
    manifest_sha256: bytes,
    content_digest: bytes,
    member_count: int,
    seq_watermark: int,
    split_counts: dict[str, int],
    selector: dict[str, Any],
    created_by: str,
    dataset_id: UUID,
    members_snapshot_id: int,
    snapshot_tag: str,
    pending_annotation_sets: int,
) -> None:
    with pool.connection() as connection:
        row = connection.execute(
            """
            INSERT INTO dataset_versions (
                dataset_name, dataset_version, manifest_uri, members_uri,
                manifest_sha256, content_digest, member_count, seq_watermark,
                split_counts, selector, frozen, created_by, dataset_id,
                members_snapshot_id, snapshot_tag, pending_annotation_sets
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE, %s, %s, %s, %s, %s)
            ON CONFLICT DO NOTHING
            RETURNING dataset_name
            """,
            (
                dataset_name,
                dataset_version,
                manifest_uri,
                members_uri,
                manifest_sha256,
                content_digest,
                member_count,
                seq_watermark,
                Jsonb(split_counts),
                Jsonb(selector),
                created_by,
                dataset_id,
                members_snapshot_id,
                snapshot_tag,
                pending_annotation_sets,
            ),
        ).fetchone()
        if row is not None:
            connection.execute("UPDATE datasets SET working_base_version=%s WHERE dataset_id=%s", (dataset_version, dataset_id))
    if row is None:
        raise ConflictError(
            "dataset version is already frozen: "
            f"dataset_name={dataset_name!r}, dataset_version={dataset_version!r}"
        )


def version(pool: ConnectionPool, dataset_name: str, dataset_version: str) -> dict[str, Any] | None:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                """
                SELECT dataset_name, dataset_version, manifest_uri, members_uri,
                       encode(manifest_sha256, 'hex') AS manifest_sha256,
                       encode(content_digest, 'hex') AS content_digest,
                       member_count, seq_watermark, split_counts, selector,
                       frozen, created_by, created_at, dataset_id,
                       members_snapshot_id, snapshot_tag, release_status, reviewed_by, reviewed_at, review_note, pending_annotation_sets
                FROM dataset_versions
                WHERE dataset_name = %s AND dataset_version = %s
                """,
                (dataset_name, dataset_version),
            ).fetchone()
    return row


def version_by_dataset(
    pool: ConnectionPool, dataset_id: UUID, dataset_version: str
) -> dict[str, Any] | None:
    """Tra một version theo (dataset_id, dataset_version) thay vì theo tên.

    Vì sao cần đường này bên cạnh version(): khoá chính của bảng là
    (dataset_name, dataset_version), nhưng `dataset_name` là TEXT tự do và
    slug hợp lệ được phép chứa dấu "/" (vd `vtsai/road-signs`). Một path param
    mang "%2F" bị Starlette giải mã rồi tách thành hai segment, nên mọi route
    dạng /v1/versions/{name}/{version}/... không bao giờ khớp với những
    dataset đó — trả 404 của framework chứ không phải 404 của mình. Khoá theo
    UUID không có ký tự nào phá path.

    ORDER BY created_at DESC + LIMIT 1: (dataset_id, dataset_version) không
    được DB cưỡng chế là duy nhất (khoá chính là cặp kia), nên về lý thuyết
    hai dataset_name khác nhau có thể cùng trỏ về một dataset_id với cùng
    chuỗi version. Chọn bản mới nhất thay vì ném lỗi — dữ liệu hiển thị đúng
    một bản còn hơn cả trang lỗi.
    """
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT dataset_name, dataset_version, manifest_uri, members_uri,
                       encode(manifest_sha256, 'hex') AS manifest_sha256,
                       encode(content_digest, 'hex') AS content_digest,
                       member_count, seq_watermark, split_counts, selector,
                       frozen, created_by, created_at, dataset_id,
                       members_snapshot_id, snapshot_tag, release_status, reviewed_by, reviewed_at, review_note, pending_annotation_sets
                FROM dataset_versions
                WHERE dataset_id = %s AND dataset_version = %s
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (dataset_id, dataset_version),
            ).fetchone()


def versions_by_dataset(pool: ConnectionPool, dataset_id: UUID) -> list[dict[str, Any]]:
    """Tra theo UUID chứ không theo tên: slug kiểu `vtsai/road-signs` chứa
    dấu `/`, và một path param có `%2F` bị Starlette tách thành hai segment
    nên rơi nhầm vào route `/v1/versions/{name}/{version}`."""
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT dataset_name, dataset_version, manifest_uri, members_uri,
                       encode(manifest_sha256, 'hex') AS manifest_sha256,
                       encode(content_digest, 'hex') AS content_digest,
                       member_count, seq_watermark, split_counts, selector,
                       frozen, created_by, created_at, dataset_id,
                       members_snapshot_id, snapshot_tag, release_status, reviewed_by, reviewed_at, review_note, pending_annotation_sets
                FROM dataset_versions
                WHERE dataset_id = %s
                ORDER BY created_at DESC
                """,
                (dataset_id,),
            ).fetchall()


def versions(pool: ConnectionPool, dataset_name: str) -> list[dict[str, Any]]:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT dataset_name, dataset_version, manifest_uri, members_uri,
                       encode(manifest_sha256, 'hex') AS manifest_sha256,
                       encode(content_digest, 'hex') AS content_digest,
                       member_count, seq_watermark, split_counts, selector,
                       frozen, created_by, created_at, dataset_id,
                       members_snapshot_id, snapshot_tag, release_status, reviewed_by, reviewed_at, review_note, pending_annotation_sets
                FROM dataset_versions
                WHERE dataset_name = %s
                ORDER BY created_at DESC
                """,
                (dataset_name,),
            ).fetchall()


def pending_version_reviews(pool: ConnectionPool, offset: int, limit: int) -> PendingVersionReviews:
    """Return the shared admin queue, excluding datasets in the trash."""
    with pool.connection() as connection:
        with connection.transaction():
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            total = connection.execute(
                "SELECT count(*) FROM dataset_versions v JOIN datasets d USING (dataset_id) "
                "WHERE v.release_status = 'pending' AND d.deleted_at IS NULL"
            ).fetchone()[0]
            with connection.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    "SELECT v.dataset_id, d.pretty_name AS dataset_name, v.dataset_version, "
                    "v.created_by, v.created_at, v.member_count "
                    "FROM dataset_versions v JOIN datasets d USING (dataset_id) "
                    "WHERE v.release_status = 'pending' AND d.deleted_at IS NULL "
                    "ORDER BY v.created_at DESC, v.dataset_id, v.dataset_version LIMIT %s OFFSET %s",
                    (limit, offset),
                )
                items = [PendingVersionReview.model_validate(row) for row in cursor.fetchall()]
    return PendingVersionReviews(total=total, items=items)
