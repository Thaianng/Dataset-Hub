"""Short-lived personal tokens for the MCP endpoint.

People who may edit a dataset create them on their profile page, so they can connect Claude without an
administrator issuing a permanent API key. A token opens /v1/mcp only, lasts seven days, can be revoked,
and acts with exactly the owner's dataset and CVAT permissions. Annotator accounts cannot create or use them.
"""

import secrets
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

from psycopg_pool import ConnectionPool
from storage_api.auth import CurrentUser, hash_api_key

MCP_TOKEN_PREFIX = "dhmcp_"
TOKEN_LIFETIME = timedelta(days=7)
MAX_ACTIVE_TOKENS = 5
LAST_USED_RESOLUTION = timedelta(minutes=5)

# A Hub administrator, a dataset owner or an editor of at least one dataset; never an annotator account.
ELIGIBLE = """u.disabled_at IS NULL AND NOT u.is_annotator AND (u.is_admin
    OR EXISTS (SELECT 1 FROM datasets d WHERE d.owner_id = u.user_id)
    OR EXISTS (SELECT 1 FROM dataset_members m WHERE m.user_id = u.user_id AND m.role = 'editor'))"""


def eligible(pool: ConnectionPool, user_id: UUID) -> bool:
    with pool.connection() as conn:
        return conn.execute(f"SELECT 1 FROM users u WHERE u.user_id=%s AND {ELIGIBLE}", (user_id,)).fetchone() is not None


def listed(pool: ConnectionPool, user_id: UUID) -> list[dict[str, Any]]:
    with pool.connection() as conn:
        rows = conn.execute("""SELECT token_id, label, created_at, expires_at, last_used_at FROM mcp_tokens
            WHERE user_id=%s AND revoked_at IS NULL AND expires_at > clock_timestamp() ORDER BY created_at DESC""",
            (user_id,)).fetchall()
    return [{"token_id": row[0], "label": row[1], "created_at": row[2], "expires_at": row[3], "last_used_at": row[4]}
            for row in rows]


def create(pool: ConnectionPool, user_id: UUID, label: str) -> tuple[dict[str, Any], str]:
    """Issue one token; the raw value is returned once and only its hash is stored."""
    raw = MCP_TOKEN_PREFIX + secrets.token_urlsafe(32)
    token_id = uuid4()
    with pool.connection() as conn, conn.transaction():
        conn.execute("SELECT 1 FROM users WHERE user_id=%s FOR UPDATE", (user_id,))
        active = conn.execute("""SELECT count(*) FROM mcp_tokens WHERE user_id=%s AND revoked_at IS NULL
            AND expires_at > clock_timestamp()""", (user_id,)).fetchone()[0]
        if active >= MAX_ACTIVE_TOKENS:
            raise ValueError(f"At most {MAX_ACTIVE_TOKENS} MCP tokens can be active; revoke one first")
        row = conn.execute("""INSERT INTO mcp_tokens(token_id, user_id, token_hash, label, expires_at)
            VALUES (%s, %s, %s, %s, clock_timestamp() + %s) RETURNING created_at, expires_at""",
            (token_id, user_id, hash_api_key(raw), label, TOKEN_LIFETIME)).fetchone()
    return {"token_id": token_id, "label": label, "created_at": row[0], "expires_at": row[1], "last_used_at": None}, raw


def revoke(pool: ConnectionPool, user_id: UUID, token_id: UUID) -> bool:
    with pool.connection() as conn:
        return conn.execute("""UPDATE mcp_tokens SET revoked_at=clock_timestamp() WHERE token_id=%s AND user_id=%s
            AND revoked_at IS NULL""", (token_id, user_id)).rowcount == 1


def resolve(pool: ConnectionPool, raw: str) -> CurrentUser | None:
    """The token's owner while the token is live and the owner may still edit some dataset."""
    with pool.connection() as conn:
        row = conn.execute(f"""SELECT t.token_id, u.user_id, u.display_name, u.is_admin,
                t.last_used_at IS NULL OR t.last_used_at < clock_timestamp() - %s
            FROM mcp_tokens t JOIN users u ON u.user_id = t.user_id
            WHERE t.token_hash=%s AND t.revoked_at IS NULL AND t.expires_at > clock_timestamp() AND {ELIGIBLE}""",
            (LAST_USED_RESOLUTION, hash_api_key(raw))).fetchone()
        if row is None:
            return None
        if row[4]:
            conn.execute("UPDATE mcp_tokens SET last_used_at=clock_timestamp() WHERE token_id=%s", (row[0],))
    return CurrentUser(user_id=row[1], display_name=row[2], is_admin=row[3])
