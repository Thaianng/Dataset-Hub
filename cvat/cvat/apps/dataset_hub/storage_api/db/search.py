"""Search/query ảnh — kể cả `aliases_by_content` phục vụ trang member của
version đã freeze (dùng SearchRow/JOIN giống hệt `search()`, versioning chỉ
là 1 caller từ bên ngoài module này)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from storage_api.cursor import SearchCursor, decode_cursor, encode_cursor
from storage_api.models import SearchRequest, StatsResponse


@dataclass(frozen=True)
class SearchRow:
    alias_id: UUID
    dataset_id: UUID
    content_sha256: str
    source_system: str
    original_name: str
    original_path: str | None
    s3_bucket: str
    s3_key: str
    mime: str
    size_bytes: int
    # NULL cho audio — dataset audio không có thuộc tính ảnh.
    width: int | None
    height: int | None
    phash64: int | None
    attrs: dict[str, Any]
    ingested_at: datetime
    kind: str = "image"
    duration_ms: int | None = None
    sample_rate: int | None = None
    channels: int | None = None


@dataclass(frozen=True)
class SearchPage:
    items: list[SearchRow]
    next_cursor: str | None


def shard_range(prefix: str) -> tuple[bytes, bytes]:
    """Tiền tố hex 1–4 ký tự -> khoảng bytea đóng, dùng được index trên PK."""
    low = prefix + "0" * (64 - len(prefix))
    high = prefix + "f" * (64 - len(prefix))
    return bytes.fromhex(low), bytes.fromhex(high)


def search(pool: ConnectionPool, request: SearchRequest) -> SearchPage:
    conditions = ["a.dataset_id = %s", "b.status = 'active'"]
    parameters: list[object] = [request.dataset_id]
    if request.query:
        conditions.append("a.original_name ILIKE '%%' || %s || '%%'")
        parameters.append(request.query)
    if request.source_system is not None:
        conditions.append("a.source_system = %s")
        parameters.append(request.source_system)
    if request.mime is not None:
        conditions.append("b.mime = %s")
        parameters.append(request.mime)
    if request.shard_prefix is not None:
        low, high = shard_range(request.shard_prefix)
        conditions.append("a.content_sha256 BETWEEN %s AND %s")
        parameters.extend([low, high])
    if request.attrs_contains is not None:
        conditions.append("a.attrs @> %s")
        parameters.append(Jsonb(request.attrs_contains))
    if request.cursor is not None:
        cursor = decode_cursor(request.cursor)
        conditions.append("(a.ingested_at, a.alias_id) < (%s, %s)")
        parameters.extend([cursor.ingested_at, cursor.alias_id])
    parameters.append(request.limit + 1)

    statement = f"""
        SELECT a.alias_id, a.dataset_id, encode(a.content_sha256, 'hex') AS content_sha256,
               a.source_system, a.original_name, a.original_path, a.attrs, a.ingested_at,
               b.s3_bucket, b.s3_key, b.mime, b.size_bytes, i.width, i.height, i.phash64,
               b.kind, au.duration_ms, au.sample_rate, au.channels
        FROM image_aliases a
        JOIN blobs b ON b.content_sha256 = a.content_sha256
        LEFT JOIN display_images i ON i.content_sha256 = a.content_sha256
        LEFT JOIN audio au ON au.content_sha256 = a.content_sha256
        WHERE {' AND '.join(conditions)} AND a.superseded_by IS NULL AND a.discarded_at IS NULL
          AND (i.content_sha256 IS NOT NULL OR au.content_sha256 IS NOT NULL)
        ORDER BY a.ingested_at DESC, a.alias_id DESC
        LIMIT %s
    """
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(statement, parameters).fetchall()

    has_more = len(rows) > request.limit
    items = [SearchRow(**row) for row in rows[: request.limit]]
    next_cursor = None
    if has_more and items:
        last = items[-1]
        next_cursor = encode_cursor(
            SearchCursor(ingested_at=last.ingested_at, alias_id=last.alias_id)
        )
    return SearchPage(items=items, next_cursor=next_cursor)


def aliases_by_content(
    pool: ConnectionPool, dataset_id: UUID, content_hashes: list[bytes]
) -> list[SearchRow]:
    """Alias hiển thị cho một trang member của version đã freeze.

    Một content_sha256 có thể có NHIỀU alias trong cùng dataset (nhiều lần
    nộp cùng ảnh) — DISTINCT ON trả đúng 1 dòng/content TRƯỚC khi kết quả
    rời khỏi SQL, không phải lọc lại ở Python sau khi đã có kết quả: dedup
    sau khi cắt trang có thể làm một trang trả về ít hơn limit dù còn dữ
    liệu, hoặc lặp giữa hai trang liền kề. Danh sách hash truyền vào LUÔN
    là một trang đã cắt (60-100 phần tử), không bao giờ là toàn bộ
    member_count của version (có thể triệu) — caller chịu trách nhiệm cắt
    trang trước khi gọi hàm này.

    superseded_by IS NULL AND discarded_at IS NULL: ưu tiên alias ĐANG ACTIVE làm đại diện hiển
    thị. Một version đã freeze có thể ghim đúng content_sha256 này qua
    alias đã bị supersede sau đó (tên cũ) — vẫn hiển thị đúng vì nội dung
    ảnh (content_sha256) không đổi, chỉ tên hiển thị nên ưu tiên bản mới
    nhất còn active thay vì một tên đã bị thay thế.
    """
    if not content_hashes:
        return []
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(
                """
                SELECT DISTINCT ON (a.content_sha256)
                       a.alias_id, a.dataset_id,
                       encode(a.content_sha256, 'hex') AS content_sha256,
                       a.source_system, a.original_name, a.original_path,
                       a.attrs, a.ingested_at,
                       b.s3_bucket, b.s3_key, b.mime, b.size_bytes,
                       i.width, i.height, i.phash64,
                       b.kind, au.duration_ms, au.sample_rate, au.channels
                FROM image_aliases a
                JOIN blobs b ON b.content_sha256 = a.content_sha256
                LEFT JOIN display_images i ON i.content_sha256 = a.content_sha256
                LEFT JOIN audio au ON au.content_sha256 = a.content_sha256
                WHERE a.dataset_id = %s AND a.content_sha256 = ANY(%s)
                  AND (i.content_sha256 IS NOT NULL OR au.content_sha256 IS NOT NULL)
                ORDER BY a.content_sha256, (a.superseded_by IS NULL AND a.discarded_at IS NULL) DESC, a.ingested_at DESC
                """,
                (dataset_id, content_hashes),
            ).fetchall()
    return [SearchRow(**row) for row in rows]


def image(pool: ConnectionPool, content_hash: bytes) -> dict[str, Any] | None:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                """
                SELECT encode(b.content_sha256, 'hex') AS content_sha256, b.seq,
                       b.s3_bucket, b.s3_key, b.size_bytes, b.mime, i.width, i.height,
                       i.channels, i.phash64, i.exif, i.capture_ts, b.first_seen_at,
                       b.status, b.ingest_date,
                       (SELECT count(*) FROM image_aliases a
                         WHERE a.content_sha256 = b.content_sha256) AS alias_count
                FROM blobs b
                JOIN display_images i ON i.content_sha256 = b.content_sha256
                WHERE b.content_sha256 = %s
                """,
                (content_hash,),
            ).fetchone()
    return row


def stats(pool: ConnectionPool) -> StatsResponse:
    with pool.connection() as connection:
        row = connection.execute(
            """
            SELECT
              (SELECT count(*) FROM blobs WHERE kind = 'image'),
              (SELECT count(*) FROM image_aliases),
              (SELECT count(*) FROM blobs WHERE kind = 'image' AND status = 'active'),
              (SELECT count(*) FROM ingest_quarantine),
              (SELECT coalesce(sum(size_bytes), 0) FROM blobs
                WHERE kind = 'image' AND status = 'active')
            """
        ).fetchone()
    if row is None:
        raise RuntimeError("PostgreSQL returned no row for the statistics query")
    n_images, n_aliases, n_active, n_corrupt, total_bytes = (int(value) for value in row)
    dedup_pct = 0.0 if n_aliases == 0 else round((1 - n_images / n_aliases) * 100, 2)
    return StatsResponse(
        n_images=n_images,
        n_aliases=n_aliases,
        n_active=n_active,
        n_corrupt=n_corrupt,
        dedup_pct=dedup_pct,
        total_bytes=total_bytes,
    )
