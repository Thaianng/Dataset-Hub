"""Dataset CRUD + activity timeline.

`delete_dataset` và `dataset_activity` chạm bảng của nhiều domain khác
(annotation_sets, image_aliases, ingest_*, dataset_versions) bằng raw SQL
ngay trong module này thay vì gọi hàm ở db/annotations.py, db/ingest_batches.py
v.v. — có chủ đích, không phải sơ suất khi tách:
- `delete_dataset` cần TOÀN BỘ xoá nằm trong 1 transaction, đúng thứ tự FK
  (ingest_batch_items.alias_id không cascade, phải xoá trước image_aliases) —
  gọi nhiều hàm domain riêng (mỗi hàm tự mở connection) sẽ mất tính atomic.
- `dataset_activity` là 1 câu UNION ALL duy nhất qua 4 nguồn để ORDER BY/LIMIT/
  OFFSET đúng trên tập đã gộp — tách thành nhiều query rồi tự sort ở Python
  sẽ tốn hơn và dễ sai khi phân trang.
"""

from datetime import timedelta
from typing import Any, cast
from uuid import UUID

from pydantic import JsonValue
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from storage_api.errors import ConflictError, NotFoundError
from storage_api.models import (
    DatasetCreateRequest,
    DatasetSearchRequest,
    DatasetUpdateRequest,
)
from storage_api.synthetic import ensure_synthetic_metadata

# Mọi truy vấn đọc đều đi qua `dataset_readiness`, không đọc thẳng `datasets`:
# readiness là thứ người dùng lọc. Từ khi nó là bảng cập nhật bằng trigger
# (schema.sql mục 10) thì JOIN này chỉ là một lần tra khoá chính.
# owner_id không thuộc DatasetResponse (client chỉ thấy display_name qua
# "owner") nhưng vẫn SELECT ra — app.py::require_owner() cần nó để so sánh
# quyền, và DatasetResponse(**row) tự bỏ field lạ (model không set extra=
# "forbid") nên thêm cột ở đây không phá response contract.
_DATASET_COLUMNS = """
    d.dataset_id, d.slug, d.pretty_name, u.display_name AS owner, d.owner_id,
    d.status, d.visibility, d.gated, d.is_synthetic, d.media_kind, d.license, d.task_categories,
    d.languages, d.tags, d.annotations_creators, d.description,
    d.card_markdown, d.metadata, d.created_at, d.updated_at,
    d.deleted_at, d.delete_at,
    r.readiness, r.modalities, r.formats, r.size_bucket,
    r.n_assets, r.n_labeled_assets, r.n_unlabeled_assets,
    r.n_annotation_sets, r.n_frozen_versions
"""

# Thời gian ân hạn trước khi một dataset đã trash được PHÉP purge — không
# phải hẹn giờ tự xoá, chỉ là điều kiện routers/datasets.py::purge_dataset
# kiểm ở server trước khi cho xoá hẳn.
TRASH_GRACE = timedelta(days=7)


