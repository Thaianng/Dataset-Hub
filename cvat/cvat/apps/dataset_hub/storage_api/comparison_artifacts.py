"""Stream each immutable label blob once into a reusable per-image index."""

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

import ijson
from psycopg.types.json import Jsonb
from pydantic import JsonValue, TypeAdapter

from storage_api.annotation_preview import PreviewRecord, parse_annotation_preview
from storage_api.db.annotations import AnnotationSetRow
from storage_api.deps import StorageContext
from storage_api.label_semantics import label_content
from storage_api.routers.asset_workspace import image_revision
from storage_api.workspace_models import ImageLabels

JSON_OBJECT = TypeAdapter(dict[str, JsonValue])


def artifact_key(row: AnnotationSetRow) -> str:
    return f"v3:{row.content_sha256}:{row.task}:{row.annotation_format}"


def without_nul(value: JsonValue) -> JsonValue:
    """PostgreSQL jsonb rejects \\u0000, which some table-HTML labels contain; drop it from every string."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return [without_nul(item) for item in value]
    if isinstance(value, dict):
        return {without_nul(key): without_nul(item) for key, item in value.items()}
    return value


def grouped_rows(records: Iterator[PreviewRecord], staging: Path, stopped: Event) -> Iterator[tuple[str, list[JsonValue]]]:
    """Keep every record for each image without loading the whole annotation file into memory."""
    with sqlite3.connect(staging) as database:
        database.execute("CREATE TABLE records(reference TEXT NOT NULL, payload TEXT NOT NULL)")
        for record in records:
            if stopped.is_set():
                raise InterruptedError("Comparison worker stopped")
            if record.asset_reference is None:
                raise ValueError("Stored label row has no image reference")
            database.execute("INSERT INTO records VALUES (?,?)", (record.asset_reference, json.dumps(record.label)))
        database.execute("CREATE INDEX record_reference ON records(reference)")
        database.commit()
        for (reference,) in database.execute("SELECT DISTINCT reference FROM records ORDER BY reference"):
            yield reference, [without_nul(json.loads(row[0])) for row in database.execute(
                "SELECT payload FROM records WHERE reference=? ORDER BY rowid", (reference,))]


def coco_rows(path: Path, staging: Path, stopped: Event) -> Iterator[PreviewRecord]:
    """Use SQLite to join images and annotations without retaining the document."""
    with path.open("rb") as source:
        categories = [JSON_OBJECT.validate_python(item) for item in ijson.items(source,"categories.item",use_float=True)]
    names = {str(item["id"]): item["name"] for item in categories}
    with sqlite3.connect(staging) as database:
        # file_name is not unique in real COCO files; grouped_rows() merges entries that share one.
        database.execute("CREATE TABLE images(id TEXT PRIMARY KEY, reference TEXT NOT NULL, payload TEXT NOT NULL)")
        database.execute("CREATE TABLE annotations(image_id TEXT NOT NULL,payload TEXT NOT NULL)")
        with path.open("rb") as source:
            for raw in ijson.items(source,"images.item",use_float=True):
                if stopped.is_set():
                    raise InterruptedError("Comparison worker stopped")
                item = JSON_OBJECT.validate_python(raw)
                if not isinstance(item.get("file_name"),str):
                    raise ValueError("COCO image requires file_name")
                database.execute("INSERT INTO images VALUES (?,?,?)",(str(item["id"]),item["file_name"],json.dumps(item)))
        with path.open("rb") as source:
            for raw in ijson.items(source,"annotations.item",use_float=True):
                if stopped.is_set():
                    raise InterruptedError("Comparison worker stopped")
                item = JSON_OBJECT.validate_python(raw)
                category = names.get(str(item["category_id"]))
                if not isinstance(category,str):
                    raise ValueError(f"Unknown COCO category: {item['category_id']}")
                scope = item.get("document_scope")
                identifiers = scope["image_ids"] if isinstance(scope, dict) else [item["image_id"]]
                database.executemany("INSERT INTO annotations VALUES (?,?)", [(str(identifier), json.dumps({**item, "category_name": category})) for identifier in identifiers])
        database.execute("CREATE INDEX annotations_image ON annotations(image_id)")
        if database.execute("SELECT 1 FROM annotations a LEFT JOIN images i ON i.id=a.image_id WHERE i.id IS NULL LIMIT 1").fetchone():
            raise ValueError("COCO annotation references an unknown image")
        database.commit()
        for identifier,reference,payload in database.execute("SELECT id,reference,payload FROM images ORDER BY id"):
            if stopped.is_set():
                raise InterruptedError("Comparison worker stopped")
            annotations = [json.loads(value[0]) for value in database.execute("SELECT payload FROM annotations WHERE image_id=?",(identifier,))]
            yield PreviewRecord(reference,{"image":json.loads(payload),"annotations":annotations})


def ensure_artifact(storage: StorageContext, row: AnnotationSetRow, stopped: Event) -> str:
    key = artifact_key(row)
    with storage.database.comparison_connection() as connection:
        existing = connection.execute("SELECT state FROM comparison_artifacts WHERE artifact_key=%s",(key,)).fetchone()
        if existing and existing[0]=="ready":
            return key
        connection.execute("INSERT INTO comparison_artifacts(artifact_key,annotation_set_id,state) VALUES (%s,%s,'building') "
            "ON CONFLICT (artifact_key) DO UPDATE SET state='building',error=NULL",(key,row.annotation_set_id))
    try:
        with TemporaryDirectory(prefix="hub-label-index-") as directory:
            path = Path(directory)/"labels"
            storage.s3.download_comparison_object(row.s3_bucket,row.s3_key,path)
            with path.open("rb") as source:
                digest = hashlib.file_digest(source,"sha256").hexdigest()
            if digest!=row.content_sha256:
                raise ValueError(f"S3 label hash mismatch: bucket={row.s3_bucket},key={row.s3_key},expected={row.content_sha256},actual={digest}")
            if row.annotation_format=="coco":
                records = coco_rows(path,Path(directory)/"rows.sqlite",stopped)
            else:
                if path.stat().st_size>storage.settings.max_annotation_bytes:
                    raise ValueError(f"Non-COCO comparison exceeds MAX_ANNOTATION_BYTES: {row.original_name}")
                records = iter(parse_annotation_preview(path.read_bytes(),row.annotation_format,row.original_name,None,None).rows)
            count = 0
            with storage.database.comparison_connection() as connection:
                connection.execute("DELETE FROM annotation_search_jobs WHERE artifact_key=%s", (key,))
                connection.execute("DELETE FROM comparison_label_rows WHERE artifact_key=%s",(key,))
                with connection.cursor().copy("COPY comparison_label_rows(artifact_key,reference,object_hashes,label_count,label) FROM STDIN") as copy:
                    for reference, labels in grouped_rows(records,Path(directory)/"grouped.sqlite",stopped):
                        entries = [ImageLabels(**image_revision(row).model_dump(),annotation_format=row.annotation_format,label=label) for label in labels]
                        objects = label_content(entries)
                        hashes = [hashlib.sha256(value.encode()).digest() for value in objects]
                        copy.write_row((key,reference,hashes,len(objects),Jsonb(labels[0] if len(labels)==1 else labels)))
                        count+=1
                connection.execute("UPDATE comparison_artifacts SET state='ready',row_count=%s,error=NULL WHERE artifact_key=%s",(count,key))
    except Exception as error:
        # Persist the failure for the API; a failed artifact is never treated as empty labels.
        with storage.database.comparison_connection() as connection:
            connection.execute("UPDATE comparison_artifacts SET state='failed',error=%s WHERE artifact_key=%s",(str(error),key))
        raise
    return key
