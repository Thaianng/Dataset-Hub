"""Provider prelabel (base URL, timeout, hình dạng JSON response) — sửa qua
UI admin, không cần restart storage_api. Bảng `prelabel_config` là singleton
(đúng 1 dòng), xem schema.sql cho lý do và mối quan hệ với .env cũ.
"""

from __future__ import annotations

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from storage_api.prelabel_coco import PrelabelResponseSchema
from storage_api.settings import Settings


def _row_to_schema(row: dict) -> PrelabelResponseSchema:
    return PrelabelResponseSchema(
        page_path=row["response_page_path"],
        chunks_field=row["response_chunks_field"],
        tables_field=row["response_tables_field"],
        objects_field=row["response_objects_field"],
        id_field=row["response_id_field"],
        label_field=row["response_label_field"],
        bbox_field=row["response_bbox_field"],
        content_field=row["response_content_field"],
        content_html_field=row["response_content_html_field"],
        reading_order_field=row["response_reading_order_field"],
        score_field=row["response_score_field"],
    )


def prelabel_config(pool: ConnectionPool) -> dict | None:
    """None nếu chưa có dòng nào (chưa từng seed/sửa qua UI) — caller (worker,
    endpoint GET) tự quyết dùng .env làm phương án dự phòng."""
    # cursor(row_factory=...), KHÔNG connection.row_factory = ...: connection
    # tới từ pool.connection() có thể được TÁI SỬ DỤNG cho request khác sau
    # khi trả lại pool — set trên connection rò rỉ dict_row sang code khác
    # kỳ vọng tuple mặc định (xác nhận bằng lỗi thật: db/assets.py::
    # active_alias_ids_by_name nhận dict thay vì tuple, KeyError: 0, vì một
    # request trước đó gọi hàm này và để lại row_factory trên connection).
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute("SELECT * FROM prelabel_config WHERE id").fetchone()
    return dict(row) if row is not None else None


def prelabel_response_schema(pool: ConnectionPool, fallback: PrelabelResponseSchema) -> PrelabelResponseSchema:
    """Đọc lại MỖI LẦN gọi (không cache) — đây chính là điểm khác .env cũ:
    Settings.prelabel_schema đọc 1 lần lúc process khởi động (frozen), còn
    dòng DB này sửa qua UI có hiệu lực ngay từ run tiếp theo."""
    row = prelabel_config(pool)
    return _row_to_schema(row) if row is not None else fallback


def seed_prelabel_config_from_settings(pool: ConnectionPool, settings: Settings, updated_by: str) -> None:
    """Chạy 1 lần lúc app khởi động, chỉ ghi nếu bảng CHƯA có dòng nào — biến
    .env hiện có thành giá trị khởi tạo, không ghi đè config admin đã sửa qua
    UI ở lần khởi động trước. INSERT ... WHERE NOT EXISTS thay vì
    ON CONFLICT DO NOTHING vì id không phải tham số ràng buộc UNIQUE thường,
    là hằng số TRUE của primary key sinh sẵn (đọc rõ ý "chỉ tạo nếu trống")."""
    schema = settings.prelabel_schema
    with pool.connection() as connection:
        connection.execute(
            """
            INSERT INTO prelabel_config (
                id, base_url, concurrency, poll_interval_seconds,
                submit_timeout_seconds, session_timeout_seconds,
                response_page_path, response_chunks_field, response_tables_field,
                response_objects_field, response_id_field, response_label_field,
                response_bbox_field, response_content_field, response_content_html_field,
                response_reading_order_field, response_score_field, updated_by
            )
            SELECT TRUE, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
            WHERE NOT EXISTS (SELECT 1 FROM prelabel_config WHERE id)
            """,
            (
                settings.idp_prelabel_url,
                settings.prelabel_concurrency,
                settings.prelabel_poll_interval_seconds,
                settings.prelabel_submit_timeout_seconds,
                settings.prelabel_session_timeout_seconds,
                schema.page_path,
                schema.chunks_field,
                schema.tables_field,
                schema.objects_field,
                schema.id_field,
                schema.label_field,
                schema.bbox_field,
                schema.content_field,
                schema.content_html_field,
                schema.reading_order_field,
                schema.score_field,
                updated_by,
            ),
        )
        connection.commit()


def update_prelabel_config(
    pool: ConnectionPool,
    *,
    base_url: str,
    concurrency: int,
    poll_interval_seconds: float,
    submit_timeout_seconds: float,
    session_timeout_seconds: float,
    schema: PrelabelResponseSchema,
    updated_by: str,
) -> dict:
    """UPSERT trên singleton — id=TRUE luôn tồn tại sau seed lúc khởi động,
    nhưng UPSERT thay vì UPDATE thuần để endpoint vẫn hoạt động đúng nếu vì
    lý do nào đó bảng đang trống (vd DB mới, seed chưa kịp chạy)."""
    # cursor(row_factory=...), không connection.row_factory — xem comment
    # tương tự ở prelabel_config() phía trên (rò rỉ dict_row sang connection
    # khác lấy lại từ pool, gây KeyError ở code khác kỳ vọng tuple).
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                """
                INSERT INTO prelabel_config (
                    id, base_url, concurrency, poll_interval_seconds,
                    submit_timeout_seconds, session_timeout_seconds,
                    response_page_path, response_chunks_field, response_tables_field,
                    response_objects_field, response_id_field, response_label_field,
                    response_bbox_field, response_content_field, response_content_html_field,
                    response_reading_order_field, response_score_field, updated_by
                )
                VALUES (TRUE, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    base_url = EXCLUDED.base_url,
                    concurrency = EXCLUDED.concurrency,
                    poll_interval_seconds = EXCLUDED.poll_interval_seconds,
                    submit_timeout_seconds = EXCLUDED.submit_timeout_seconds,
                    session_timeout_seconds = EXCLUDED.session_timeout_seconds,
                    response_page_path = EXCLUDED.response_page_path,
                    response_chunks_field = EXCLUDED.response_chunks_field,
                    response_tables_field = EXCLUDED.response_tables_field,
                    response_objects_field = EXCLUDED.response_objects_field,
                    response_id_field = EXCLUDED.response_id_field,
                    response_label_field = EXCLUDED.response_label_field,
                    response_bbox_field = EXCLUDED.response_bbox_field,
                    response_content_field = EXCLUDED.response_content_field,
                    response_content_html_field = EXCLUDED.response_content_html_field,
                    response_reading_order_field = EXCLUDED.response_reading_order_field,
                    response_score_field = EXCLUDED.response_score_field,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = clock_timestamp()
                RETURNING *
                """,
                (
                    base_url,
                    concurrency,
                    poll_interval_seconds,
                    submit_timeout_seconds,
                    session_timeout_seconds,
                    schema.page_path,
                    schema.chunks_field,
                    schema.tables_field,
                    schema.objects_field,
                    schema.id_field,
                    schema.label_field,
                    schema.bbox_field,
                    schema.content_field,
                    schema.content_html_field,
                    schema.reading_order_field,
                    schema.score_field,
                    updated_by,
                ),
            ).fetchone()
        connection.commit()
    assert row is not None
    return dict(row)
