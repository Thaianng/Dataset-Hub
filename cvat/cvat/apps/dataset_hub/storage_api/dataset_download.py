"""Share bounded archive reads between the API and CVAT's native session endpoint."""

from asyncio import to_thread
from collections.abc import AsyncIterator, Iterator
from urllib.parse import quote
from uuid import UUID

from fastapi import HTTPException

from storage_api.dataset_exports import ExportStatus
from storage_api.dataset_zip import READ_BYTES
from storage_api.deps import StorageContext
from storage_api.errors import ObjectMissingError


def download_headers(storage: StorageContext, result: ExportStatus) -> dict[str,str]:
    dataset = storage.database.dataset_access(result.dataset_id)
    if dataset is None or dataset["deleted_at"] is not None:
        raise HTTPException(409,"Khôi phục dataset khỏi Thùng rác trước khi tải ZIP.")
    if result.state != "ready" or result.size_bytes is None:
        raise HTTPException(409,result.error or f"ZIP chưa sẵn sàng: state={result.state}")
    key = f"{storage.s3.curated_root}exports/{result.export_id}.zip"
    try:
        size = storage.s3.object_size(storage.s3.bucket,key)
    except ObjectMissingError as error:
        raise HTTPException(502,f"Không đọc được gói ZIP: export={result.export_id}, error={error}; tạo lại gói ZIP.") from error
    if size != result.size_bytes:
        raise HTTPException(502,f"Gói ZIP sai kích thước: expected={result.size_bytes}, actual={size}; tạo lại gói ZIP.")
    return {"Content-Length":str(size),
        "Content-Disposition":f"attachment; filename*=UTF-8''{quote(result.filename,safe='')}",
        "Content-Encoding":"identity","Cache-Control":"no-store, no-transform"}


def archive_size(result: ExportStatus) -> int:
    if result.size_bytes is None:
        raise ValueError(f"ZIP thiếu kích thước: export={result.export_id}")
    return result.size_bytes


def download_chunk(storage: StorageContext, export_id: UUID, size: int, offset: int) -> bytes:
    key = f"{storage.s3.curated_root}exports/{export_id}.zip"
    length = min(READ_BYTES,size-offset)
    content = storage.s3.read_range(storage.s3.bucket,key,offset,length)
    if len(content) != length:
        raise ValueError(f"Gói ZIP bị thiếu byte: export={export_id}, offset={offset}, expected={length}, actual={len(content)}")
    return content


def download_chunks(storage: StorageContext, result: ExportStatus) -> Iterator[bytes]:
    size = archive_size(result)
    for offset in range(0,size,READ_BYTES):
        yield download_chunk(storage,result.export_id,size,offset)


async def download_chunks_async(storage: StorageContext, result: ExportStatus) -> AsyncIterator[bytes]:
    """Django ASGI requires an async iterator to avoid consuming the entire response."""
    size = archive_size(result)
    for offset in range(0,size,READ_BYTES):
        yield await to_thread(download_chunk,storage,result.export_id,size,offset)
