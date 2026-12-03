"""Write ZIP64 directly to S3 multipart storage without staging image data on disk."""

import hashlib
import io
import json
import zipfile
from collections.abc import Callable

from PIL import Image

from storage_api.dataset_export_plan import ExportFile, ExportPlan
from storage_api.image_orientation import orient_image
from storage_api.s3 import S3Connector

PART_BYTES = 64 * 1024 * 1024
READ_BYTES = 8 * 1024 * 1024


class S3ZipWriter(io.RawIOBase):
    """Expose the non-seekable file interface required by Python's ZIP writer."""

    def __init__(self, s3: S3Connector, key: str) -> None:
        super().__init__()
        self.s3 = s3
        self.key = key
        self.upload_id = s3.create_multipart(s3.bucket,key,"application/zip")
        self.buffer = bytearray()
        self.parts: list[tuple[int,str]] = []
        self.offset = 0

    def writable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return False

    def tell(self) -> int:
        return self.offset

    def write(self, data: bytes) -> int:
        view = memoryview(data)
        for offset in range(0,len(view),READ_BYTES):
            self.buffer.extend(view[offset:offset+READ_BYTES])
            if len(self.buffer) >= PART_BYTES:
                self.upload_buffer()
        self.offset += len(data)
        return len(data)

    def upload_buffer(self) -> None:
        if len(self.parts) >= 10000:
            raise ValueError("ZIP vượt giới hạn multipart của S3; dùng CLI để tải dataset này.")
        number = len(self.parts)+1
        etag = self.s3.upload_part(self.s3.bucket,self.key,self.upload_id,number,bytes(self.buffer))
        self.parts.append((number,etag))
        self.buffer.clear()

    def finish(self) -> int:
        if self.buffer:
            self.upload_buffer()
        self.s3.complete_multipart(self.s3.bucket,self.key,self.upload_id,self.parts)
        return self.offset


def corrected_image(s3: S3Connector, item: ExportFile) -> bytes:
    """The stored image, verified, with its EXIF orientation and Hub correction written into the pixels."""
    content = b"".join(s3.read_range(item.s3_bucket,item.s3_key,offset,min(READ_BYTES,item.size_bytes-offset))
                       for offset in range(0,item.size_bytes,READ_BYTES))
    if hashlib.sha256(content).hexdigest() != item.content_sha256:
        raise ValueError(f"Checksum không khớp: path={item.path}, expected={item.content_sha256}")
    with Image.open(io.BytesIO(content)) as stored:
        stored.load()
        shown = orient_image(stored, item.orientation)
    output = io.BytesIO()
    kind = shown.format or "PNG"
    if kind == "JPEG":
        shown.save(output, format=kind, quality=95, subsampling=0, icc_profile=stored.info.get("icc_profile"))
    elif kind == "TIFF":
        shown.save(output, format=kind, compression="tiff_lzw")
    else:
        shown.save(output, format=kind)
    return output.getvalue()


def build_zip(s3: S3Connector, key: str, plan: ExportPlan, progress: Callable[[int,int],None]) -> int:
    writer = S3ZipWriter(s3,key)
    processed_bytes = 0
    try:
        with zipfile.ZipFile(writer,"w",allowZip64=True) as archive:
            corrected: dict[str, tuple[str, int]] = {}
            for position,item in enumerate(plan.files,1):
                progress(position-1,processed_bytes)
                if item.annotation_set_id is None and item.orientation != 1:
                    content = corrected_image(s3, item)
                    archive.writestr(zipfile.ZipInfo(item.path), content, compress_type=zipfile.ZIP_STORED)
                    corrected[item.path] = (hashlib.sha256(content).hexdigest(), len(content))
                    processed_bytes += item.size_bytes
                    progress(position,processed_bytes)
                    continue
                info = zipfile.ZipInfo(item.path)
                info.file_size = item.size_bytes
                info.compress_type = zipfile.ZIP_STORED if item.annotation_set_id is None else zipfile.ZIP_DEFLATED
                digest = hashlib.sha256()
                with archive.open(info,"w",force_zip64=True) as output:
                    for offset in range(0,item.size_bytes,READ_BYTES):
                        length = min(READ_BYTES,item.size_bytes-offset)
                        content = s3.read_range(item.s3_bucket,item.s3_key,offset,length)
                        if len(content) != length:
                            raise ValueError(f"File bị thiếu byte: path={item.path}, expected={length}, actual={len(content)}, offset={offset}")
                        digest.update(content)
                        output.write(content)
                        processed_bytes += len(content)
                        progress(position-1,processed_bytes)
                if digest.hexdigest() != item.content_sha256:
                    raise ValueError(f"Checksum không khớp: path={item.path}, expected={item.content_sha256}, actual={digest.hexdigest()}")
                progress(position,processed_bytes)
            public_plan = plan.model_dump(mode="json",exclude={"files"})
            public_plan["files"] = [item.model_copy(update=dict(zip(("exported_sha256","exported_size_bytes"),corrected[item.path])))
                .model_dump(mode="json",exclude={"s3_bucket","s3_key"}) if item.path in corrected
                else item.model_dump(mode="json",exclude={"s3_bucket","s3_key"}) for item in plan.files]
            archive.writestr("manifest.json",json.dumps(public_plan,ensure_ascii=False),compress_type=zipfile.ZIP_DEFLATED)
            if plan.kie_schemas is not None:
                archive.writestr("kie-schemas.json", plan.kie_schemas.model_dump_json(indent=2), compress_type=zipfile.ZIP_DEFLATED)
        return writer.finish()
    except BaseException:
        # Abort incomplete uploads on cancellation and process shutdown as well as ordinary failures.
        s3.abort_multipart(s3.bucket,key,writer.upload_id)
        raise
    finally:
        writer.close()
