from pathlib import Path

from storage_client.checkpoint import CheckpointConnector, FileRecord


def record(root: Path, relative_path: str, size_bytes: int, mtime_ns: int) -> FileRecord:
    return FileRecord(str(root), relative_path, root / relative_path, size_bytes, mtime_ns)


def test_inventory_resume_change_delete_and_context_isolation(tmp_path: Path) -> None:
    database = tmp_path / "checkpoint.sqlite3"
    root = tmp_path / "images"
    root.mkdir()
    connector = CheckpointConnector(database)
    first = connector.bind_context("https://hub-a", "dataset-a", str(root))
    second = connector.bind_context("https://hub-a", "dataset-b", str(root))
    assert first != second

    original = [record(root, "a.jpg", 10, 1), record(root, "nested/b.png", 20, 2)]
    connector.reset_inventory(first)
    connector.add_inventory(first, original)
    connector.finish_inventory(first)
    connector.mark_inventory_landed(first, [(original[0], "landing/a")])
    connector.mark_inventory_committed(first, [(original[0], "a" * 64)])
    assert connector.inventory_progress(first) == {
        "discovered_files": 2,
        "total_bytes": 30,
        "uploaded_files": 1,
        "uploaded_bytes": 10,
        "committed_files": 1,
        "failed_files": 0,
    }

    changed = [record(root, "a.jpg", 11, 3)]
    connector.reset_inventory(first)
    connector.add_inventory(first, changed)
    connector.finish_inventory(first)
    assert connector.inventory_progress(first)["discovered_files"] == 1
    assert connector.inventory_progress(first)["committed_files"] == 0
    assert connector.inventory_page(first, 10) == changed

    connector.reset_inventory(second)
    connector.add_inventory(second, original)
    connector.finish_inventory(second)
    assert connector.inventory_progress(second)["committed_files"] == 0
    connector.close()


def test_inventory_hash_lookup_preserves_requested_order(tmp_path: Path) -> None:
    connector = CheckpointConnector(tmp_path / "checkpoint.sqlite3")
    root = tmp_path / "images"
    context_key = connector.bind_context("https://hub", "dataset", str(root))
    records = [record(root, f"{index}.jpg", index, index) for index in range(1001)]
    connector.reset_inventory(context_key)
    connector.add_inventory(context_key, records)
    connector.finish_inventory(context_key)
    connector.mark_inventory_committed(
        context_key,
        [(item, f"{index:064x}") for index, item in enumerate(records)],
    )
    paths = [records[1000].relative_path, records[0].relative_path, records[900].relative_path]
    assert connector.inventory_hashes(context_key, paths) == [f"{1000:064x}", f"{0:064x}", f"{900:064x}"]
    connector.close()
