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
                            created_by text, label_tasks text[], archived bool NOT NULL DEFAULT false);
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
                create_task(pool, 1, dataset, "object-detection", "book", "test", pages, ["object-detection"])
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
                with pool.connection() as db, db.cursor() as cursor:
                    cursor.executemany("INSERT INTO image_aliases VALUES(%s,%s,%s,%s,%s,NULL,NULL)",
                        [(uuid4(), dataset, digest,
                            Jsonb({"custom_source": {"document_id": "book-copy", "page_index": index}}),
                            f"copy-{index}.png") for index, digest in enumerate(pages)])
                    db.execute("INSERT INTO image_aliases VALUES(%s,%s,%s,%s,%s,NULL,NULL)",
                        (uuid4(), dataset, pages[0],
                            Jsonb({"custom_source": {"document_id": "book", "page_index": 0}}), "page-0.png"))
                    db.execute("INSERT INTO image_aliases VALUES(%s,%s,%s,'{}',%s,NULL,NULL)",
                        (uuid4(), dataset, pages[0], "standalone-copy.png"))
                assert pending_assets(pool, dataset, "object-detection", 500) == pages
                assert balanced_pending_assets(pool, dataset, "object-detection", 10) == pages
                repeated = uuid4()
                with pool.connection() as db:
                    db.execute("INSERT INTO image_aliases VALUES(%s,%s,%s,%s,%s,NULL,NULL)",
                        (repeated, dataset, pages[0],
                            Jsonb({"custom_source": {"document_id": "book", "page_index": len(pages)}}), "repeated.png"))
                try:
                    balanced_pending_assets(pool, dataset, "object-detection", 1)
                    raise AssertionError("A repeated page position was silently dropped")
                except ConflictError as error:
                    assert "identical page content" in str(error)
                with pool.connection() as db:
                    db.execute("DELETE FROM image_aliases WHERE alias_id=%s", (repeated,))
                    db.execute("UPDATE image_aliases SET attrs=jsonb_set(attrs,'{custom_source,page_index}', '9') "
                        "WHERE attrs->'custom_source'->>'document_id'='book-copy' AND content_sha256=%s", (pages[0],))
                try:
                    pending_assets(pool, dataset, "object-detection", 500)
                    raise AssertionError("Incompatible document page positions were merged")
                except ConflictError as error:
                    assert "identical page content" in str(error)
                with pool.connection() as db:
                    db.execute("UPDATE image_aliases SET attrs=jsonb_set(attrs,'{custom_source,page_index}', '0') "
                        "WHERE attrs->'custom_source'->>'document_id'='book-copy' AND content_sha256=%s", (pages[0],))
                with pool.connection() as db:
                    db.execute("INSERT INTO image_aliases VALUES(%s,%s,%s,%s,%s,NULL,NULL)",
                        (uuid4(), dataset, pages[0], Jsonb({"custom_source": {"document_id": "other", "page_index": 0}}), "duplicate.png"))
                try:
                    pending_assets(pool, dataset, "object-detection", 500)
                    raise AssertionError("Identical pages were silently dropped")
                except ConflictError as error:
                    assert "identical page content" in str(error)
                with pool.connection() as db, db.cursor() as cursor:
                    db.execute("DELETE FROM image_aliases")
                    copies = [sha256(f"single-page-{index}".encode()).digest() for index in range(12)]
                    cursor.executemany("INSERT INTO image_aliases VALUES(%s,%s,%s,%s,%s,NULL,NULL)",
                        [(uuid4(), dataset, digest, Jsonb({"custom_source": {
                            "document_id": f"{source}/{index}", "page_index": 0, "page_count": 1}}),
                            f"{source}/{index}.png") for source in ("data", "copenai")
                            for index, digest in enumerate(copies)])
                assert set(pending_assets(pool, dataset, "object-detection", 500)) == set(copies)
                single_batch = balanced_pending_assets(pool, dataset, "object-detection", 3)
                assert len(single_batch) == 4
                create_task(pool, 100, dataset, "object-detection", "copies", "test", single_batch, ["object-detection"])
                assert len(pending_assets(pool, dataset, "object-detection", 500)) == 8
                with pool.connection() as db:
                    db.execute("DELETE FROM image_aliases")
                    for index in range(4):
                        db.execute("INSERT INTO image_aliases VALUES(%s,%s,%s,%s,%s,NULL,NULL)",
                            (uuid4(), dataset, pages[index], Jsonb({"source_pdf": "same.pdf", "source_pdf_key": f"pdf/{index // 2}",
                                "page_index": index % 2}), f"page-{index}.png"))
                assert pending_assets(pool, dataset, "object-detection", 1) == pages[:2]
                create_task(pool, 2, dataset, "object-detection", "pdf", "test", pages[:2], ["object-detection"])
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
                    create_task(pool, task_id, dataset, "object-detection", "batch", "test", batch, ["object-detection"])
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
                create_task(pool, 99, dataset, "object-detection", "packed", "test", packed, ["object-detection"])
                assert len(pending_assets(pool, dataset, "object-detection", 500)) == 56
                assert len(balanced_pending_assets(pool, dataset, "object-detection", 2)) == 28
        finally:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


