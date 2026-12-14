"""Materialize snapshot fingerprints with bounded batches and immutable label reuse."""

import hashlib
import json
import sqlite3
import logging
import time
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from uuid import UUID

import pyarrow as pa
from psycopg.types.json import Jsonb

from storage_api.comparison_artifacts import ensure_artifact
from storage_api.comparison_models import ComparisonIndex
from storage_api.comparison_references import ScopedReferences
from storage_api.comparison_scheduler import PUBLICATION_GUARD
from storage_api.db.assets import resolve_reference_rows
from storage_api.deps import StorageContext
from storage_api.models import VersionSelector
from storage_api.routers.asset_workspace import image_revision
from storage_api.routers.versions import _annotation_set_from_snapshot, _require_version_by_dataset
from storage_api.version_content import read_manifest
from storage_api.versioning import build_dataset_state
from storage_api.workspace_state import WorkspaceMember


def working_key(storage: StorageContext, dataset_id: UUID) -> tuple[str,int]:
    with storage.database.comparison_connection() as connection:
        row = connection.execute(
            "SELECT working_generation, working_revert_version, working_content_revision "
            "FROM datasets WHERE dataset_id=%s", (dataset_id,),
        ).fetchone()
    if row is None or row[1] is not None:
        raise ValueError("Working data is being restored or updated; finish that operation before comparison")
    return f"v3:{dataset_id}:working:{row[0]}:{row[2]}", row[2]


def require_same_generation(storage: StorageContext, index: ComparisonIndex) -> None:
    """A dataset being labelled changes every few seconds, so a large build always ends behind the
    current revision; failing it meant such datasets never got coverage and rebuilt forever.
    The index is still published under the revision it started from: comparisons, studio and
    label search compare that key with the current one and refuse it, so only the dataset list
    uses it, as the last known counts. A restore or replacement starts a new generation and
    discards the build, because its members may no longer exist."""
    current=working_key(storage,index.dataset_id)[0]
    if current.rsplit(":",1)[0]!=index.index_key.rsplit(":",1)[0]:
        raise ValueError("Working data was restored or replaced while indexing; refresh the comparison")


def members(storage: StorageContext, index: ComparisonIndex) -> Iterator[WorkspaceMember]:
    if index.kind=="working":
        watermark=storage.database.sequence_watermark()
        schema=pa.schema([("seq",pa.int64()),("content_sha256",pa.binary(32)),("annotation_set_ids",pa.list_(pa.string())),("split",pa.string())])
        for batch in storage.database.stream_members(VersionSelector(dataset_id=index.dataset_id),watermark,5000):
            table=pa.Table.from_pylist([{"seq":seq,"content_sha256":digest,"annotation_set_ids":[str(value) for value in labels],"split":split or ""}
                for seq,digest,labels,split in batch],schema=schema)
            for row in build_dataset_state(storage.database,index.dataset_id,table).to_pylist():
                yield WorkspaceMember.model_validate(row)
    else:
        version=_require_version_by_dataset(storage,index.dataset_id,index.version_name)
        table=storage.iceberg.dataset_state_table()
        snapshot=int(version["members_snapshot_id"])
        if table.snapshot_by_id(snapshot) is None:
            raise ValueError(f"Iceberg snapshot is missing: {snapshot}")
        from pyiceberg.expressions import EqualTo
        scan=table.scan(row_filter=EqualTo("dataset_id",str(index.dataset_id)),snapshot_id=snapshot)
        for batch in scan.to_arrow_batch_reader():
            for offset in range(0,batch.num_rows,5000):
                for row in batch.slice(offset,5000).to_pylist():
                    yield WorkspaceMember.model_validate(row)


