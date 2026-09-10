"""Stream archive members into landing without ingesting dataset membership."""

import hashlib
import io
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
import mimetypes
import stat
import zipfile
from pathlib import PurePosixPath
from typing import BinaryIO

from storage_api.archive_stream import _S3SequentialReader, _open_tar_stream
from storage_api.archive_review_zip import S3ArchiveReader, unique_zip_entries
from storage_api.database import DatabaseConnector
from storage_api.s3 import S3Connector
from storage_api.archive_review_models import ArchiveReview

CHUNK_SIZE = 8 * 1024 * 1024


def member_path(raw: str) -> str:
    path = PurePosixPath(raw.replace('\\', '/'))
    if path.is_absolute() or '..' in path.parts or not path.name or '\x00' in raw:
        raise ValueError(f'Unsafe archive entry path: {raw!r}')
    return str(path)


def land_member(s3: S3Connector, key: str, handle: BinaryIO, size: int) -> None:
    media_type = mimetypes.guess_type(key)[0] or 'application/octet-stream'
    if size <= CHUNK_SIZE:
        content = handle.read(size + 1)
        if len(content) != size:
            raise ValueError(f'Archive entry length mismatch: key={key}, expected={size}, actual={len(content)}')
        s3.put_landing(key, content, media_type)
        return
    upload_id = s3.create_multipart(s3.bucket, key, media_type)
    parts: list[tuple[int, str]] = []
    complete = False
    try:
        remaining = size
        while remaining:
            content = handle.read(min(CHUNK_SIZE, remaining))
            if not content:
                raise ValueError(f'Truncated archive entry: key={key}, remaining={remaining}')
            number = len(parts) + 1
            parts.append((number, s3.upload_part(s3.bucket, key, upload_id, number, content)))
            remaining -= len(content)
        s3.complete_multipart(s3.bucket, key, upload_id, parts)
        complete = True
    finally:
        if not complete:
            s3.abort_multipart(s3.bucket, key, upload_id)


def extract_review(s3: S3Connector, database: DatabaseConnector, review: ArchiveReview) -> None:
    size = s3.object_size(s3.bucket, review.archive_key)
    seen: set[str] = set()
    declared_total = 0
    pending: deque[Future[None]] = deque()
    with database.comparison_connection() as connection:
        existing_entries = dict(connection.execute('SELECT path,size_bytes FROM ingest_archive_entries WHERE review_id=%s', (review.review_id,)).fetchall())

    def persist(path: str, key: str, content: bytes) -> None:
        land_member(s3, key, io.BytesIO(content), len(content))
        with database.comparison_connection() as connection:
            connection.execute('INSERT INTO ingest_archive_entries(review_id,path,landing_key,size_bytes) VALUES(%s,%s,%s,%s)', (review.review_id,path,key,len(content)))

    def store(raw_path: str, handle: BinaryIO, length: int) -> None:
        nonlocal declared_total
        declared_total += length
        if declared_total > 1024**4 or declared_total > max(size, 1) * 200:
            raise ValueError(f"Archive expands beyond review limits: expanded={declared_total}, compressed={size}")
        path = member_path(raw_path)
        if path in seen:
            raise ValueError(f'Duplicate archive entry: path={path}')
        seen.add(path)
        if len(seen) > 1_000_000 or length > 64 * 1024**3:
            raise ValueError(f'Archive review limit exceeded: entries={len(seen)}, path={path}, size={length}')
        digest = hashlib.sha256(path.encode()).hexdigest()
        key = f'{s3.raw_root}reviews/{review.review_id}/{digest}{PurePosixPath(path).suffix}'
        existing = existing_entries.get(path)
        if existing is not None:
            if existing != length:
                raise ValueError(f'Archive changed while retrying: path={path}')
            return
        if length <= CHUNK_SIZE:
            content = handle.read(length + 1)
            if len(content) != length:
                raise ValueError(f'Archive entry length mismatch: path={path}, expected={length}, actual={len(content)}')
            pending.append(executor.submit(persist, path, key, content))
            if len(pending) >= 8:
                pending.popleft().result()
            return
        land_member(s3, key, handle, length)
        with database.comparison_connection() as connection:
            connection.execute('INSERT INTO ingest_archive_entries(review_id,path,landing_key,size_bytes) VALUES(%s,%s,%s,%s)', (review.review_id,path,key,length))

    with ThreadPoolExecutor(max_workers=8, thread_name_prefix="archive-stage") as executor:
        if review.filename.lower().endswith('.zip'):
            with io.BufferedReader(S3ArchiveReader(s3, review.archive_key, size), buffer_size=CHUNK_SIZE) as reader, zipfile.ZipFile(reader) as archive:
                entries = unique_zip_entries(archive)
                duplicates = sum(not item.is_dir() for item in archive.infolist()) - len(entries)
                with database.comparison_connection() as connection:
                    connection.execute('UPDATE ingest_archive_reviews SET total_files=%s,duplicate_files=%s WHERE review_id=%s', (len(entries),duplicates,review.review_id))
                for entry in entries:
                    if entry.is_dir():
                        continue
                    if stat.S_ISLNK(entry.external_attr >> 16):
                        raise ValueError(f'Archive symlinks are unsupported: path={entry.filename}')
                    with archive.open(entry) as handle:
                        store(entry.filename, handle, entry.file_size)
        else:
            reader = _S3SequentialReader(s3, s3.bucket, review.archive_key, size)
            with _open_tar_stream(reader, review.filename) as archive:
                for entry in archive:
                    if entry.isdir():
                        continue
                    if not entry.isfile():
                        raise ValueError(f'Unsupported archive member: path={entry.name}, type={entry.type!r}')
                    handle = archive.extractfile(entry)
                    if handle is None:
                        raise ValueError(f'Cannot read archive member: path={entry.name}')
                    with handle:
                        store(entry.name, handle, entry.size)
        for future in pending:
            future.result()
    if not seen:
        raise ValueError('Archive contains no files to review')
