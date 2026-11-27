"""Read working membership using the same image and label selection as freezing."""

from uuid import UUID
import pyarrow as pa
from pydantic import ConfigDict

from storage_api.deps import StorageContext
from storage_api.models import VersionSelector
from storage_api.revert_models import RevertMember
from storage_api.versioning import build_dataset_state


class WorkspaceMember(RevertMember):
    model_config = ConfigDict(extra="ignore", frozen=True, ser_json_bytes="hex", val_json_bytes="hex")
    dataset_id: UUID
    seq: int
    s3_bucket: str
    s3_key: str
    mime: str
    size_bytes: int
    # None với dataset audio.
    width: int | None = None
    height: int | None = None
    phash64: int | None = None


def working_members(storage: StorageContext, dataset_id: UUID) -> list[WorkspaceMember]:
    rows = [{"seq": seq, "content_sha256": digest, "annotation_set_ids": [str(value) for value in labels], "split": split or ""}
        for batch in storage.database.stream_members(VersionSelector(dataset_id=dataset_id), storage.database.sequence_watermark(), 10000)
        for seq, digest, labels, split in batch]
    if not rows:
        return []
    table = pa.Table.from_pylist(rows, schema=pa.schema([
        ("seq", pa.int64()), ("content_sha256", pa.binary(32)), ("annotation_set_ids", pa.list_(pa.string())), ("split", pa.string()),
    ]))
    return [WorkspaceMember.model_validate(row) for row in build_dataset_state(storage.database, dataset_id, table).to_pylist()]
