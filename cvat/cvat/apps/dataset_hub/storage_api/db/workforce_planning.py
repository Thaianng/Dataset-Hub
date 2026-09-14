"""Persist workforce drafts with optimistic revisions and active-account checks."""

from uuid import UUID

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from storage_api.errors import ConflictError
from storage_api.workforce_planning import QuotaDraft, TeamDraft, TeamPerson


def people(connection: Connection) -> list[TeamPerson]:
    with connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute("""SELECT user_id AS id, display_name AS name,
            cvat_user_id AS cvat_id, is_annotator AS annotator_only, is_admin FROM users
            WHERE disabled_at IS NULL AND cvat_user_id IS NOT NULL ORDER BY display_name""").fetchall()
    return [TeamPerson.model_validate(row) for row in rows]


def team(connection: Connection, dataset_id: UUID) -> TeamDraft | None:
    row = connection.execute("SELECT configuration FROM workforce_team_drafts WHERE dataset_id=%s", (dataset_id,)).fetchone()
    return TeamDraft.model_validate(row[0]) if row else None


def quota(connection: Connection) -> QuotaDraft | None:
    row = connection.execute("SELECT configuration FROM workforce_quota_draft WHERE singleton=true").fetchone()
    return QuotaDraft.model_validate(row[0]) if row else None


def save_team(connection: Connection, dataset_id: UUID, draft: TeamDraft, actor: UUID) -> TeamDraft:
    ids = [draft.manager_id, *draft.reviewer_ids, *draft.annotator_ids]
    rows = connection.execute("""SELECT user_id, is_annotator FROM users
        WHERE user_id=ANY(%s) AND disabled_at IS NULL AND cvat_user_id IS NOT NULL
        ORDER BY user_id FOR SHARE""", (ids,)).fetchall()
    valid = dict(rows)
    if set(ids) != set(valid):
        raise ValueError("All team members must be active accounts linked to CVAT")
    if valid[draft.manager_id]:
        raise ValueError("Dataset manager must be a Hub account")
    saved = draft.model_copy(update={"revision": draft.revision + 1})
    if draft.revision == 0:
        row = connection.execute("""INSERT INTO workforce_team_drafts(dataset_id,configuration,updated_by)
            VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING dataset_id""",
            (dataset_id, Jsonb(saved.model_dump(mode="json")), actor)).fetchone()
    else:
        row = connection.execute("""UPDATE workforce_team_drafts SET configuration=%s,
            updated_by=%s, updated_at=clock_timestamp() WHERE dataset_id=%s
            AND (configuration->>'revision')::int=%s RETURNING dataset_id""",
            (Jsonb(saved.model_dump(mode="json")), actor, dataset_id, draft.revision)).fetchone()
    if row is None:
        raise ConflictError("Team configuration changed. Reload before saving your edits.")
    readers = [person for person in [draft.manager_id, *draft.reviewer_ids] if not valid[person]]
    connection.execute("DELETE FROM dataset_members WHERE dataset_id=%s AND workforce_grant AND NOT (user_id=ANY(%s))", (dataset_id, readers))
    for person in readers:
        connection.execute("""INSERT INTO dataset_members(dataset_id,user_id,role,added_by,workforce_grant)
            SELECT dataset_id,%s,'viewer',%s,true FROM datasets WHERE dataset_id=%s AND owner_id<>%s
            ON CONFLICT DO NOTHING""", (person, actor, dataset_id, person))
    return saved


def save_quota(connection: Connection, draft: QuotaDraft, actor: UUID) -> QuotaDraft:
    saved = draft.model_copy(update={"revision": draft.revision + 1})
    if draft.revision == 0:
        row = connection.execute("""INSERT INTO workforce_quota_draft(singleton,configuration,updated_by)
            VALUES(true,%s,%s) ON CONFLICT DO NOTHING RETURNING singleton""",
            (Jsonb(saved.model_dump(mode="json")), actor)).fetchone()
    else:
        row = connection.execute("""UPDATE workforce_quota_draft SET configuration=%s,
            updated_by=%s, updated_at=clock_timestamp() WHERE singleton=true
            AND (configuration->>'revision')::int=%s RETURNING singleton""",
            (Jsonb(saved.model_dump(mode="json")), actor, draft.revision)).fetchone()
    if row is None:
        raise ConflictError("Global quota changed. Reload before saving your edits.")
    return saved
