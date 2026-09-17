"""Check document grouping and persisted page order using isolated real PostgreSQL tables."""

from hashlib import sha256
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from storage_api.db.cvat import balanced_pending_assets, create_task, pending_assets, task_assets
from storage_api.errors import ConflictError
from storage_api.settings import load_settings


def test_document_assignment() -> None:
    url = load_settings().database_url
    schema = "document_assignment_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            with ConnectionPool(url, kwargs={"options": f"-c search_path={schema}"}, min_size=1, max_size=1) as pool:
                with pool.connection() as db:
                    db.execute("""CREATE TABLE image_aliases(alias_id uuid PRIMARY KEY, dataset_id uuid,
                        content_sha256 bytea, attrs jsonb, original_name text, superseded_by uuid, discarded_at timestamptz);
                        CREATE TABLE cvat_tasks(task_id bigint PRIMARY KEY, dataset_id uuid, task text, title text,
                            created_by text, archived bool NOT NULL DEFAULT false);
                        CREATE TABLE cvat_task_assets(task_id bigint, content_sha256 bytea, page_order integer,
                            PRIMARY KEY(task_id,content_sha256));""")
                dataset = uuid4()
                pages = [sha256(f"page-{index}".encode()).digest() for index in range(1201)]
                with pool.connection() as db, db.cursor() as cursor:
                    cursor.executemany("INSERT INTO image_aliases VALUES(%s,%s,%s,%s,%s,NULL,NULL)",
                        [(uuid4(), dataset, digest, Jsonb({"custom_source": {"document_id": "book", "page_index": index}}),
                            f"page-{index}.png") for index, digest in reversed(list(enumerate(pages)))])
                assert pending_assets(pool, dataset, "object-detection", 500) == pages
                assert balanced_pending_assets(pool, dataset, "object-detection", 3) == pages
                create_task(pool, 1, dataset, "object-detection", "book", "test", pages)
                assert task_assets(pool, 1) == pages
                assert pending_assets(pool, dataset, "object-detection", 500) == []
                with pool.connection() as db:
                    db.execute("DELETE FROM cvat_task_assets WHERE task_id=1 AND content_sha256=%s", (pages[-1],))
                try:
                    pending_assets(pool, dataset, "object-detection", 500)
                    raise AssertionError("Partially assigned document was split")
                except ConflictError as error:
                    assert "partially assigned" in str(error)
                with pool.connection() as db:
                    db.execute("UPDATE cvat_tasks SET archived=true")
                assert pending_assets(pool, dataset, "object-detection", 500) == pages
                with pool.connection() as db:
                    db.execute("INSERT INTO image_aliases VALUES(%s,%s,%s,%s,%s,NULL,NULL)",
                        (uuid4(), dataset, pages[0], Jsonb({"custom_source": {"document_id": "other", "page_index": 0}}), "duplicate.png"))
                try:
                    pending_assets(pool, dataset, "object-detection", 500)
                    raise AssertionError("Identical pages were silently dropped")
                except ConflictError as error:
                    assert "identical page content" in str(error)
                with pool.connection() as db:
                    db.execute("DELETE FROM image_aliases")
                    for index in range(4):
                        db.execute("INSERT INTO image_aliases VALUES(%s,%s,%s,%s,%s,NULL,NULL)",
                            (uuid4(), dataset, pages[index], Jsonb({"source_pdf": "same.pdf", "source_pdf_key": f"pdf/{index // 2}",
                                "page_index": index % 2}), f"page-{index}.png"))
                assert pending_assets(pool, dataset, "object-detection", 1) == pages[:2]
                create_task(pool, 2, dataset, "object-detection", "pdf", "test", pages[:2])
                assert pending_assets(pool, dataset, "object-detection", 1) == pages[2:4]
                with pool.connection() as db:
                    db.execute("UPDATE image_aliases SET attrs='{}'::jsonb")
                assert len(pending_assets(pool, dataset, "object-detection", 1)) == 1
                with pool.connection() as db, db.cursor() as cursor:
                    db.execute("DELETE FROM image_aliases")
                    cursor.executemany("INSERT INTO image_aliases VALUES(%s,%s,%s,'{}',%s,NULL,NULL)",
                        [(uuid4(), dataset, sha256(f"standalone-{index}".encode()).digest(), f"{index}.png") for index in range(2000)])
                assert len(balanced_pending_assets(pool, dataset, "object-detection", 3)) == 667
                batches = []
                for task_id in range(10, 14):
                    batch = pending_assets(pool, dataset, "object-detection", 500)
                    assert len(batch) == 500
                    create_task(pool, task_id, dataset, "object-detection", "batch", "test", batch)
                    batches.extend(batch)
                assert len(set(batches)) == 2000
                assert pending_assets(pool, dataset, "object-detection", 500) == []
                with pool.connection() as db, db.cursor() as cursor:
                    db.execute("DELETE FROM image_aliases")
                    cursor.executemany("INSERT INTO image_aliases VALUES(%s,%s,%s,%s,%s,NULL,NULL)",
                        [(uuid4(), dataset, sha256(f"document-page-{index}".encode()).digest(),
                            Jsonb({"custom_source": {"document_id": f"book-{index // 2:03}", "page_index": index % 2}}),
                            f"{index}.png") for index in range(60)])
                assert len(pending_assets(pool, dataset, "object-detection", 500)) == 60
                assert len(balanced_pending_assets(pool, dataset, "object-detection", 2)) == 30
                assert len(balanced_pending_assets(pool, dataset, "object-detection", 3)) == 20
                packed = pending_assets(pool, dataset, "object-detection", 5)
                assert len(packed) == 4
                create_task(pool, 99, dataset, "object-detection", "packed", "test", packed)
                assert len(pending_assets(pool, dataset, "object-detection", 500)) == 56
                assert len(balanced_pending_assets(pool, dataset, "object-detection", 2)) == 28
        finally:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


if __name__ == "__main__":
    test_document_assignment()
    print("PASS: 1201-page document kept intact, page order persisted, partial assignment rejected, duplicate identity rejected, archived tasks ignored, same-name PDFs separated, standalone capacity respected")