def create_dataset(pool: ConnectionPool, request: DatasetCreateRequest, owner_id: UUID) -> None:
    # owner_id đến từ current_user đã xác thực (app.py), KHÔNG phải client tự
    # khai — DatasetCreateRequest không còn field owner kể từ khi có auth.
    metadata = ensure_synthetic_metadata(request.metadata, request.pretty_name or request.slug) if request.is_synthetic else request.metadata
    try:
        with pool.connection() as connection:
            connection.execute(
                """
                INSERT INTO datasets (
                    dataset_id, slug, pretty_name, owner_id, status, visibility,
                    gated, is_synthetic, media_kind, license, task_categories, languages, tags,
                    annotations_creators, description, card_markdown, metadata
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    request.dataset_id,
                    request.slug,
                    request.pretty_name,
                    owner_id,
                    request.status,
                    request.visibility,
                    request.gated,
                    request.is_synthetic,
                    request.media_kind,
                    request.license,
                    list(request.task_categories),
                    list(request.languages),
                    list(request.tags),
                    list(request.annotations_creators),
                    request.description,
                    request.card_markdown,
                    Jsonb(metadata),
                ),
            )
    except UniqueViolation as error:
        raise ConflictError(
            "dataset already exists: "
            f"dataset_id={str(request.dataset_id)!r}, slug={request.slug!r}, "
            f"constraint={error.diag.constraint_name!r}"
        ) from error


def update_dataset(pool: ConnectionPool, dataset_id: UUID, request: DatasetUpdateRequest, actor_id: UUID | None) -> None:
    # exclude_unset: phân biệt "không gửi field" với "gửi null". Nếu dùng
    # exclude_none thì không bao giờ đặt lại được license về NULL sau này.
    changes = request.model_dump(exclude_unset=True)
    if not changes:
        return
    # new_owner_display_name không map 1:1 vào cột owner_id — resolve qua
    # subquery thay vì gán thẳng tên field như các field còn lại (vòng lặp
    # generic bên dưới giả định tên field == tên cột, field này là ngoại lệ
    # duy nhất vì client biết dataset chuyển cho ai bằng TÊN, không phải UUID).
    new_owner_display_name = changes.pop("new_owner_display_name", None)
    assignments: list[str] = []
    parameters: list[object] = []
    if new_owner_display_name is not None:
        with pool.connection() as connection:
            target = connection.execute(
                "SELECT user_id FROM users WHERE display_name = %s", (new_owner_display_name,)
            ).fetchone()
        if target is None:
            raise NotFoundError(f"user does not exist: display_name={new_owner_display_name!r}")
        assignments.append("owner_id = %s")
        parameters.append(target[0])
    if not assignments and not changes:
        return
    try:
        with pool.connection() as connection:
            previous = connection.execute(
                "SELECT to_jsonb(d) FROM datasets d WHERE dataset_id = %s FOR UPDATE",
                (dataset_id,),
            ).fetchone()
            if previous is None:
                raise NotFoundError(f"dataset does not exist: dataset_id={str(dataset_id)!r}")
            if changes.get("is_synthetic", previous[0]["is_synthetic"]):
                metadata = cast(dict[str, JsonValue], changes.get("metadata", previous[0]["metadata"]))
                name: str = changes.get("pretty_name", previous[0]["pretty_name"]) or changes.get("slug", previous[0]["slug"])
                synthetic_metadata = ensure_synthetic_metadata(metadata, name)
                if synthetic_metadata != metadata:
                    changes["metadata"] = synthetic_metadata
            for field, value in changes.items():
                assignments.append(f"{field} = %s")
                parameters.append(Jsonb(value) if field == "metadata" else value)
            parameters.append(dataset_id)
            row = connection.execute(
                f"UPDATE datasets SET {', '.join(assignments)}, "
                "updated_at = clock_timestamp() WHERE dataset_id = %s "
                "RETURNING to_jsonb(datasets)",
                parameters,
            ).fetchone()
            if row is not None:
                fields = list(changes) + (["owner_id"] if new_owner_display_name is not None else [])
                detail = {
                    field: {"before": previous[0][field], "after": row[0][field]}
                    for field in fields if previous[0][field] != row[0][field]
                }
                if detail:
                    connection.execute(
                        "INSERT INTO audit_log (actor_id, action, dataset_id, detail) VALUES (%s, %s, %s, %s)",
                        (actor_id, "dataset.updated", dataset_id, Jsonb({"changes": detail})),
                    )
    except UniqueViolation as error:
        raise ConflictError(
            f"dataset update collides with an existing row: "
            f"dataset_id={str(dataset_id)!r}, constraint={error.diag.constraint_name!r}"
        ) from error
    if row is None:
        raise NotFoundError(f"dataset does not exist: dataset_id={str(dataset_id)!r}")


def trash_dataset(pool: ConnectionPool, dataset_id: UUID) -> dict[str, Any]:
    """Soft delete: đặt deleted_at=now, delete_at=now+7 ngày. Không xoá gì —
    dataset vẫn còn nguyên, chỉ ẩn khỏi search_datasets() mặc định."""
    with pool.connection() as connection:
        row = connection.execute(
            """
            UPDATE datasets
            SET deleted_at = clock_timestamp(),
                delete_at = clock_timestamp() + %s,
                updated_at = clock_timestamp()
            WHERE dataset_id = %s AND deleted_at IS NULL
            RETURNING dataset_id, slug, delete_at
            """,
            (TRASH_GRACE, dataset_id),
        ).fetchone()
    if row is None:
        # Caller (router) đã gọi require_owner()/dataset() trước nên đã biết
        # dataset tồn tại — None ở đây luôn nghĩa là "đã ở Trash rồi".
        raise ConflictError(f"dataset already in trash: dataset_id={str(dataset_id)!r}")
    return {"dataset_id": row[0], "slug": row[1], "delete_at": row[2]}


def restore_dataset(pool: ConnectionPool, dataset_id: UUID) -> dict[str, Any]:
    """Đưa dataset ra khỏi Trash — đặt deleted_at/delete_at về NULL."""
    with pool.connection() as connection:
        row = connection.execute(
            """
            UPDATE datasets
            SET deleted_at = NULL,
                delete_at = NULL,
                updated_at = clock_timestamp()
            WHERE dataset_id = %s AND deleted_at IS NOT NULL
            RETURNING dataset_id, slug
            """,
            (dataset_id,),
        ).fetchone()
    if row is None:
        raise ConflictError(f"dataset is not in trash: dataset_id={str(dataset_id)!r}")
    return {"dataset_id": row[0], "slug": row[1]}


def delete_dataset(pool: ConnectionPool, dataset_id: UUID) -> list[bytes]:
    # Chỉ xoá dòng REGISTRY của dataset này (annotation_sets, image_aliases,
    # ingest_*, dataset_versions) — KHÔNG đụng blobs/images: chúng content-
    # addressed và có thể đang được dataset khác tham chiếu qua alias khác.
    # Một transaction: hoặc xoá sạch, hoặc không đổi gì nếu lỗi giữa chừng.
    #
    # Trả về content_sha256 vừa mất alias vì lần xoá NÀY — caller (routers/
    # datasets.py) dùng tập này để chỉ quét GC trong PHẠM VI của chính lần
    # xoá này, không quét toàn bảng `blobs`. Phải lấy trong CÙNG transaction,
    # trước khi DELETE image_aliases: sau khi xoá thì không còn cách nào biết
    # dataset vừa mất đã từng chứa content_sha256 nào nữa.
    with pool.connection() as connection:
        # guard_workspace_revert() is a row trigger that bumps
        # datasets.working_content_revision for every deleted row. Inside one
        # transaction each bump walks all earlier versions of that same row, so
        # deleting a 1M-alias dataset never finished on prod. The dataset row
        # itself is deleted below, so neither the bump nor the revert guard
        # matters here.
        connection.execute("SELECT set_config('dataset_hub.reverting', 'on', true)")
        connection.execute("DELETE FROM cvat_tasks WHERE dataset_id = %s", (dataset_id,))
        connection.execute(
            "DELETE FROM annotation_sets WHERE dataset_id = %s", (dataset_id,)
        )
        # ingest_batch_items.alias_id trỏ vào image_aliases KHÔNG cascade
        # (chỉ batch_id mới cascade từ ingest_batches) — phải xoá tay trước
        # khi xoá image_aliases, nếu không FK sẽ chặn.
        connection.execute(
            "DELETE FROM ingest_batch_items WHERE alias_id IN "
            "(SELECT alias_id FROM image_aliases WHERE dataset_id = %s)",
            (dataset_id,),
        )
        removed_hashes = list(
            {
                bytes(row[0])
                for row in connection.execute(
                    "DELETE FROM image_aliases WHERE dataset_id = %s "
                    "RETURNING content_sha256",
                    (dataset_id,),
                ).fetchall()
            }
        )
        connection.execute(
            "DELETE FROM ingest_sources WHERE dataset_id = %s", (dataset_id,)
        )
        # prelabel_run_items xoá theo (ON DELETE CASCADE từ prelabel_runs).
        connection.execute(
            "DELETE FROM prelabel_runs WHERE dataset_id = %s", (dataset_id,)
        )
        # pii_scan_run_items xoá theo (ON DELETE CASCADE từ pii_scan_runs).
        connection.execute(
            "DELETE FROM pii_scan_runs WHERE dataset_id = %s", (dataset_id,)
        )
        # Phần còn lại của ingest_batch_items xoá theo (ON DELETE CASCADE từ
        # ingest_batches).
        connection.execute(
            "DELETE FROM ingest_batches WHERE dataset_id = %s", (dataset_id,)
        )
        connection.execute(
            "DELETE FROM dataset_versions WHERE dataset_id = %s", (dataset_id,)
        )
        row = connection.execute(
            "DELETE FROM datasets WHERE dataset_id = %s RETURNING dataset_id",
            (dataset_id,),
        ).fetchone()
    if row is None:
        raise NotFoundError(f"dataset does not exist: dataset_id={str(dataset_id)!r}")
    return removed_hashes


def dataset(pool: ConnectionPool, dataset_id: UUID) -> dict[str, Any] | None:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                f"""
                SELECT {_DATASET_COLUMNS}
                FROM datasets d
                JOIN dataset_readiness r ON r.dataset_id = d.dataset_id
                JOIN users u ON u.user_id = d.owner_id
                WHERE d.dataset_id = %s
                """,
                (dataset_id,),
            ).fetchone()


def dataset_access(pool: ConnectionPool, dataset_id: UUID) -> dict[str, Any] | None:
    """Chỉ những cột cần để QUYẾT ĐỊNH QUYỀN — tra khoá chính, không join gì.

    Tách khỏi dataset() vì `_DATASET_COLUMNS` kéo theo `dataset_readiness` và
    `users` — hai JOIN không cần thiết để trả lời "ai được đụng vào bộ này".
    `dataset_readiness` giờ là bảng nên JOIN đó rẻ (xem schema.sql mục 10),
    nhưng hàm này vẫn tách riêng: nó nằm trên đường đi của MỌI route đã uỷ
    quyền, kể cả vòng lặp nạp hàng loạt của CLI (presign + commit cho mỗi lô),
    nên "chỉ đọc đúng thứ cần" vẫn là lựa chọn đúng — và test
    test_authorization_does_not_touch_the_readiness_view() khoá bất biến này.

    5 cột dưới đây là toàn bộ những gì router đọc từ giá trị require_owner()
    trả về (owner_id, slug, status, deleted_at, delete_at). Route nào cần cả
    metadata đầy đủ vẫn gọi dataset()/describe_dataset() như cũ.
    """
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT dataset_id, slug, status, owner_id, deleted_at, delete_at
                FROM datasets
                WHERE dataset_id = %s
                """,
                (dataset_id,),
            ).fetchone()


