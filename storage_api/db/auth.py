"""Danh tính gọi API — user + API key.

Tách khỏi datasets.py dù `users` nằm cùng migration file với `datasets`: đây
là domain riêng (ai đang gọi), không phải metadata dataset. Không import
FastAPI ở đây — cùng quy ước với mọi module db/*.py khác, raise exception
thuần Python (storage_api/errors.py), tầng framework tự quyết định mã HTTP.
"""

from typing import Any
from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from storage_api.errors import ConflictError


def resolve_api_key(pool: ConnectionPool, key_hash: bytes) -> dict[str, Any] | None:
    """None nếu key sai, user không tồn tại, hoặc bị disable — caller (auth.py
    middleware) quyết định trả 401, hàm này không raise. So khớp bằng hash
    (sha256, không phải bcrypt/argon2): key sinh ngẫu nhiên entropy cao qua
    secrets.token_urlsafe(), không cần hash chậm để chống brute-force offline
    như mật khẩu người tự chọn."""
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT user_id, display_name, is_admin
                FROM users
                WHERE api_key_hash = %s AND disabled_at IS NULL
                """,
                (key_hash,),
            ).fetchone()


def create_user(
    pool: ConnectionPool, user_id: UUID, display_name: str, api_key_hash: bytes, is_admin: bool
) -> None:
    try:
        with pool.connection() as connection:
            connection.execute(
                """
                INSERT INTO users (user_id, display_name, api_key_hash, is_admin)
                VALUES (%s, %s, %s, %s)
                """,
                (user_id, display_name, api_key_hash, is_admin),
            )
    except UniqueViolation as error:
        raise ConflictError(
            f"user already exists: display_name={display_name!r}"
        ) from error


def user_can_read_blob(pool: ConnectionPool, content_sha256: bytes, user_id: UUID) -> bool:
    """Tầng CAS (blobs/images) cố ý KHÔNG gắn với 1 owner — cùng nội dung ảnh
    có thể được nhiều dataset của nhiều user khác nhau alias tới, đó là chủ
    đích của dedup content-addressed (xem schema.sql section 1-3). Quyền đọc
    một content_sha256 vì vậy không tra thẳng owner_id của MỘT dataset, mà
    kiểm "user này có sở hữu ÍT NHẤT MỘT dataset đang alias nó không" —
    active (superseded_by IS NULL): alias đã bị thay thế không còn tính là
    thành viên sống, không nên mở quyền đọc qua một liên kết đã chết."""
    with pool.connection() as connection:
        row = connection.execute(
            """
            SELECT EXISTS (
                SELECT 1
                FROM image_aliases a
                JOIN datasets d ON d.dataset_id = a.dataset_id
                WHERE a.content_sha256 = %s
                  AND d.owner_id = %s
                  AND a.superseded_by IS NULL
            )
            """,
            (content_sha256, user_id),
        ).fetchone()
    return bool(row[0]) if row is not None else False
