import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FileRecord:
    source_root: str
    relative_path: str
    absolute_path: Path
    size_bytes: int
    mtime_ns: int


class CheckpointConnector:
    """Hai trạng thái: `landed` (byte đã lên landing) và `committed` (đã vào lake).

    Tách hai trạng thái là điều kiện để chạy lại sau khi chết giữa chừng mà
    không upload lại: file đã `landed` giữ nguyên landing_key và chỉ cần commit.
    """

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA synchronous=NORMAL")
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS landing_checkpoint (
                source_root   TEXT NOT NULL,
                relative_path TEXT NOT NULL,
                size_bytes    INTEGER NOT NULL,
                mtime_ns      INTEGER NOT NULL,
                landing_key   TEXT NOT NULL,
                batch_id      TEXT,
                content_sha256 TEXT,
                status        TEXT NOT NULL CHECK (status IN ('landed', 'committed')),
                updated_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (source_root, relative_path)
            )
            """
        )
        columns = {
            str(row[1])
            for row in self._connection.execute("PRAGMA table_info(landing_checkpoint)")
        }
        if "content_sha256" not in columns:
            self._connection.execute(
                "ALTER TABLE landing_checkpoint ADD COLUMN content_sha256 TEXT"
            )
        self._connection.commit()

    def close(self) -> None:
        self._connection.close()

    def committed_hash(
        self,
        source_root: str,
        relative_path: str,
        size_bytes: int,
        mtime_ns: int,
    ) -> str | None:
        row = self._connection.execute(
            """
            SELECT content_sha256 FROM landing_checkpoint
            WHERE source_root = ? AND relative_path = ?
              AND size_bytes = ? AND mtime_ns = ? AND status = 'committed'
            """,
            (source_root, relative_path, size_bytes, mtime_ns),
        ).fetchone()
        if row is None or row[0] is None:
            return None
        return str(row[0])

    def landed_keys(self, source_root: str, records: list[FileRecord]) -> dict[str, str]:
        rows = self._connection.execute(
            """
            SELECT relative_path, landing_key, size_bytes, mtime_ns
            FROM landing_checkpoint
            WHERE source_root = ? AND status = 'landed'
            """,
            (source_root,),
        ).fetchall()
        current = {
            record.relative_path: (record.size_bytes, record.mtime_ns) for record in records
        }
        return {
            str(row[0]): str(row[1])
            for row in rows
            if current.get(str(row[0])) == (int(row[2]), int(row[3]))
        }

    def mark_landed(self, entries: Iterable[tuple[FileRecord, str]]) -> None:
        self._connection.executemany(
            """
            INSERT INTO landing_checkpoint (
                source_root, relative_path, size_bytes, mtime_ns,
                landing_key, batch_id, status, updated_at
            ) VALUES (?, ?, ?, ?, ?, NULL, 'landed', CURRENT_TIMESTAMP)
            ON CONFLICT (source_root, relative_path) DO UPDATE SET
                size_bytes = excluded.size_bytes,
                mtime_ns = excluded.mtime_ns,
                landing_key = excluded.landing_key,
                batch_id = NULL,
                content_sha256 = NULL,
                status = 'landed',
                updated_at = CURRENT_TIMESTAMP
            """,
            [
                (
                    record.source_root,
                    record.relative_path,
                    record.size_bytes,
                    record.mtime_ns,
                    landing_key,
                )
                for record, landing_key in entries
            ],
        )
        self._connection.commit()

    def mark_committed(
        self,
        entries: Iterable[tuple[FileRecord, str]],
        batch_id: str,
    ) -> None:
        self._connection.executemany(
            """
            UPDATE landing_checkpoint
            SET status = 'committed', batch_id = ?, content_sha256 = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE source_root = ? AND relative_path = ?
            """,
            [
                (batch_id, content_sha256, record.source_root, record.relative_path)
                for record, content_sha256 in entries
            ],
        )
        self._connection.commit()
