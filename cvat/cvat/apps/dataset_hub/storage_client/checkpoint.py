import sqlite3
import hashlib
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
        self._connection.execute("PRAGMA foreign_keys=ON")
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
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS upload_context (
                context_key TEXT PRIMARY KEY,
                api_url TEXT NOT NULL,
                dataset_id TEXT NOT NULL,
                source_root TEXT NOT NULL,
                session_id TEXT,
                scan_complete INTEGER NOT NULL DEFAULT 0 CHECK(scan_complete IN (0,1)),
                scan_generation INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        self._connection.execute(
            """
            CREATE TABLE IF NOT EXISTS upload_inventory (
                context_key TEXT NOT NULL REFERENCES upload_context(context_key) ON DELETE CASCADE,
                relative_path TEXT NOT NULL,
                absolute_path TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                mtime_ns INTEGER NOT NULL,
                landing_key TEXT,
                content_sha256 TEXT,
                status TEXT NOT NULL CHECK(status IN ('pending','landed','committed','failed')),
                error TEXT,
                scan_generation INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(context_key, relative_path)
            )
            """
        )
        self._connection.execute(
            "CREATE INDEX IF NOT EXISTS upload_inventory_status_idx ON upload_inventory(context_key,status,relative_path)"
        )
        context_columns = {
            str(row[1]) for row in self._connection.execute("PRAGMA table_info(upload_context)")
        }
        if "scan_generation" not in context_columns:
            self._connection.execute(
                "ALTER TABLE upload_context ADD COLUMN scan_generation INTEGER NOT NULL DEFAULT 0"
            )
        inventory_columns = {
            str(row[1]) for row in self._connection.execute("PRAGMA table_info(upload_inventory)")
        }
        if "scan_generation" not in inventory_columns:
            self._connection.execute(
                "ALTER TABLE upload_inventory ADD COLUMN scan_generation INTEGER NOT NULL DEFAULT 0"
            )
        self._connection.execute("DROP TABLE IF EXISTS upload_inventory_seen")
        columns = {
            str(row[1])
            for row in self._connection.execute("PRAGMA table_info(landing_checkpoint)")
        }
        if "content_sha256" not in columns:
            self._connection.execute(
                "ALTER TABLE landing_checkpoint ADD COLUMN content_sha256 TEXT"
            )
        self._connection.commit()

    def bind_context(self, api_url: str, dataset_id: str, source_root: str) -> str:
        identity = f"{api_url.rstrip('/')}\n{dataset_id}\n{source_root}"
        context_key = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        self._connection.execute(
            "INSERT INTO upload_context(context_key,api_url,dataset_id,source_root) VALUES(?,?,?,?) ON CONFLICT DO NOTHING",
            (context_key, api_url.rstrip("/"), dataset_id, source_root),
        )
        self._connection.commit()
        return context_key

    def session_id(self, context_key: str) -> str | None:
        row = self._connection.execute(
            "SELECT session_id FROM upload_context WHERE context_key=?", (context_key,)
        ).fetchone()
        return None if row is None or row[0] is None else str(row[0])

    def set_session_id(self, context_key: str, session_id: str) -> None:
        self._connection.execute(
            "UPDATE upload_context SET session_id=? WHERE context_key=?", (session_id, context_key)
        )
        self._connection.commit()

    def reset_inventory(self, context_key: str) -> None:
        self._connection.execute(
            "UPDATE upload_context SET scan_complete=0,scan_generation=scan_generation+1 WHERE context_key=?",
            (context_key,),
        )
        self._connection.commit()

    def add_inventory(self, context_key: str, records: Iterable[FileRecord]) -> None:
        entries = list(records)
        generation_row = self._connection.execute(
            "SELECT scan_generation FROM upload_context WHERE context_key=?", (context_key,)
        ).fetchone()
        if generation_row is None:
            raise ValueError(f"upload context does not exist: context_key={context_key!r}")
        generation = int(generation_row[0])
        self._connection.executemany(
            """INSERT INTO upload_inventory(context_key,relative_path,absolute_path,size_bytes,mtime_ns,status,scan_generation)
               VALUES(?,?,?,?,?,'pending',?)
               ON CONFLICT(context_key,relative_path) DO UPDATE SET
                 absolute_path=excluded.absolute_path,size_bytes=excluded.size_bytes,mtime_ns=excluded.mtime_ns,
                 landing_key=CASE WHEN upload_inventory.size_bytes=excluded.size_bytes AND upload_inventory.mtime_ns=excluded.mtime_ns THEN upload_inventory.landing_key END,
                 content_sha256=CASE WHEN upload_inventory.size_bytes=excluded.size_bytes AND upload_inventory.mtime_ns=excluded.mtime_ns THEN upload_inventory.content_sha256 END,
                 status=CASE WHEN upload_inventory.size_bytes=excluded.size_bytes AND upload_inventory.mtime_ns=excluded.mtime_ns AND upload_inventory.status!='failed' THEN upload_inventory.status ELSE 'pending' END,
                 error=NULL,scan_generation=excluded.scan_generation""",
            [(context_key, item.relative_path, str(item.absolute_path), item.size_bytes, item.mtime_ns, generation) for item in entries],
        )
        self._connection.commit()

    def finish_inventory(self, context_key: str) -> None:
        generation_row = self._connection.execute(
            "SELECT scan_generation FROM upload_context WHERE context_key=?", (context_key,)
        ).fetchone()
        if generation_row is None:
            raise ValueError(f"upload context does not exist: context_key={context_key!r}")
        self._connection.execute(
            "DELETE FROM upload_inventory WHERE context_key=? AND scan_generation<>?",
            (context_key, int(generation_row[0])),
        )
        self._connection.execute(
            "UPDATE upload_context SET scan_complete=1 WHERE context_key=?", (context_key,)
        )
        self._connection.commit()

    def inventory_page(self, context_key: str, limit: int) -> list[FileRecord]:
        rows = self._connection.execute(
            """SELECT source_root,relative_path,absolute_path,size_bytes,mtime_ns
               FROM upload_inventory JOIN upload_context USING(context_key)
               WHERE context_key=? AND status IN ('pending','landed') ORDER BY relative_path LIMIT ?""",
            (context_key, limit),
        ).fetchall()
        return [FileRecord(str(row[0]),str(row[1]),Path(str(row[2])),int(row[3]),int(row[4])) for row in rows]

    def inventory_landing_keys(self, context_key: str, paths: list[str]) -> dict[str, str]:
        if not paths:
            return {}
        placeholders = ",".join("?" for _ in paths)
        rows = self._connection.execute(
            f"SELECT relative_path,landing_key FROM upload_inventory WHERE context_key=? AND relative_path IN ({placeholders}) AND status='landed'",
            (context_key, *paths),
        ).fetchall()
        return {str(row[0]):str(row[1]) for row in rows}

    def mark_inventory_landed(
        self, context_key: str, entries: Iterable[tuple[FileRecord, str]]
    ) -> None:
        self._connection.executemany(
            "UPDATE upload_inventory SET landing_key=?,status='landed',error=NULL WHERE context_key=? AND relative_path=?",
            [(landing_key, context_key, record.relative_path) for record, landing_key in entries],
        )
        self._connection.commit()

    def mark_inventory_committed(self, context_key: str, entries: Iterable[tuple[FileRecord, str]]) -> None:
        self._connection.executemany(
            "UPDATE upload_inventory SET content_sha256=?,status='committed',error=NULL WHERE context_key=? AND relative_path=?",
            [(content_hash,context_key,record.relative_path) for record,content_hash in entries],
        )
        self._connection.commit()

    def mark_inventory_failed(self, context_key: str, record: FileRecord, error: str) -> None:
        self._connection.execute(
            "UPDATE upload_inventory SET status='failed',error=? WHERE context_key=? AND relative_path=?",
            (error,context_key,record.relative_path),
        )
        self._connection.commit()

    def inventory_hashes(self, context_key: str, paths: list[str]) -> list[str]:
        result: list[str] = []
        for offset in range(0, len(paths), 900):
            chunk = paths[offset:offset+900]
            placeholders = ",".join("?" for _ in chunk)
            rows = self._connection.execute(
                f"SELECT relative_path,content_sha256 FROM upload_inventory WHERE context_key=? AND relative_path IN ({placeholders}) AND status='committed'",
                (context_key,*chunk),
            ).fetchall()
            found = {str(row[0]):str(row[1]) for row in rows}
            missing = [path for path in chunk if path not in found]
            if missing:
                raise ValueError(f"annotation references images not committed in this upload context: missing={missing[:20]!r}")
            result.extend(found[path] for path in chunk)
        return result

    def inventory_progress(self, context_key: str) -> dict[str, int]:
        row = self._connection.execute(
            """SELECT count(*),coalesce(sum(size_bytes),0),
               count(*) FILTER(WHERE status IN ('landed','committed')),
               coalesce(sum(size_bytes) FILTER(WHERE status IN ('landed','committed')),0),
               count(*) FILTER(WHERE status='committed'),count(*) FILTER(WHERE status='failed')
               FROM upload_inventory WHERE context_key=?""",
            (context_key,),
        ).fetchone()
        assert row is not None
        return {'discovered_files':int(row[0]),'total_bytes':int(row[1]),'uploaded_files':int(row[2]),
                'uploaded_bytes':int(row[3]),'committed_files':int(row[4]),'failed_files':int(row[5])}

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
