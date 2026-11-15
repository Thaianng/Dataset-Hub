"""Exercise draft persistence on real PostgreSQL inside a rolled-back schema.

Run with WORKFORCE_TEST_DATABASE_URL set, or inside the CVAT server where
storage_api.settings provides the connection. No existing rows are modified.
"""

import os
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from psycopg import sql
from pydantic import ValidationError

from storage_api.db import workforce_planning as store
from storage_api.errors import ConflictError
from storage_api.workforce_planning import AllocationJob, QuotaDraft, TeamDraft, WorkerLoad, plan_assignments, plan_eligible_assignments


def test_allocation() -> None:
    first, second = UUID(int=1), UUID(int=2)
    workers = [WorkerLoad(user_id=first, active_jobs=1, active_images=900),
        WorkerLoad(user_id=second, active_jobs=0, active_images=0)]
    before = [worker.model_dump() for worker in workers]
    jobs = [AllocationJob(id=index, images=100) for index in range(5)]
    result = plan_assignments(jobs, workers, 2)
    assert [item.assignee_id for item in result] == [second, second, first, None, None]
    assert [worker.model_dump() for worker in workers] == before
    assert result == plan_assignments(list(reversed(jobs)), list(reversed(workers)), 2)
    assert all(item.reason == "quota_full" for item in plan_assignments(jobs, [], 2))
    restricted = plan_eligible_assignments(jobs[:2], workers, 2, {0: {second}, 1: {first, second}}, {})
    assert [item.assignee_id for item in restricted] == [first, None]
    limited = plan_eligible_assignments(jobs[:3], workers, 10, {}, {first: 999, second: 200})
    assert [item.assignee_id for item in limited] == [second, second, None]
    assert plan_eligible_assignments(jobs[:1], workers, 10, {}, {first: 0, second: 0})[0].assignee_id is None
    assert plan_eligible_assignments(jobs[:1], workers, 10, {}, {first: 1000, second: 0})[0].assignee_id == first
    many = plan_assignments([AllocationJob(id=index, images=1) for index in range(1000)],
        [WorkerLoad(user_id=UUID(int=index + 1), active_jobs=0, active_images=0) for index in range(100)], 10)
    assert all(item.assignee_id is not None for item in many)
    assert all(sum(item.assignee_id == UUID(int=index + 1) for item in many) == 10 for index in range(100))


def test_persistence() -> None:
    database_url = os.environ.get("WORKFORCE_TEST_DATABASE_URL")
    if database_url is None:
        from storage_api.settings import load_settings
        database_url = load_settings().database_url
    schema = "workforce_check_" + uuid4().hex
    with psycopg.connect(database_url) as connection:
        with connection.transaction(force_rollback=True):
            connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
            connection.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(schema)))
            connection.execute("CREATE TABLE users(user_id uuid PRIMARY KEY, display_name text, cvat_user_id bigint, is_annotator bool, is_admin bool, disabled_at timestamptz)")
            connection.execute("CREATE TABLE datasets(dataset_id uuid PRIMARY KEY, owner_id uuid)")
            connection.execute("CREATE TABLE dataset_members(dataset_id uuid, user_id uuid, role text, added_by uuid, workforce_grant bool, PRIMARY KEY(dataset_id,user_id))")
            schema_text = Path(store.__file__).parents[1].joinpath("schema.sql").read_text()
            connection.execute(schema_text[schema_text.index("-- Preparation only: drafts"):schema_text.index("CREATE TABLE IF NOT EXISTS cvat_provision_runs")])
            manager, reviewer, annotator, dataset = [uuid4() for _ in range(4)]
            for index, person in enumerate([manager, reviewer, annotator]):
                connection.execute("INSERT INTO users VALUES(%s,%s,%s,%s,false,NULL)", (person, str(person), index + 1, index == 2))
            connection.execute("INSERT INTO datasets VALUES(%s,%s)", (dataset,manager))
            assert store.team(connection, dataset) is None and store.quota(connection) is None
            draft = TeamDraft(revision=0, manager_id=manager, reviewer_ids=[reviewer], annotator_ids=[annotator])
            saved = store.save_team(connection, dataset, draft, manager)
            assert saved.revision == 1 and store.team(connection, dataset) == saved
            try:
                store.save_team(connection, dataset, draft, manager)
                raise AssertionError("Stale team revision was accepted")
            except ConflictError:
                pass
            quota = store.save_quota(connection, QuotaDraft(revision=0, max_active_jobs=2, max_rejections_per_unit=3), manager)
            assert quota.revision == 1 and store.quota(connection) == quota
            try:
                store.save_quota(connection, QuotaDraft(revision=0, max_active_jobs=5, max_rejections_per_unit=3), manager)
                raise AssertionError("Stale quota revision was accepted")
            except ConflictError:
                pass
            connection.execute("UPDATE users SET disabled_at=now() WHERE user_id=%s", (annotator,))
            try:
                store.save_team(connection, dataset, saved, manager)
                raise AssertionError("Disabled member was accepted")
            except ValueError:
                pass
            assert store.team(connection, dataset) == saved
            assert len(store.people(connection)) == 2
            combined = TeamDraft(revision=0, manager_id=manager, reviewer_ids=[manager], annotator_ids=[annotator])
            assert combined.reviewer_ids == [manager]
            try:
                TeamDraft(revision=0, manager_id=manager, reviewer_ids=[reviewer], annotator_ids=[manager])
                raise AssertionError("Manager was accepted as annotator")
            except ValidationError:
                pass
    with psycopg.connect(database_url) as connection:
        assert connection.execute("SELECT 1 FROM pg_namespace WHERE nspname=%s", (schema,)).fetchone() is None


if __name__ == "__main__":
    test_allocation()
    test_persistence()
    print("PASS: quota capacity, deterministic balancing, 1000 jobs, no input mutations, real PostgreSQL persistence, stale revisions, inactive members, manager/reviewer overlap, rollback cleanup")
