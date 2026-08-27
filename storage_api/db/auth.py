"""Danh tính gọi API — user + API key.

Tách khỏi datasets.py dù `users` nằm cùng migration file với `datasets`: đây
là domain riêng (ai đang gọi), không phải metadata dataset. Không import
FastAPI ở đây — cùng quy ước với mọi module db/*.py khác, raise exception
thuần Python (storage_api/errors.py), tầng framework tự quyết định mã HTTP.
"""

from datetime import datetime
from typing import Any, Literal, TypedDict
from uuid import UUID

from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from storage_api.errors import ConflictError, NotFoundError


class UserDatasetAccessRow(TypedDict):
    dataset_id: UUID
    slug: str
    pretty_name: str
    access_role: Literal["owner", "editor", "viewer"]


class AdminUserRow(TypedDict):
    user_id: UUID
    display_name: str
    is_admin: bool
    is_active: bool
    has_api_key: bool
    created_at: datetime
    datasets: list[UserDatasetAccessRow]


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


def list_users(pool: ConnectionPool) -> list[AdminUserRow]:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(
                """
                SELECT
                    u.user_id,
                    u.display_name,
                    u.is_admin,
                    u.disabled_at IS NULL AS is_active,
                    u.api_key_hash IS NOT NULL AS has_api_key,
                    u.created_at,
                    COALESCE(
                        jsonb_agg(
                            jsonb_build_object(
                                'dataset_id', access.dataset_id,
                                'slug', access.slug,
                                'pretty_name', access.pretty_name,
                                'access_role', access.access_role
                            ) ORDER BY access.pretty_name
                        ) FILTER (WHERE access.dataset_id IS NOT NULL),
                        '[]'::jsonb
                    ) AS datasets
                FROM users u
                LEFT JOIN LATERAL (
                    SELECT d.dataset_id, d.slug, d.pretty_name, 'owner'::text AS access_role
                    FROM datasets d
                    WHERE d.owner_id = u.user_id
                    UNION
                    SELECT d.dataset_id, d.slug, d.pretty_name, m.role AS access_role
                    FROM dataset_members m
                    JOIN datasets d ON d.dataset_id = m.dataset_id
                    WHERE m.user_id = u.user_id AND d.owner_id <> u.user_id
                ) access ON TRUE
                GROUP BY u.user_id
                ORDER BY u.disabled_at NULLS FIRST, u.created_at DESC, u.display_name
                """
            ).fetchall()
    return rows


def update_user(
    pool: ConnectionPool,
    user_id: UUID,
    display_name: str | None,
    is_admin: bool | None,
) -> None:
    try:
        with pool.connection() as connection:
            with connection.cursor(row_factory=dict_row) as cursor:
                current = cursor.execute(
                    "SELECT is_admin, disabled_at FROM users WHERE user_id = %s FOR UPDATE",
                    (user_id,),
                ).fetchone()
                if current is None:
                    raise NotFoundError(f"user does not exist: user_id={str(user_id)!r}")
                if current["disabled_at"] is not None:
                    raise ConflictError(f"disabled user cannot be edited: user_id={str(user_id)!r}")
                if current["is_admin"] and is_admin is False:
                    active_admins = cursor.execute(
                        "SELECT count(*) FROM users WHERE is_admin = TRUE AND disabled_at IS NULL"
                    ).fetchone()
                    if active_admins is None or active_admins["count"] <= 1:
                        raise ConflictError("cannot remove admin access from the last active admin")
                cursor.execute(
                    """
                    UPDATE users
                    SET display_name = COALESCE(%s, display_name),
                        is_admin = COALESCE(%s, is_admin)
                    WHERE user_id = %s
                    """,
                    (display_name, is_admin, user_id),
                )
    except UniqueViolation as error:
        raise ConflictError(f"user already exists: display_name={display_name!r}") from error


def disable_user(pool: ConnectionPool, user_id: UUID) -> None:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            current = cursor.execute(
                "SELECT is_admin, disabled_at FROM users WHERE user_id = %s FOR UPDATE",
                (user_id,),
            ).fetchone()
            if current is None:
                raise NotFoundError(f"user does not exist: user_id={str(user_id)!r}")
            if current["disabled_at"] is not None:
                raise ConflictError(f"user is already disabled: user_id={str(user_id)!r}")
            if current["is_admin"]:
                active_admins = cursor.execute(
                    "SELECT count(*) FROM users WHERE is_admin = TRUE AND disabled_at IS NULL"
                ).fetchone()
                if active_admins is None or active_admins["count"] <= 1:
                    raise ConflictError("cannot disable the last active admin")
            cursor.execute(
                """
                UPDATE users
                SET disabled_at = clock_timestamp(), api_key_hash = NULL
                WHERE user_id = %s
                """,
                (user_id,),
            )


def user_can_read_blob(pool: ConnectionPool, content_sha256: bytes, user_id: UUID) -> bool:
    """Allow blob reads through any active dataset the user can access.

    CAS blobs can be referenced by several datasets, so access is granted when
    at least one live alias belongs to a dataset owned by or shared with the
    user. Superseded aliases must not preserve access to retired content.
    """
    with pool.connection() as connection:
        row = connection.execute(
            """
            SELECT EXISTS (
                SELECT 1
                FROM image_aliases a
                JOIN datasets d ON d.dataset_id = a.dataset_id
                WHERE a.content_sha256 = %s
                  AND (
                      d.owner_id = %s
                      OR EXISTS (
                          SELECT 1
                          FROM dataset_members m
                          WHERE m.dataset_id = d.dataset_id
                            AND m.user_id = %s
                      )
                  )
                  AND a.superseded_by IS NULL
            )
            """,
            (content_sha256, user_id, user_id),
        ).fetchone()
    return bool(row[0]) if row is not None else False
