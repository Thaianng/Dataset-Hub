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
from storage_api.auth import CurrentUser
from storage_api.cvat_client import configured_cvat, create_cvat_account, update_cvat_account_password


def resolve_cvat_user(pool: ConnectionPool, cvat_user_id: int) -> CurrentUser | None:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                "SELECT user_id, display_name, is_admin FROM users WHERE cvat_user_id = %s AND disabled_at IS NULL",
                (cvat_user_id,),
            ).fetchone()
    return CurrentUser(**row) if row is not None else None


def link_cvat_user(pool: ConnectionPool, user_id: UUID, cvat_user_id: int) -> None:
    """Bind identities explicitly without replacing existing API key hashes."""
    try:
        with pool.connection() as connection:
            row = connection.execute(
                """UPDATE users SET cvat_user_id = %s
                WHERE user_id = %s AND disabled_at IS NULL
                  AND (cvat_user_id IS NULL OR cvat_user_id = %s)
                RETURNING is_admin""",
                (cvat_user_id, user_id, cvat_user_id),
            ).fetchone()
            if row is None:
                raise ConflictError(f"Hub account is disabled or already linked: user_id={user_id}")
            configured_cvat().request("PATCH", f"dataset-hub/accounts/{cvat_user_id}", {"is_admin": row[0]})
    except UniqueViolation as error:
        raise ConflictError(f"CVAT identity is already linked: cvat_user_id={cvat_user_id}") from error


class UserDatasetAccessRow(TypedDict):
    dataset_id: UUID
    slug: str
    pretty_name: str
    access_role: Literal["owner", "editor", "viewer"]


class AdminUserRow(TypedDict):
    user_id: UUID
    display_name: str
    is_admin: bool
    is_annotator: bool
    is_active: bool
    cvat_lockout_pending: bool
    has_api_key: bool
    has_password_login: bool
    cvat_user_id: int | None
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
    create_linked_user(pool, user_id, display_name, api_key_hash, is_admin, None)


def rotate_api_key(pool: ConnectionPool, user_id: UUID, key_hash: bytes) -> CurrentUser:
    """Replace only the API credential of an active identity."""
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute(
            "UPDATE users SET api_key_hash=%s WHERE user_id=%s AND disabled_at IS NULL "
            "RETURNING user_id,display_name,is_admin", (key_hash, user_id),
        ).fetchone()
        if row is None:
            raise NotFoundError(f"Active account not found: user_id={user_id}")
    return CurrentUser(**row)