def resolve_user_id(pool: ConnectionPool, display_name: str) -> UUID:
    """Client biết TÊN người muốn chia sẻ dataset, không biết user_id — cùng
    quy ước resolve display_name -> user_id đã dùng ở update_dataset() cho
    new_owner_display_name, tách thành hàm riêng vì upsert_dataset_member()
    ở routers/datasets.py cũng cần đúng logic này."""
    with pool.connection() as connection:
        row = connection.execute(
            "SELECT user_id FROM users WHERE display_name = %s", (display_name,)
        ).fetchone()
    if row is None:
        raise NotFoundError(f"user does not exist: display_name={display_name!r}")
    return cast(UUID, row[0])


def dataset_member_role(pool: ConnectionPool, dataset_id: UUID, user_id: UUID) -> str | None:
    """None nghĩa là user này không phải member (không có dòng, KHÔNG phải
    "role rỗng") — deps.py::require_owner phân biệt None (403) với một role
    cụ thể (đủ/không đủ min_role)."""
    with pool.connection() as connection:
        row = connection.execute(
            "SELECT role FROM dataset_members WHERE dataset_id = %s AND user_id = %s",
            (dataset_id, user_id),
        ).fetchone()
    return row[0] if row is not None else None


def list_dataset_members(pool: ConnectionPool, dataset_id: UUID) -> list[dict[str, Any]]:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT m.user_id, u.display_name, m.role, m.created_at,
                       added.display_name AS added_by
                FROM dataset_members m
                JOIN users u ON u.user_id = m.user_id
                JOIN users added ON added.user_id = m.added_by
                WHERE m.dataset_id = %s
                ORDER BY m.created_at
                """,
                (dataset_id,),
            ).fetchall()


def upsert_dataset_member(
    pool: ConnectionPool, dataset_id: UUID, user_id: UUID, role: str, added_by: UUID
) -> None:
    # ON CONFLICT thay vì UPDATE riêng: đổi role của member đã có và thêm
    # member mới đi qua đúng một câu lệnh, khớp PK composite (dataset_id,
    # user_id) — mỗi user tối đa 1 role trên 1 dataset (xem schema.sql mục 0e).
    with pool.connection() as connection:
        connection.execute(
            """
            INSERT INTO dataset_members (dataset_id, user_id, role, added_by)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (dataset_id, user_id) DO UPDATE SET role = EXCLUDED.role, workforce_grant=false
            """,
            (dataset_id, user_id, role, added_by),
        )


def remove_dataset_member(pool: ConnectionPool, dataset_id: UUID, user_id: UUID) -> None:
    """Ensure explicit membership is absent; repeated DELETE remains successful."""
    with pool.connection() as connection:
        connection.execute(
            "DELETE FROM dataset_members WHERE dataset_id = %s AND user_id = %s",
            (dataset_id, user_id),
        )


def search_datasets(
    pool: ConnectionPool, request: DatasetSearchRequest, requester_id: UUID | None
) -> tuple[list[dict[str, Any]], int]:
    """requester_id=None nghĩa là admin (thấy mọi dataset) — app.py chỉ truyền
    None sau khi đã tự kiểm current_user.is_admin, hàm này không tự quyết định
    ai là admin. Không phải None thì LUÔN lọc cứng theo owner_id = requester_id
    ngay trong SQL — đây là tầng cách ly dữ liệu thật, không phải kiểm tra
    "cho vui" ở route rồi vẫn trả hết mọi dataset về."""
    conditions: list[str] = []
    parameters: list[object] = []
    if requester_id is not None:
        conditions.append(
            "(d.owner_id = %s OR d.dataset_id IN "
            "(SELECT dataset_id FROM dataset_members WHERE user_id = %s))"
        )
        parameters.extend([requester_id, requester_id])
    # Hai chế độ loại trừ nhau: Trash là một view khác hẳn danh sách sống,
    # không phải một facet cộng thêm — xem models.py::DatasetSearchRequest.
    conditions.append("d.deleted_at IS NOT NULL" if request.include_trashed else "d.deleted_at IS NULL")
    if request.owner_ids:
        conditions.append("d.owner_id = ANY(%s)")
        parameters.append(list(request.owner_ids))
    if request.query:
        conditions.append(
            "(d.pretty_name ILIKE '%%' || %s || '%%' "
            "OR d.slug ILIKE '%%' || %s || '%%' "
            "OR u.display_name ILIKE '%%' || %s || '%%')"
        )
        parameters.extend([request.query, request.query, request.query])
    for field, value in (
        ("status", request.status),
        ("visibility", request.visibility),
        ("is_synthetic", request.is_synthetic),
        ("license", request.license),
    ):
        if value is not None:
            conditions.append(f"d.{field} = %s")
            parameters.append(value)
    if request.readiness is not None:
        conditions.append("r.readiness = ANY(%s)")
        parameters.append(list(request.readiness))
    if request.tags:
        conditions.append("d.tags @> %s")
        parameters.append(list(request.tags))
    if request.languages:
        conditions.append("d.languages && %s")
        parameters.append(list(request.languages))
    if request.task_categories:
        # Imported labels carry their task even when dataset metadata is empty.
        # Choices within a facet are OR; separate facets are AND.
        conditions.append("""(d.task_categories && %s OR EXISTS (
            SELECT 1 FROM annotation_sets s
            WHERE s.dataset_id = d.dataset_id AND s.task = ANY(%s)
              AND s.discarded_at IS NULL
              AND NOT EXISTS (
                SELECT 1 FROM annotation_sets newer
                WHERE newer.supersedes = s.annotation_set_id
                  AND newer.discarded_at IS NULL
              )
        ))""")
        parameters.extend([list(request.task_categories), list(request.task_categories)])
    if request.metadata_contains is not None:
        conditions.append("d.metadata @> %s")
        parameters.append(Jsonb(request.metadata_contains))
    # Suy ra từ dữ liệu nên nằm ở `r`, và dùng && ("giao khác rỗng") chứ
    # không @>: chọn Image + Text nghĩa là "có ảnh HOẶC có text", giống
    # cách facet của HuggingFace hoạt động.
    if request.modalities:
        conditions.append("r.modalities && %s")
        parameters.append(list(request.modalities))
    if request.formats:
        conditions.append("r.formats && %s")
        parameters.append(list(request.formats))
    if request.size_buckets:
        conditions.append("r.size_bucket = ANY(%s)")
        parameters.append(list(request.size_buckets))

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    # Trash là view triage "cái nào sắp/đã quá hạn trước" — sort theo
    # delete_at ASC. Danh sách sống vẫn sort theo hoạt động gần nhất như cũ.
    order_by = (
        "d.delete_at ASC NULLS LAST, d.dataset_id DESC"
        if request.include_trashed
        else "d.updated_at DESC, d.dataset_id DESC"
    )
    # JOIN dataset_readiness VÔ ĐIỀU KIỆN ở cả hai câu.
    #
    # Trước đây câu count() chỉ join khi có facet readiness trong WHERE, vì
    # `dataset_readiness` là VIEW quét lại toàn bộ lake mỗi lần đọc — bỏ được
    # lần nào hay lần đó. Giờ nó là BẢNG (xem schema.sql mục 10), join là một
    # lần tra khoá chính, nên việc né tránh không còn ý nghĩa hiệu năng.
    #
    # Bỏ luôn cả tính đúng đắn: khi hai câu join KHÁC nhau, một dataset thiếu
    # dòng readiness sẽ được count() đếm nhưng bị câu lấy rows loại ra — trang
    # chủ hiện "12 kết quả" rồi liệt kê 11 cái. Cùng một JOIN ở cả hai chỗ thì
    # lệch đó không tồn tại được.
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            total_row = cursor.execute(
                f"""
                SELECT count(*) AS total FROM datasets d
                JOIN dataset_readiness r ON r.dataset_id = d.dataset_id
                JOIN users u ON u.user_id = d.owner_id
                {where}
                """,
                parameters,
            ).fetchone()
            rows = cursor.execute(
                f"""
                SELECT {_DATASET_COLUMNS}, (
                    SELECT jsonb_build_object(
                        'content_sha256', encode(a.content_sha256, 'hex'),
                        'original_name', a.original_name
                    )
                    FROM image_aliases a
                    JOIN blobs b ON b.content_sha256 = a.content_sha256
                    WHERE a.dataset_id = d.dataset_id AND b.status = 'active'
                        AND a.superseded_by IS NULL AND a.discarded_at IS NULL
                    ORDER BY a.ingested_at DESC, a.alias_id DESC
                    LIMIT 1
                ) AS cover
                FROM datasets d
                JOIN dataset_readiness r ON r.dataset_id = d.dataset_id
                JOIN users u ON u.user_id = d.owner_id
                {where}
                ORDER BY {order_by}
                LIMIT %s OFFSET %s
                """,
                [*parameters, request.limit, request.offset],
            ).fetchall()
    total = 0 if total_row is None else int(cast(int, total_row["total"]))
    return rows, total


def dataset_activity(
    pool: ConnectionPool, dataset_id: UUID, limit: int, offset: int
) -> tuple[list[dict[str, Any]], int]:
    """Timeline hợp nhất từ 4 nguồn có sẵn — không có bảng activity_log
    riêng. Upload ảnh dùng ingest_batches (đã đếm sẵn n_new/n_dup/n_corrupt
    theo batch, chính xác hơn group theo thời gian trên image_aliases) và
    KHÔNG có actor thật (không đâu trong hệ thống có current-user) — hiện
    source_system thay actor cho dòng này, is đủ để trả lời "khi nào, bao
    nhiêu", không phải "ai" cho riêng phần upload ảnh."""
    union_query = """
        SELECT 'image_batch' AS kind, dataset_id, NULL::text AS actor,
               started_at AS at,
               jsonb_build_object(
                   'source_system', source_system, 'n_new', n_new,
                   'n_dup_in_lake', n_dup_in_lake, 'n_corrupt', n_corrupt
               ) AS detail
        FROM ingest_batches WHERE dataset_id = %s AND status = 'success'
        UNION ALL
        SELECT 'annotation_submitted', dataset_id, created_by, created_at,
               jsonb_build_object(
                   'task', task, 'annotation_format', annotation_format,
                   'annotation_set_id', annotation_set_id
               )
        FROM annotation_sets WHERE dataset_id = %s
          AND NOT (metadata @> '{"cvat_pending_snapshot":true}'::jsonb)
        UNION ALL
        SELECT 'version_frozen', dataset_id, created_by, created_at,
               jsonb_build_object(
                   'dataset_version', dataset_version, 'member_count', member_count
               )
        FROM dataset_versions WHERE dataset_id = %s
    """
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            total_row = cursor.execute(
                f"SELECT count(*) AS total FROM ({union_query}) events",
                (dataset_id, dataset_id, dataset_id),
            ).fetchone()
            rows = cursor.execute(
                f"""
                {union_query}
                ORDER BY at DESC
                LIMIT %s OFFSET %s
                """,
                (dataset_id, dataset_id, dataset_id, limit, offset),
            ).fetchall()
    total = int(total_row["total"]) if total_row is not None else 0
    return rows, total
