"""Pin archive membership and original annotation files before reading object bytes."""

from datetime import UTC, datetime
from pathlib import PurePosixPath
from uuid import UUID

from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from pyiceberg.expressions import EqualTo

from storage_api.canonical_paths import canonical_image_path
from storage_api.db.annotations import ACTIVE_ANNOTATION_SET_CONDITION, EFFECTIVE_ANNOTATION_SET_CONDITION
from storage_api.deps import StorageContext
from storage_api.models import Sha256Hex
from storage_api.routers.versions import _annotation_set_from_snapshot, _require_version_by_dataset
from storage_api.version_content import read_manifest
from storage_api.workspace_state import WorkspaceMember
from storage_client.kie_schema import DatasetKieSchemas


class ExportReference(BaseModel):
    original_path: str | None
    original_name: str
    content_sha256: Sha256Hex


class ExportFile(BaseModel):
    model_config = ConfigDict(frozen=True)
    mime: str | None = None
    normalization_version: int | None = None
    path: str
    original_name: str
    original_path: str | None
    content_sha256: Sha256Hex
    size_bytes: int = Field(ge=0)
    s3_bucket: str
    s3_key: str
    annotation_set_id: UUID | None
    task: str | None
    annotation_format: str | None
    references: list[ExportReference]
    # Images: orientation correction written into the archive's pixels (1 = the stored file as it is).
    orientation: int = Field(default=1, ge=1, le=8)
    # Set when the archive holds corrected pixels instead of the stored file.
    exported_sha256: Sha256Hex | None = None
    exported_size_bytes: int | None = None


class ExportPlan(BaseModel):
    dataset_id: UUID
    pretty_name: str
    dataset_version: str | None
    working_revision: int | None
    created_at: datetime
    files: list[ExportFile]
    kie_schemas: DatasetKieSchemas | None = None
    # CVAT job id -> content SHA-256 of its images, for downloads limited to jobs.
    cvat_jobs: dict[str, list[str]] | None = None


def archive_path(value: str) -> str:
    """Reject unsafe names instead of changing where labels expect their images."""
    path = PurePosixPath(value.replace("\\", "/"))
    if path.is_absolute() or ".." in path.parts or not path.parts or ":" in path.parts[0] or "\x00" in value:
        raise ValueError(f"Tên file không an toàn để xuất ZIP: {value!r}; sửa tên file trong dataset trước khi tải.")
    return path.as_posix()


def live_files(storage: StorageContext, dataset_id: UUID, assets: list[bytes] | None = None) -> list[ExportFile]:
    """Use a single repeatable-read transaction for live images and effective labels.

    assets limits the archive to these images and the label files that cover them (CVAT job downloads).
    """
    with storage.database.comparison_connection() as connection, connection.transaction():
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        with connection.cursor(row_factory=dict_row) as cursor:
            images = cursor.execute("""
                SELECT DISTINCT ON (a.content_sha256)
                    encode(a.content_sha256,'hex') AS content_sha256, a.original_name, a.original_path,
                    b.size_bytes, b.s3_bucket, b.s3_key, NULL::uuid AS annotation_set_id,
                    NULL::text AS task, NULL::text AS annotation_format, '[]'::jsonb AS references,
                    CASE b.kind WHEN 'audio' THEN 'audio/' ELSE 'images/' END
                        || coalesce(a.original_path,a.original_name) AS path, b.mime,
                    coalesce(o.orientation, 1) AS orientation
                FROM image_aliases a JOIN blobs b USING(content_sha256)
                LEFT JOIN image_orientations o ON o.dataset_id=a.dataset_id AND o.content_sha256=a.content_sha256
                WHERE a.dataset_id=%s AND a.discarded_at IS NULL AND a.superseded_by IS NULL AND b.status='active'
                    AND (%s::bytea[] IS NULL OR a.content_sha256 = ANY(%s::bytea[]))
                ORDER BY a.content_sha256,a.ingested_at DESC,a.alias_id DESC
            """, (dataset_id,assets,assets)).fetchall()
            annotations = cursor.execute(f"""
                SELECT DISTINCT s.annotation_set_id, encode(s.content_sha256,'hex') AS content_sha256,
                    s.original_name,s.original_path,s.task,s.annotation_format,b.size_bytes,b.s3_bucket,b.s3_key,
                    (s.metadata->'hub_normalization'->>'version')::int AS normalization_version,
                    '[]'::jsonb AS references, 'annotations/' || s.annotation_set_id::text || '__' || s.original_name AS path
                FROM annotation_sets s JOIN blobs b USING(content_sha256)
                JOIN annotation_set_assets member USING(annotation_set_id)
                WHERE s.dataset_id=%s AND s.review_status IN ('accepted','pending')
                    AND (%s::bytea[] IS NULL OR member.content_sha256 = ANY(%s::bytea[]))
                    AND {ACTIVE_ANNOTATION_SET_CONDITION.format(alias='s')}
                    AND {EFFECTIVE_ANNOTATION_SET_CONDITION.format(alias='s',asset='member.content_sha256')}
                    AND EXISTS (SELECT 1 FROM image_aliases a WHERE a.dataset_id=s.dataset_id
                        AND a.content_sha256=member.content_sha256 AND a.discarded_at IS NULL AND a.superseded_by IS NULL)
                ORDER BY s.annotation_set_id
            """, (dataset_id,assets,assets)).fetchall()
    return TypeAdapter(list[ExportFile]).validate_python([*images, *annotations])


