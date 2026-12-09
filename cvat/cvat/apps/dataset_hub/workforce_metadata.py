"""Bound permission lookups without repeatedly resolving and connecting to PostgreSQL."""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache

import psycopg
from psycopg_pool import ConnectionPool
from storage_api.settings import load_settings


@cache
def workforce_metadata_pool() -> ConnectionPool:
    return ConnectionPool(load_settings().database_url, min_size=1, max_size=4,
        timeout=10, open=True, kwargs={"application_name": "cvat:workforce-metadata"},
        # Drop connections a Postgres restart closed instead of handing them out.
        check=ConnectionPool.check_connection)


@contextmanager
def metadata_connection() -> Iterator[psycopg.Connection]:
    if os.environ.get("CVAT_POSTGRES_APPLICATION_NAME") == "cvat:server":
        with workforce_metadata_pool().connection() as db:
            yield db
    else:
        # RQ opens connections after forking; it must not inherit a parent's pool.
        with psycopg.connect(load_settings().database_url, connect_timeout=5) as db:
            yield db