if __name__ == "__main__":
    test_document_assignment()
    print("PASS: Exact document copies deduplicated, 1201-page order retained, merged single-page copies balanced, "
        "repeated or incompatible positions rejected, partial assignments rejected, archived tasks ignored, "
        "same-name PDFs separated, standalone capacity respected")


def test_pending_batches_match_one_batch_at_a_time() -> None:
    """Choosing many batches in one pass gives exactly what assigning them one by one would."""
    from storage_api.db.cvat import pending_batches

    url = load_settings().database_url
    schema = "pending_batches_" + uuid4().hex
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            with ConnectionPool(url, kwargs={"options": f"-c search_path={schema}"}, min_size=1, max_size=1) as pool:
                with pool.connection() as db, db.cursor() as cursor:
                    db.execute("""CREATE TABLE image_aliases(alias_id uuid PRIMARY KEY, dataset_id uuid,
                        content_sha256 bytea, attrs jsonb, original_name text, superseded_by uuid, discarded_at timestamptz);
                        CREATE TABLE cvat_tasks(task_id bigint PRIMARY KEY, dataset_id uuid, task text, title text,
                            created_by text, label_tasks text[], archived bool NOT NULL DEFAULT false);
                        CREATE TABLE cvat_task_assets(task_id bigint, content_sha256 bytea, page_order integer,
                            PRIMARY KEY(task_id,content_sha256));""")
                    dataset = uuid4()
                    rows = []
                    # Documents of 1-13 pages (some larger than a job), interleaved with standalone images.
                    for document in range(40):
                        for page in range(document % 14 + 1):
                            rows.append((uuid4(), dataset, sha256(f"doc-{document}-{page}".encode()).digest(),
                                Jsonb({"custom_source": {"document_id": f"doc-{document}", "page_index": page}}), f"doc-{document}/{page}.png"))
                        rows.append((uuid4(), dataset, sha256(f"single-{document}".encode()).digest(), Jsonb({}), f"single-{document}.png"))
                    cursor.executemany("INSERT INTO image_aliases VALUES(%s,%s,%s,%s,%s,NULL,NULL)", rows)
                # Some work is already assigned.
                first = pending_assets(pool, dataset, "object-detection", 10)
                create_task(pool, 1, dataset, "object-detection", "first", "test", first, ["object-detection"])

                planned = pending_batches(pool, dataset, "object-detection", 10, 1000)
                assert pending_batches(pool, dataset, "object-detection", 10, 3) == planned[:3]
                assert pending_batches(pool, dataset, "object-detection", 10, 0) == []
                one_by_one = []
                task_id = 2
                while batch := pending_assets(pool, dataset, "object-detection", 10):
                    one_by_one.append(batch)
                    create_task(pool, task_id, dataset, "object-detection", "next", "test", batch, ["object-detection"])
                    task_id += 1
                assert planned == one_by_one
                assert any(len(batch) > 10 for batch in planned)  # an oversized document stays whole
                assert pending_batches(pool, dataset, "object-detection", 10, 5) == []
        finally:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