def build_index(storage: StorageContext,index: ComparisonIndex,stopped: Event) -> None:
    started = time.monotonic()
    cpu = time.thread_time()
    if index.kind == "working":
        require_same_generation(storage,index)
    with TemporaryDirectory(prefix="hub-version-index-") as directory, sqlite3.connect(Path(directory)/"members.sqlite") as stage:
        stage.executescript("""CREATE TABLE members(asset_id TEXT PRIMARY KEY, digest TEXT, member TEXT);
            CREATE INDEX member_digest ON members(digest);
            CREATE TABLE links(asset_id TEXT,annotation_id TEXT,reference TEXT,artifact TEXT,hashes TEXT,revision TEXT);
            CREATE INDEX link_annotation ON links(annotation_id,asset_id);
            CREATE INDEX link_asset ON links(asset_id);""")
        identities=storage.database.image_identities(index.dataset_id)
        reference_rows = ScopedReferences()
        for member in members(storage,index):
            if stopped.is_set():
                raise InterruptedError("Comparison worker stopped")
            asset=identities[str(member.alias_id)]
            digest=member.content_sha256.hex()
            stage.execute("INSERT INTO members VALUES (?,?,?)",(asset,digest,member.model_dump_json()))
            stage.executemany("INSERT INTO links(asset_id,annotation_id) VALUES (?,?)",[(asset,str(value)) for value in member.annotation_set_ids])
            reference_rows.add((member.original_path,member.original_name,digest))
        del identities
        stage.commit()
        total=stage.execute("SELECT count(*) FROM members").fetchone()[0]
        with storage.database.comparison_connection() as connection:
            connection.execute("UPDATE comparison_indexes SET total=%s,processed=0 WHERE index_key=%s",(total,index.index_key))
        staged = time.monotonic()
        artifact_seconds = 0.0
        annotation_sets = 0
        snapshots={}
        if index.kind=="version":
            version=_require_version_by_dataset(storage,index.dataset_id,index.version_name)
            snapshots=read_manifest(storage.s3,str(version["manifest_uri"]))["annotation_sets_snapshot"]
        for (identifier,) in stage.execute("SELECT DISTINCT annotation_id FROM links").fetchall():
            row=_annotation_set_from_snapshot(UUID(identifier),snapshots[identifier]) if index.kind=="version" else storage.database.annotation_set_metadata(UUID(identifier))
            if row is None:
                raise ValueError(f"Annotation disappeared while indexing: {identifier}")
            artifact_start = time.monotonic()
            key=ensure_artifact(storage,row,stopped)
            artifact_seconds += time.monotonic() - artifact_start
            annotation_sets += 1
            with storage.database.comparison_connection() as connection:
                refs=[value[0] for value in connection.execute("SELECT reference FROM comparison_label_rows WHERE artifact_key=%s",(key,)).fetchall()]
                scoped_hashes={value[0] for value in stage.execute("SELECT DISTINCT m.digest FROM members m JOIN links l USING(asset_id) WHERE l.annotation_id=?",(identifier,))}
                saved_references=storage.database.annotation_reference_rows(index.dataset_id,UUID(identifier))
                current_references=[] if "merge_source_annotation_set_id" in row.metadata else reference_rows.select(scoped_hashes)
                resolved,ambiguous=resolve_reference_rows(set(refs),saved_references+current_references)
                if ambiguous:
                    raise ValueError(f"Ambiguous comparison label references: annotation={identifier},references={ambiguous[:10]}")
                revision={**image_revision(row).model_dump(mode="json"),"annotation_format":row.annotation_format}
                with connection.cursor(name="comparison_artifact_rows") as cursor:
                    cursor.execute("SELECT reference,object_hashes FROM comparison_label_rows WHERE artifact_key=%s",(key,))
                    for reference,hashes in cursor:
                        if stopped.is_set():
                            raise InterruptedError("Comparison worker stopped")
                        digest=resolved.get(reference)
                        if digest is None:
                            continue
                        encoded=json.dumps([bytes(value).hex() for value in hashes])
                        stage.execute("INSERT INTO links SELECT l.asset_id,l.annotation_id,?,?,?,? FROM links l JOIN members m USING(asset_id) "
                            "WHERE l.annotation_id=? AND l.reference IS NULL AND m.digest=?",(reference,key,encoded,json.dumps(revision),identifier,digest))
            stage.execute("DELETE FROM links WHERE annotation_id=? AND reference IS NULL AND EXISTS (SELECT 1 FROM links found "
                "WHERE found.asset_id=links.asset_id AND found.annotation_id=links.annotation_id AND found.reference IS NOT NULL)",(identifier,))
            stage.commit()
        missing=stage.execute("SELECT l.annotation_id,m.member FROM links l JOIN members m USING(asset_id) WHERE l.reference IS NULL LIMIT 5").fetchall()
        if missing:
            samples=[{"annotation_set_id":identifier,"image":WorkspaceMember.model_validate_json(raw).original_name} for identifier,raw in missing]
            raise ValueError(f"Stored annotation file does not reference its linked images: dataset={index.dataset_id}, samples={samples}")
        if index.kind=="working":
            require_same_generation(storage,index)
        linked = time.monotonic()
        completed=0
        with storage.database.comparison_connection() as connection:
            connection.execute("DELETE FROM comparison_members WHERE index_key=%s",(index.index_key,))
            with connection.cursor().copy("COPY comparison_members(index_key,asset_id,image_hash,label_hash,metadata_hash,split,label_count,member,labels) FROM STDIN") as copy:
                for asset,digest,raw in stage.execute("SELECT asset_id,digest,member FROM members ORDER BY asset_id"):
                    if stopped.is_set():
                        raise InterruptedError("Comparison worker stopped")
                    member=WorkspaceMember.model_validate_json(raw)
                    references=[]
                    hashes=[]
                    for reference,artifact,values,revision in stage.execute("SELECT reference,artifact,hashes,revision FROM links WHERE asset_id=?",(asset,)):
                        hashes.extend(bytes.fromhex(value) for value in json.loads(values))
                        references.append({"artifact":artifact,"reference":reference,"revision":json.loads(revision)})
                    metadata={"name":member.original_name,"path":member.original_path,
                        "attrs":{key:value for key,value in json.loads(member.attrs_json).items() if key!="split"}}
                    metadata_hash=hashlib.sha256(json.dumps(metadata,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).digest()
                    copy.write_row((index.index_key,asset,bytes.fromhex(digest),hashlib.sha256(b"".join(sorted(hashes))).digest(),metadata_hash,
                        member.split,len(hashes),Jsonb(member.model_dump(mode="json")),Jsonb(references)))
                    completed+=1
                    if completed%1000==0:
                        with storage.database.comparison_connection() as progress:
                            progress.execute("UPDATE comparison_indexes SET processed=%s WHERE index_key=%s",(completed,index.index_key))
            copied = time.monotonic()
            if index.kind=="working":
                from storage_api.dataset_coverage import cache_task_coverage
                cache_task_coverage(connection, index.index_key)
                current = connection.execute(PUBLICATION_GUARD, (index.dataset_id,)).fetchone()
                if (current is None or current[1] is not None or
                        index.index_key.rsplit(":", 1)[0] != f"v3:{index.dataset_id}:working:{current[0]}"):
                    raise ValueError("Working data was restored or replaced while indexing; refresh the comparison")
            connection.execute("UPDATE comparison_indexes SET state='ready',processed=%s,error=NULL, "
                               "completed_at=clock_timestamp() WHERE index_key=%s",(total,index.index_key))
        finished = time.monotonic()
        logging.getLogger(__name__).info(
            "Comparison index completed kind=%s members=%d sets=%d stage_s=%.3f artifacts_s=%.3f "
            "other_link_s=%.3f copy_s=%.3f publish_s=%.3f wall_s=%.3f thread_cpu_s=%.3f",
            index.kind, total, annotation_sets, staged-started, artifact_seconds,
            linked-staged-artifact_seconds, copied-linked, finished-copied, finished-started,
            time.thread_time()-cpu,
        )
