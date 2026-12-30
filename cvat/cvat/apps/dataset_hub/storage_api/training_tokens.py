"""Short-lived credentials a training job uses to download its pinned data as the admin who started it.

Hub keeps only hashes of personal API keys, so the admin's own key cannot be handed to the job.
A run token instead acts as that admin, reads only the plan's dataset/version pairs through the
routes the CLI download needs, expires, and is revoked once the job finishes.
"""

import re
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from storage_api.auth import CurrentUser, hash_api_key

RUN_TOKEN_PREFIX = "dhrun_"
RUN_TOKEN_TTL = timedelta(hours=12)

Pair = tuple[UUID, str]

_UUID = r"(?P<dataset>[0-9a-fA-F-]{36})"
# Exactly what `dataset-hub download --version` calls, plus the CLI wheel the job installs.
_ALLOWED = (
    ("GET", re.compile(r"/v1/client/python")),
    ("GET", re.compile(rf"/v1/datasets/{_UUID}")),
    ("GET", re.compile(rf"/v1/datasets/{_UUID}/versions")),
    ("GET", re.compile(rf"/v1/datasets/{_UUID}/versions/(?P<version>[^/]+)/members")),
    ("GET", re.compile(rf"/v1/datasets/{_UUID}/versions/(?P<version>[^/]+)/manifest")),
    # The body names the dataset; require_owner enforces dataset_scope on it.
    ("POST", re.compile(r"/v1/annotation-sets/search")),
)


def issue_run_token(pool: ConnectionPool, plan_id: UUID, user_id: UUID, pairs: list[Pair]) -> str:
    raw = RUN_TOKEN_PREFIX + secrets.token_urlsafe(32)
    expires_at = datetime.now(UTC) + RUN_TOKEN_TTL
    with pool.connection() as conn:
        # One live token per plan: starting again invalidates the previous job's credential.
        conn.execute("UPDATE training_run_tokens SET revoked_at=clock_timestamp() WHERE plan_id=%s AND revoked_at IS NULL",
            (plan_id,))
        conn.execute("INSERT INTO training_run_tokens(token_hash, plan_id, user_id, sources, expires_at) "
            "VALUES (%s, %s, %s, %s, %s)", (hash_api_key(raw), plan_id, user_id,
            Jsonb([{"dataset_id": str(dataset), "version": version} for dataset, version in pairs]), expires_at))
    return raw


def revoke_run_tokens(pool: ConnectionPool, plan_id: UUID) -> None:
    with pool.connection() as conn:
        conn.execute("UPDATE training_run_tokens SET revoked_at=clock_timestamp() WHERE plan_id=%s AND revoked_at IS NULL",
            (plan_id,))


def resolve_run_token(pool: ConnectionPool, raw: str) -> tuple[CurrentUser, frozenset[Pair]] | None:
    """None when the token is unknown, expired, revoked, or its admin was disabled or demoted."""
    with pool.connection() as conn:
        row = conn.execute(
            """
            SELECT u.user_id, u.display_name, u.is_admin, t.sources
            FROM training_run_tokens t JOIN users u ON u.user_id = t.user_id
            WHERE t.token_hash = %s AND t.revoked_at IS NULL AND t.expires_at > clock_timestamp()
              AND u.disabled_at IS NULL AND u.is_admin AND NOT u.is_annotator
            """, (hash_api_key(raw),)).fetchone()
    if row is None:
        return None
    pairs = frozenset((UUID(item["dataset_id"]), item["version"]) for item in row[3])
    user = CurrentUser(user_id=row[0], display_name=row[1], is_admin=row[2],
        dataset_scope=frozenset(dataset for dataset, _ in pairs))
    return user, pairs


def run_token_allows(method: str, path: str, pairs: frozenset[Pair]) -> bool:
    datasets = {dataset for dataset, _ in pairs}
    for allowed_method, pattern in _ALLOWED:
        match = pattern.fullmatch(path)
        if method != allowed_method or match is None:
            continue
        groups = match.groupdict()
        if "dataset" not in groups:
            return True
        try:
            dataset = UUID(groups["dataset"])
        except ValueError:
            return False
        if "version" in groups:
            return (dataset, groups["version"]) in pairs
        return dataset in datasets
    return False
