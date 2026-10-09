"""Normalize large archive JSONL in bounded batches without loading the file into RAM."""

import hashlib
import io
from dataclasses import replace

from storage_api.annotation_normalize import (
    NORMALIZATION_KEY,
    NORMALIZATION_VERSION,
    json_bytes,
    normalized_identifier,
    read_records,
    rewrite_record,
)
from storage_api.annotation_preview import asset_references
from storage_api.archive_stream import _S3SequentialReader
from storage_api.database import DatabaseConnector
from storage_api.errors import AnnotationValidationError
from storage_api.normalization_models import AnnotationArtifact
from storage_api.s3 import S3Connector
from storage_api.task_contracts import validate_records

PART_BYTES = 8 * 1024 * 1024
BATCH_RECORDS = 1000


def normalize_large_jsonl(
    s3: S3Connector,
    database: DatabaseConnector,
    source: AnnotationArtifact,
    resolved: dict[str, str],
) -> AnnotationArtifact:
    identifier = normalized_identifier(source.request.annotation_set_id)
    temporary = f"{s3.raw_root}normalization/{identifier}.jsonl"
    upload = s3.create_multipart(s3.bucket, temporary, "application/x-ndjson")
    completed = False
    parts: list[tuple[int, str]] = []
    pending = bytearray()
    digest = hashlib.sha256()
    size = 0
    reader = io.BufferedReader(
        _S3SequentialReader(s3, source.s3_bucket, source.s3_key, source.size_bytes)
    )
    batch: list[bytes] = []
    try:
        while True:
            line = reader.readline(64 * 1024 * 1024 + 1)
            if line.strip():
                if len(line) > 64 * 1024 * 1024:
                    raise AnnotationValidationError(
                        "A single archive JSONL record exceeds 64 MiB; split this record before uploading"
                    )
                batch.append(line)
            if len(batch) < BATCH_RECORDS and line:
                continue
            if batch:
                content = b"".join(batch)
                validate_records(content, source.request.task, "jsonl")
                rows = read_records(content, "jsonl")
                references = {value for row in rows for value in asset_references(row)}
                if references - resolved.keys():
                    raise AnnotationValidationError(
                        f"Archive labels contain unresolved images: examples={sorted(references - resolved.keys())[:20]}"
                    )
                hashes = {resolved[value] for value in references}
                images = database.normalization_images(
                    [bytes.fromhex(value) for value in hashes]
                )
                for row in rows:
                    encoded = json_bytes(rewrite_record(row, resolved, images)) + b"\n"
                    digest.update(encoded)
                    size += len(encoded)
                    pending.extend(encoded)
                    if len(pending) >= PART_BYTES:
                        part = len(parts) + 1
                        parts.append(
                            (
                                part,
                                s3.upload_part(
                                    s3.bucket, temporary, upload, part, bytes(pending)
                                ),
                            )
                        )
                        pending.clear()
                batch.clear()
            if not line:
                break
        if pending or not parts:
            part = len(parts) + 1
            parts.append(
                (
                    part,
                    s3.upload_part(s3.bucket, temporary, upload, part, bytes(pending)),
                )
            )
        s3.complete_multipart(s3.bucket, temporary, upload, parts)
        completed = True
        key = s3.copy_to_cas(
            temporary, digest.hexdigest(), "application/x-ndjson", "annotation"
        )
        name = f"{source.request.annotation_set_id}.jsonl"
        provenance = {
            "version": NORMALIZATION_VERSION,
            "source_annotation_set_id": str(source.request.annotation_set_id),
            "source_format": "jsonl",
            "source_name": source.request.original_name,
            "source_sha256": source.content_sha256.hex(),
            "image_path": "images/<sha256>.<extension>",
        }
        request = source.request.model_copy(
            update={
                "annotation_set_id": identifier,
                "original_name": name,
                "original_path": f"{source.request.task}/{name}",
                "supersedes": source.request.annotation_set_id,
                "metadata": {**source.request.metadata, NORMALIZATION_KEY: provenance},
            }
        )
        return replace(
            source,
            request=request,
            content_sha256=digest.digest(),
            s3_bucket=s3.bucket,
            s3_key=key,
            size_bytes=size,
        )
    finally:
        reader.close()
        if not completed:
            s3.abort_multipart(s3.bucket, temporary, upload)
        s3.delete_object(temporary)
