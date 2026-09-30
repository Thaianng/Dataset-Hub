"""Check schema replay against PostgreSQL without changing persistent data."""
import os
from uuid import uuid4

import psycopg
from psycopg import sql
import pytest

from storage_api.database import DatabaseConnector


def test_schema_revision_skips_unchanged_ddl() -> None:
    url = os.environ.get('DATABASE_URL')
    if not url:
        pytest.skip('DATABASE_URL is required for the PostgreSQL integration check')
    schema_name = 'schema_revision_test_' + uuid4().hex
    database = DatabaseConnector(url, 1, 1)
    with psycopg.connect(url) as connection:
        connection.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema_name)))
        connection.execute(sql.SQL('SET LOCAL search_path TO {}').format(sql.Identifier(schema_name)))
        schema = 'CREATE TABLE sample(value integer); INSERT INTO sample VALUES (7);'
        database._ensure_schema(connection, schema)
        database._ensure_schema(connection, schema)
        assert connection.execute('SELECT value FROM sample').fetchall() == [(7,)]
        changed = 'ALTER TABLE sample ADD COLUMN label text;'
        database._ensure_schema(connection, changed)
        database._ensure_schema(connection, changed)
        assert connection.execute('SELECT value,label FROM sample').fetchall() == [(7, None)]
        connection.rollback()
