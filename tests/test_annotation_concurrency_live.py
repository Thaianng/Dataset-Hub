"""Run inside a disposable native database with the production Django settings."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")

import django

django.setup()

from django.db import connection
from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.testclient import TestClient

from cvat.apps.dataset_hub.workforce_capacity import annotation_transaction, capacity_transaction
from cvat.apps.dataset_hub.workforce_metadata import metadata_connection, workforce_metadata_pool
from cvat.apps.engine.models import Task
from storage_api.native_database import NativeDatabaseRoute, close_native_connections, native_database_call


def test_annotation_concurrency() -> None:
    assert connection.settings_dict["NAME"].startswith(("annotation_load_cvat_", "partner_review_cvat_test"))
    tasks = [Task.objects.create(name="Independent annotation lock") for _ in range(2)]
    close_native_connections()
    first, second, exclusive = Event(), Event(), Event()
    release_first, release_second = Event(), Event()

    @native_database_call
    def edit(task_id: int, entered: Event, release: Event) -> None:
        with annotation_transaction():
            Task.objects.select_for_update().get(pk=task_id)
            entered.set()
            assert release.wait(5), "Annotation lock test did not release its editor"

    @native_database_call
    def assign() -> None:
        with capacity_transaction():
            exclusive.set()

    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            one = pool.submit(edit, tasks[0].pk, first, release_first)
            two = pool.submit(edit, tasks[1].pk, second, release_second)
            assert first.wait(5) and second.wait(5), "Different tasks still serialize globally"
            assignment = pool.submit(assign)
            assert not exclusive.wait(0.2), "Assignment crossed an active annotation transaction"
            release_first.set()
            one.result()
            assert not exclusive.wait(0.2), "Assignment crossed the second active editor"
            release_second.set()
            two.result()
            assignment.result()
            assert exclusive.is_set()
        first.clear()
        second.clear()
        release_first.clear()
        release_second.set()
        with ThreadPoolExecutor(max_workers=2) as pool:
            one = pool.submit(edit, tasks[0].pk, first, release_first)
            assert first.wait(5)
            two = pool.submit(edit, tasks[0].pk, second, release_second)
            assert not second.wait(0.2), "Save/review transactions on one task overlapped"
            release_first.set()
            one.result()
            two.result()
            assert second.is_set()
    finally:
        release_first.set()
        release_second.set()
        Task.objects.filter(pk__in=[task.pk for task in tasks]).delete()
        close_native_connections()
    print("PASS: independent tasks overlap; assignment/restore/release barrier and same-task serialization remain intact")


def test_fastapi_native_connection_lifecycle() -> None:
    assert connection.settings_dict["NAME"].startswith(("annotation_load_cvat_", "partner_review_cvat_test"))
    close_native_connections()
    router = APIRouter(route_class=NativeDatabaseRoute)

    @router.get("/database")
    def read_database() -> int:
        return Task.objects.count()

    @router.get("/database-error")
    def database_error() -> None:
        Task.objects.count()
        raise HTTPException(409, "Intentional database lifecycle test")

    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        for _ in range(20):
            assert client.get("/database").status_code == 200
            assert client.get("/database-error").status_code == 409
            native_pool = connection.pool
            assert native_pool is not None, "Run with CVAT_POSTGRES_APPLICATION_NAME=cvat:server"
            stats = native_pool.get_stats()
            assert stats["pool_available"] == stats["pool_size"], stats
    print("PASS: real FastAPI success and exception paths return every native connection to the pool")


def test_permission_connection_budget() -> None:
    assert connection.settings_dict["NAME"].startswith(("annotation_load_cvat_", "partner_review_cvat_test"))
    assert os.environ["CVAT_POSTGRES_APPLICATION_NAME"] == "cvat:server"
    pool = workforce_metadata_pool()
    pool.wait(timeout=10)

    def read_database(index: int) -> tuple[str, int]:
        with metadata_connection() as db:
            return db.execute("SELECT current_database(), pg_backend_pid()").fetchone()

    try:
        with ThreadPoolExecutor(max_workers=20) as executor:
            rows = list(executor.map(read_database, range(200)))
        assert all(name.startswith(("annotation_load_metadata_", "partner_review_metadata_test")) for name, _ in rows)
        assert len({pid for _, pid in rows}) <= 4
        assert pool.get_stats()["requests_waiting"] == 0
    finally:
        pool.close()
        workforce_metadata_pool.cache_clear()
    print("PASS: 200 real permission queries from 20 threads reuse at most four metadata connections")


if __name__ == "__main__":
    test_annotation_concurrency()
    test_fastapi_native_connection_lifecycle()
    test_permission_connection_budget()
