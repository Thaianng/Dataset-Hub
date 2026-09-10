"""Buffered S3 ZIP reads and content-verified duplicate member handling."""

import hashlib
import io
import logging
import zipfile
from pathlib import PurePosixPath
from storage_api.s3 import S3Connector

logger = logging.getLogger(__name__)


class S3ArchiveReader(io.RawIOBase):
    def __init__(self, s3: S3Connector, key: str, size: int) -> None:
        self.s3 = s3
        self.key = key
        self.size = size
        self.position = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.position

    def seek(self, offset: int, whence: int) -> int:
        positions = {0: offset, 1: self.position + offset, 2: self.size + offset}
        if whence not in positions or positions[whence] < 0:
            raise ValueError(f'Invalid archive seek: offset={offset}, whence={whence}')
        self.position = positions[whence]
        return self.position

    def readinto(self, buffer: bytearray) -> int:
        length = min(len(buffer), max(0, self.size - self.position))
        if length == 0:
            return 0
        content = self.s3.read_range(self.s3.bucket, self.key, self.position, length)
        buffer[:len(content)] = content
        self.position += len(content)
        return len(content)


def unique_zip_entries(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    entries: dict[str, zipfile.ZipInfo] = {}
    digests: dict[str, bytes] = {}
    for entry in archive.infolist():
        if entry.is_dir():
            continue
        path = str(PurePosixPath(entry.filename.replace('\\', '/')))
        previous = entries.get(path)
        if previous is None:
            entries[path] = entry
            continue
        if entry.file_size != previous.file_size:
            raise ValueError(f'Conflicting archive entries: path={path}; duplicate names contain different content')
        if path not in digests:
            with archive.open(previous) as handle:
                digests[path] = hashlib.file_digest(handle, 'sha256').digest()
        with archive.open(entry) as handle:
            digest = hashlib.file_digest(handle, 'sha256').digest()
        if digest != digests[path]:
            raise ValueError(f'Conflicting archive entries: path={path}; duplicate names contain different content')
        logger.warning('Identical duplicate archive member merged', extra={'archive_path': path})
    return list(entries.values())