def create_linked_user(
    pool: ConnectionPool, user_id: UUID, display_name: str, api_key_hash: bytes,
    is_admin: bool, cvat_user_id: int | None,
) -> None:
    try:
        with pool.connection() as connection:
            connection.execute(
                """
                INSERT INTO users (user_id, display_name, api_key_hash, is_admin, cvat_user_id)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (user_id, display_name, api_key_hash, is_admin, cvat_user_id),
            )
    except UniqueViolation as error:
        raise ConflictError(
            f"user already exists: display_name={display_name!r}"
        ) from error


def setup_password_login(pool: ConnectionPool, user_id: UUID, username: str, password: str, email: str) -> None:
    """Add CVAT credentials to an existing Hub identity without rotating its token."""
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        user = cursor.execute(
            "SELECT display_name, is_admin, is_annotator, disabled_at, cvat_user_id FROM users WHERE user_id = %s FOR UPDATE",
            (user_id,),
        ).fetchone()
        if user is None:
            raise NotFoundError(f"Hub user does not exist: user_id={user_id}")
        if user["disabled_at"] is not None:
            raise ConflictError(f"Cannot enable login for a disabled Hub user: user_id={user_id}")
        if user["cvat_user_id"] is not None:
            update_cvat_account_password(user["cvat_user_id"], password)
            return
        account = create_cvat_account(user_id, user["display_name"], username, password, email, user["is_admin"], user["is_annotator"])
        cursor.execute("UPDATE users SET cvat_user_id = %s, keycloak_subject = %s WHERE user_id = %s",
                       (account.id, account.keycloak_subject, user_id))


def create_password_user(
    pool: ConnectionPool, user_id: UUID, display_name: str, api_key_hash: bytes,
    is_admin: bool, username: str, password: str, email: str, is_annotator: bool,
) -> None:
    """Reserve the unique Hub identity before creating the CVAT password account."""
    try:
        with pool.connection() as connection:
            connection.execute(
                "INSERT INTO users (user_id, display_name, api_key_hash, is_admin, is_annotator) VALUES (%s, %s, %s, %s, %s)",
                (user_id, display_name, None if is_annotator else api_key_hash, is_admin, is_annotator),
            )
            account = create_cvat_account(user_id, display_name, username, password, email, is_admin, is_annotator)
            connection.execute("UPDATE users SET cvat_user_id = %s, keycloak_subject = %s WHERE user_id = %s",
                               (account.id, account.keycloak_subject, user_id))
    except UniqueViolation as error:
        raise ConflictError(f"Tên hiển thị đã tồn tại: {display_name!r}. Tên của tài khoản đã vô hiệu hoá cũng được giữ lại; hãy chọn tên hiển thị khác.") from error


def list_users(pool: ConnectionPool) -> list[AdminUserRow]:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(
                """
                SELECT
                    u.user_id,
                    u.display_name,
                    u.is_admin,
                    u.is_annotator,
                    u.disabled_at IS NULL AS is_active,
                    -- đã khoá ở Hub nhưng PATCH sang CVAT chưa xong: UI cho
                    -- bấm Xoá lại để chạy nốt (db/auth.py::disable_user)
                    (u.disabled_at IS NOT NULL AND u.cvat_disabled_at IS NULL)
                        AS cvat_lockout_pending,
                    (u.api_key_hash IS NOT NULL AND NOT u.is_annotator) AS has_api_key,
                    u.cvat_user_id IS NOT NULL AS has_password_login,
                    u.cvat_user_id,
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
    is_annotator: bool | None,
    email: str | None = None,
) -> None:
    try:
        with pool.connection() as connection:
            with connection.cursor(row_factory=dict_row) as cursor:
                current = cursor.execute(
                    "SELECT is_admin, is_annotator, disabled_at, cvat_user_id FROM users WHERE user_id = %s FOR UPDATE",
                    (user_id,),
                ).fetchone()
                if current is None:
                    raise NotFoundError(f"user does not exist: user_id={str(user_id)!r}")
                if current["disabled_at"] is not None:
                    raise ConflictError(f"disabled user cannot be edited: user_id={str(user_id)!r}")
                effective_admin = current["is_admin"] if is_admin is None else is_admin
                effective_annotator = current["is_annotator"] if is_annotator is None else is_annotator
                if effective_admin and effective_annotator:
                    raise ConflictError("An Annotator cannot be an Admin Hub; supply both role fields")
                if email is not None and current["cvat_user_id"] is None:
                    raise ConflictError("Thiết lập đăng nhập CVAT trước khi đặt email cho tài khoản này")
                if is_annotator:
                    owned = cursor.execute("SELECT dataset_id FROM datasets WHERE owner_id=%s LIMIT 1", (user_id,)).fetchone()
                    if owned is not None:
                        raise ConflictError("Transfer owned datasets before changing this account to Annotator")
                    if current["cvat_user_id"] is None:
                        raise ConflictError("Enable password login before changing this account to Annotator")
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
                        is_admin = COALESCE(%s, is_admin),
                        is_annotator = COALESCE(%s, is_annotator)
                    WHERE user_id = %s
                    """,
                    (display_name, is_admin, is_annotator, user_id),
                )
                account_changes: dict[str, object] = {}
                if is_admin is not None:
                    account_changes["is_admin"] = is_admin
                if email is not None:
                    account_changes["email"] = email.strip()
                if current["cvat_user_id"] is not None and account_changes:
                    configured_cvat().request("PATCH", f"dataset-hub/accounts/{current['cvat_user_id']}", account_changes)
    except UniqueViolation as error:
        raise ConflictError(f"user already exists: display_name={display_name!r}") from error


def disable_user(pool: ConnectionPool, user_id: UUID, recipient_id: UUID) -> None:
    """Vô hiệu hoá tài khoản và bàn giao mọi thứ nó đang giữ cho một admin.

    Hub commit TRƯỚC, CVAT PATCH SAU và nằm ngoài transaction. Hai hệ thống
    không chung transaction được, nên phải chọn hướng nghiêng khi đứt gánh giữa
    chừng: commit Hub trước thì `api_key_hash = NULL` có hiệu lực ngay, tức lần
    đứt gánh tệ nhất vẫn là một tài khoản đã mất sạch quyền ở Hub và còn chờ
    khoá ở CVAT — chứ không phải chiều ngược lại, CVAT đã dọn sạch task trong
    khi Hub vẫn coi người này hợp lệ.

    Vế còn lại là chạy lại được: hàm này KHÔNG từ chối một user đã disabled mà
    chưa khoá xong ở CVAT, nên admin bấm Xoá lần nữa là chạy tiếp đúng phần
    còn thiếu. Ghi nhận tiến độ bằng cvat_disabled_at, không suy ra từ
    disabled_at — PATCH có retry nội bộ nên một lần timeout hoàn toàn có thể
    đã kịp áp dụng bên CVAT.
    """
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            if user_id == recipient_id:
                raise ConflictError("cannot transfer an account to itself")
            recipient = cursor.execute(
                "SELECT cvat_user_id FROM users WHERE user_id = %s AND is_admin AND disabled_at IS NULL FOR UPDATE",
                (recipient_id,),
            ).fetchone()
            if recipient is None or recipient["cvat_user_id"] is None:
                raise ConflictError("receiving admin must be active and linked to CVAT")
            current = cursor.execute(
                "SELECT is_admin, is_annotator, disabled_at, cvat_disabled_at, cvat_user_id"
                " FROM users WHERE user_id = %s FOR UPDATE",
                (user_id,),
            ).fetchone()
            if current is None:
                raise NotFoundError(f"user does not exist: user_id={str(user_id)!r}")
            # Tài khoản chưa link CVAT không có phần việc bên kia, nên coi như
            # xong ngay — nếu không, guard dưới sẽ không bao giờ chạm tới nó và
            # lần bấm Xoá thứ hai trả 204 im lặng thay vì 409.
            needs_cvat = current["cvat_user_id"] is not None and current["cvat_disabled_at"] is None
            already_done = current["disabled_at"] is not None and not needs_cvat
            if already_done:
                raise ConflictError(f"user is already disabled: user_id={str(user_id)!r}")
            if current["disabled_at"] is None:
                if current["is_admin"]:
                    active_admins = cursor.execute(
                        "SELECT count(*) FROM users WHERE is_admin = TRUE AND disabled_at IS NULL"
                    ).fetchone()
                    if active_admins is None or active_admins["count"] <= 1:
                        raise ConflictError("cannot disable the last active admin")
                if current["is_annotator"]:
                    sole_datasets = cursor.execute(
                        """SELECT d.slug FROM workforce_team_drafts w
                        JOIN datasets d USING (dataset_id)
                        WHERE d.deleted_at IS NULL
                          AND w.configuration->'annotator_ids' ? %s
                          AND NOT EXISTS (
                              SELECT 1
                              FROM jsonb_array_elements_text(w.configuration->'annotator_ids') AS member(user_id)
                              JOIN users other ON other.user_id = member.user_id::uuid
                              WHERE other.user_id <> %s AND other.disabled_at IS NULL
                          )
                        ORDER BY d.slug""",
                        (str(user_id), user_id),
                    ).fetchall()
                    if sole_datasets:
                        slugs = ", ".join(row["slug"] for row in sole_datasets)
                        raise ConflictError(
                            "Không thể xoá annotator duy nhất của dataset đang hoạt động: "
                            f"{slugs}. Hãy thêm annotator thay thế trong tab Nhân sự trước khi xoá."
                        )
                    cursor.execute(
                        """UPDATE workforce_team_drafts
                        SET configuration = jsonb_set(
                            jsonb_set(configuration, '{annotator_ids}',
                                (configuration->'annotator_ids') - %s),
                            '{revision}', to_jsonb((configuration->>'revision')::integer + 1)),
                            updated_by = %s, updated_at = clock_timestamp()
                        WHERE configuration->'annotator_ids' ? %s
                          AND dataset_id IN (SELECT dataset_id FROM datasets WHERE deleted_at IS NULL)""",
                        (str(user_id), recipient_id, str(user_id)),
                    )
                cursor.execute("UPDATE datasets SET owner_id = %s WHERE owner_id = %s", (recipient_id, user_id))
                cursor.execute("DELETE FROM dataset_members WHERE user_id = %s", (user_id,))
                cursor.execute(
                    """
                    UPDATE users
                    SET disabled_at = clock_timestamp(),
                        api_key_hash = NULL,
                        -- chưa link CVAT thì không có gì để chờ bên kia
                        cvat_disabled_at = CASE WHEN cvat_user_id IS NULL
                            THEN clock_timestamp() ELSE cvat_disabled_at END
                    WHERE user_id = %s
                    """,
                    (user_id,),
                )
            cvat_user_id = current["cvat_user_id"]
            recipient_cvat_id = recipient["cvat_user_id"]
    # Hub đã commit ở đây: quyền truy cập đã bị cắt kể cả khi phần dưới hỏng.
    if not needs_cvat:
        return
    configured_cvat().request(
        "PATCH",
        f"dataset-hub/accounts/{cvat_user_id}",
        {"is_active": False, "transfer_to": recipient_cvat_id},
    )
    with pool.connection() as connection:
        connection.execute(
            "UPDATE users SET cvat_disabled_at = clock_timestamp() WHERE user_id = %s", (user_id,)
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
                  AND a.superseded_by IS NULL AND a.discarded_at IS NULL
            )
            """,
            (content_sha256, user_id, user_id),
        ).fetchone()
    return bool(row[0]) if row is not None else False


def is_annotator(pool: ConnectionPool, user_id: UUID) -> bool:
    with pool.connection() as connection:
        row = connection.execute("SELECT is_annotator FROM users WHERE user_id=%s", (user_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Account does not exist: user_id={user_id}")
    return row[0]


def annotator_ids(pool: ConnectionPool) -> list[int]:
    with pool.connection() as connection:
        rows = connection.execute("SELECT cvat_user_id FROM users WHERE is_annotator AND disabled_at IS NULL AND cvat_user_id IS NOT NULL").fetchall()
    return [row[0] for row in rows]