def frozen_files(storage: StorageContext, dataset_id: UUID, version: str) -> list[ExportFile]:
    row = _require_version_by_dataset(storage, dataset_id, version)
    snapshot_id = row["members_snapshot_id"]
    if not isinstance(snapshot_id, int):
        raise ValueError(f"Version thiếu snapshot Iceberg: dataset={dataset_id}, version={version}")
    manifest = read_manifest(storage.s3, str(row["manifest_uri"]))
    snapshots = manifest["annotation_sets_snapshot"]
    if not isinstance(snapshots, dict):
        raise ValueError(f"Version thiếu mô tả bộ nhãn: dataset={dataset_id}, version={version}")
    files: list[ExportFile] = []
    annotation_ids: set[UUID] = set()
    oriented = manifest.get("image_orientations") or {}
    if not isinstance(oriented, dict):
        raise ValueError(f"Version has invalid image orientations: dataset={dataset_id}, version={version}")
    table = storage.iceberg.dataset_state_table()
    if table.snapshot_by_id(snapshot_id) is None:
        raise ValueError(f"Không tìm thấy snapshot Iceberg: {snapshot_id}")
    scan = table.scan(row_filter=EqualTo("dataset_id", str(dataset_id)), snapshot_id=snapshot_id)
    for batch in scan.to_arrow_batch_reader():
        for value in batch.to_pylist():
            member = WorkspaceMember.model_validate(value)
            annotation_ids.update(member.annotation_set_ids)
            folder = "audio" if member.mime.startswith("audio/") else "images"
            files.append(ExportFile(path=f"{folder}/{member.original_path or member.original_name}",
                original_name=member.original_name, original_path=member.original_path,
                content_sha256=member.content_sha256.hex(), size_bytes=member.size_bytes,
                s3_bucket=member.s3_bucket,s3_key=member.s3_key, annotation_set_id=None,
                task=None,annotation_format=None,references=[],mime=member.mime,
                orientation=oriented.get(member.content_sha256.hex(), 1)))
    for identifier in sorted(annotation_ids):
        descriptor = snapshots.get(str(identifier))
        if not isinstance(descriptor, dict):
            raise ValueError(f"Version thiếu bộ nhãn đã ghim: {identifier}")
        annotation = _annotation_set_from_snapshot(identifier, descriptor)
        files.append(ExportFile(path=f"annotations/{identifier}__{annotation.original_name}",
            original_name=annotation.original_name,original_path=annotation.original_path,
            content_sha256=annotation.content_sha256,size_bytes=annotation.size_bytes,
            s3_bucket=annotation.s3_bucket,s3_key=annotation.s3_key,annotation_set_id=identifier,
            task=annotation.task,annotation_format=annotation.annotation_format,references=[],
            normalization_version=1 if annotation.metadata.get("hub_normalization") is not None else None))
    return files


def export_plan(storage: StorageContext, dataset_id: UUID, name: str, version: str | None,
        cvat_jobs: dict[str, list[str]] | None = None) -> ExportPlan:
    if cvat_jobs is not None and version is not None:
        raise ValueError("Job downloads read the live workspace, not a frozen version")
    assets = None if cvat_jobs is None else sorted({bytes.fromhex(digest) for hashes in cvat_jobs.values() for digest in hashes})
    files = live_files(storage, dataset_id, assets) if version is None else frozen_files(storage, dataset_id, version)
    normalized = {item.normalization_version for item in files if item.annotation_set_id is not None}
    if normalized - {1, None}:
        raise ValueError(f"Unsupported annotation normalization versions: {normalized}")
    if normalized == {1,None}:
        raise ValueError("Live contains both source and canonical labels; finish Live normalization before exporting")
    canonical = normalized == {1} or (not normalized and version is None)
    image_hashes = {item.content_sha256 for item in files if item.annotation_set_id is None}
    paths: dict[str, str] = {}
    result: list[ExportFile] = []
    for item in files:
        path = item.path
        if canonical:
            if item.annotation_set_id is None:
                if item.mime is None:
                    raise ValueError(f"Image MIME missing in export: sha256={item.content_sha256}")
                path = canonical_image_path(item.content_sha256,item.mime)
            else:
                path = f"annotations/{item.task}/{item.original_name}"
        path = archive_path(path)
        if path in paths:
            if paths[path] == item.content_sha256:
                raise ValueError(f"Archive chứa tên file lặp: {path}")
            original = PurePosixPath(path)
            path = f"{original.parent}/{item.content_sha256}__{original.name}"
            if path in paths:
                raise ValueError(f"Không phân biệt được hai file trong ZIP: {path}")
        paths[path] = item.content_sha256
        references = [] if item.annotation_set_id is None else [
            ExportReference(original_path=source_path,original_name=source_name,content_sha256=digest)
            for source_path,source_name,digest in storage.database.annotation_reference_rows(dataset_id,item.annotation_set_id)
            if digest in image_hashes]
        result.append(item.model_copy(update={"path":path,"references":references}))
    if version is None:
        dataset = storage.database.dataset(dataset_id)
        if dataset is None:
            raise ValueError(f"Dataset disappeared while preparing export: dataset_id={dataset_id}")
        schemas = dataset["metadata"].get("kie_schemas")
    else:
        source = _require_version_by_dataset(storage, dataset_id, version)
        schemas = read_manifest(storage.s3, source["manifest_uri"]).get("kie_schemas")
    return ExportPlan(dataset_id=dataset_id,pretty_name=name,dataset_version=version,
        kie_schemas=None if schemas is None else DatasetKieSchemas.model_validate(schemas),
        working_revision=storage.database.workspace_content_revision(dataset_id) if version is None else None,
        created_at=datetime.now(UTC),files=result,cvat_jobs=cvat_jobs)
