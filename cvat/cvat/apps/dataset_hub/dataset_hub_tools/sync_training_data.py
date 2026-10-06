"""Synchronize Frontier-style Data/<task>/<dataset> folders with resumable uploads and immutable Hub versions.

A stat fingerprint avoids hashing unchanged image bytes. Hub generation and version
checks invalidate the cache after external edits. Source files are checked again
before freezing; changing input fails explicitly and never publishes a matching claim.
"""
import argparse
import fcntl
import hashlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel, ConfigDict, JsonValue, TypeAdapter

from dataset_hub_tools.upload_dataset_full import resolve_dataset_id
from storage_client.api import StorageApiConnector
from storage_client.annotation_uploader import upload_annotation, file_sha256
from storage_client.custom_labels import stream_custom_to_coco
from storage_client.dataset_tasks import add_dataset_tasks, validate_task_categories
from storage_client.uploader import CheckpointHashes, upload_directory, walk_images

FAMILY_TASKS = {"dla": "object-detection", "ocr_plain": "image-text-to-text", "ocr": "image-text-to-text",
    "vqa": "visual-question-answering", "kie": "image-text-to-text"}


class DatasetIdentity(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    dataset_id: UUID
    slug: str
    pretty_name: str
    metadata: dict[str, JsonValue]


class DatasetSearch(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    items: list[DatasetIdentity]


class AssetHash(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    content_sha256: str


class AssetPage(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    items: list[AssetHash]
    next_cursor: str | None


def obsolete_hashes(api: StorageApiConnector, identifier: UUID, source_hashes: set[str]) -> list[str]:
    current: set[str] = set()
    cursor: str | None = None
    while True:
        page = AssetPage.model_validate(api.post("/v1/assets/search", {"dataset_id": str(identifier), "limit": 500, "cursor": cursor}))
        current.update(item.content_sha256 for item in page.items)
        if page.next_cursor is None:
            return sorted(current - source_hashes)
        if page.next_cursor == cursor:
            raise ValueError(f"Asset pagination cursor did not advance: dataset={identifier}, cursor={cursor}")
        cursor = page.next_cursor


class WorkingGeneration(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    generation: int
    reverting_to: str | None


class SourceLabel(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    source_file: str | None = None
    source_files: list[str] | None = None


class SyncedDataset(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    directory: str
    dataset_id: UUID
    version: str
    fingerprint: str
    generation: int
    images: int
    uploaded_files: int
    reused: bool


class SyncReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    state: Literal["running", "succeeded", "failed"]
    datasets: list[SyncedDataset]
    error: str | None


def save_json(path: Path, value: BaseModel) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(value.model_dump_json(indent=2))
    temporary.replace(path)


def source_fingerprint(directory: Path) -> str:
    digest = hashlib.sha256()
    paths = sorted([*(record.absolute_path for record in walk_images(directory / "images")),
        *(path for path in (directory / "labels").rglob("*") if path.is_file())])
    if not paths:
        raise ValueError(f"Dataset is empty: {directory}")
    for path in paths:
        stat = path.stat()
        digest.update(json.dumps([path.relative_to(directory).as_posix(), stat.st_size,
            stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino], separators=(",", ":")).encode())
    return digest.hexdigest()


def scan_directories(root: Path) -> list[Path]:
    if not root.is_dir():
        raise ValueError(f"Data directory does not exist: {root}")
    discovered: list[Path] = []
    for current, children, _ in os.walk(root):
        if "images" in children:
            discovered.append(Path(current))
            children.remove("images")
        if "labels" in children:
            children.remove("labels")
    directories = sorted(discovered)
    if not directories:
        raise ValueError(f"Expected Data/<task>/<dataset>/images and labels directories: {root}")
    for directory in directories:
        parts = directory.relative_to(root).parts
        family = parts[0] if parts else ""
        if len(parts) != 2 or family not in FAMILY_TASKS or not (directory / "labels").is_dir():
            raise ValueError(f"Unsupported Data folder: {directory}; tasks={sorted(FAMILY_TASKS)}; labels/ is required")
    return directories


def dataset_identity(api: StorageApiConnector, root: Path, directory: Path, task: str) -> DatasetIdentity:
    relative = directory.relative_to(root).as_posix()
    mapped = DatasetSearch.model_validate(api.post("/v1/datasets/search", {
        "metadata_contains": {"frontier_directory": relative}, "limit": 200})).items
    if len(mapped) > 1:
        raise ValueError(f"Several Hub datasets map to {relative}: {[str(item.dataset_id) for item in mapped]}")
    if mapped:
        identity = mapped[0]
        add_dataset_tasks(api, identity.dataset_id, [task])
        return identity
    slug = relative.replace("_", "-").replace("/", "-").lower()
    identifier, _ = resolve_dataset_id(api, slug, directory.name.replace("_", " ").title(), None, [task])
    identity = DatasetIdentity.model_validate(api.get_required(f"/v1/datasets/{identifier}"))
    return DatasetIdentity.model_validate(api.patch(f"/v1/datasets/{identifier}", {
        "metadata": {**identity.metadata, "frontier_directory": relative}}))


def invalidate_image_cache(images: Path, work: Path) -> None:
    """Invalidate resumed bytes after metadata-preserving file edits; retain all other checkpoints."""
    index = work / "image-stamps.json"
    adapter = TypeAdapter(dict[str, tuple[int, int, int, int]])
    previous = adapter.validate_json(index.read_bytes()) if index.exists() else {}
    current: dict[str, tuple[int, int, int, int]] = {}
    for record in walk_images(images):
        stat = record.absolute_path.stat()
        current[record.relative_path] = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino)
    changed = [path for path, stamp in current.items() if previous.get(path) != stamp]
    checkpoint = work / "images.sqlite"
    if checkpoint.exists() and changed:
        with sqlite3.connect(checkpoint) as connection:
            connection.executemany("DELETE FROM landing_checkpoint WHERE source_root=? AND relative_path=?",
                [(str(images.resolve()), path) for path in changed])
            connection.executemany("DELETE FROM upload_inventory WHERE relative_path=? AND context_key IN "
                "(SELECT context_key FROM upload_context WHERE source_root=?)",
                [(path, str(images.resolve())) for path in changed])
    temporary = index.with_suffix(".tmp")
    temporary.write_bytes(adapter.dump_json(current))
    temporary.replace(index)


def raw_shards(directory: Path, target: Path) -> list[tuple[Path, list[str]]]:
    """Retain complete documents and all image references, including multi-page QA/KIE."""
    paths = sorted((directory / "labels").rglob("*.json"))
    if not paths:
        raise ValueError(f"No JSON labels found: {directory / 'labels'}")
    shards: list[tuple[Path, list[str]]] = []
    shard_size = max(1000, (len(paths) + 79) // 80)
    for offset in range(0, len(paths), shard_size):
        records: list[str] = []
        assets: set[str] = set()
        for path in paths[offset:offset + shard_size]:
            original: JsonValue = json.loads(path.read_text())
            label = SourceLabel.model_validate(original)
            if not isinstance(original, dict):
                raise ValueError(f"Label must be a JSON object: {path}")
            references = label.source_files if label.source_files is not None else [label.source_file] if label.source_file else []
            if not references:
                raise ValueError(f"Label must declare source_file or source_files: {path}")
            for reference in references:
                image = (directory / "images" / reference).resolve()
                if not image.is_relative_to((directory / "images").resolve()) or not image.is_file():
                    raise ValueError(f"Label references a missing image or escapes images/: label={path}, reference={reference}")
            record = {**original, "images": references, "file_name": references[0], "source_label": path.relative_to(directory / "labels").as_posix()}
            if any(record[name] != value for name, value in original.items()):
                raise ValueError(f"Source label contains conflicting images, file_name or source_label fields: {path}")
            records.append(json.dumps(record, ensure_ascii=False))
            assets.update(references)
        shard = target / f"labels-{offset // shard_size:04d}.jsonl"
        shard.write_text("\n".join(records) + "\n")
        shards.append((shard, sorted(assets)))
    return shards


def synchronize_dataset(api: StorageApiConnector, root: Path, directory: Path, state_dir: Path,
                        api_url: str, key: str, run_id: UUID) -> SyncedDataset:
    relative = directory.relative_to(root).as_posix()
    task = FAMILY_TASKS[directory.relative_to(root).parts[0]]
    validate_task_categories(api, [task])
    identity = dataset_identity(api, root, directory, task)
    work = state_dir / str(identity.dataset_id)
    work.mkdir(parents=True, exist_ok=True)
    fingerprint = source_fingerprint(directory)
    generation = WorkingGeneration.model_validate(api.get_required(f"/v1/datasets/{identity.dataset_id}/working-state"))
    if generation.reverting_to is not None:
        raise ValueError(f"Dataset has an unfinished workspace update: dataset={identity.dataset_id}, update={generation.reverting_to}")
    cache = work / "state.json"
    if cache.exists():
        previous = SyncedDataset.model_validate_json(cache.read_bytes())
        if previous.fingerprint == fingerprint and previous.generation == generation.generation:
            api.get_required(f"/v1/datasets/{identity.dataset_id}/versions/{previous.version}")
            return previous.model_copy(update={"reused": True, "uploaded_files": 0})
    target = work / fingerprint
    target.mkdir(exist_ok=True)
    if directory.relative_to(root).parts[0] == "dla":
        conversion = stream_custom_to_coco(directory / "images", directory / "labels", None, target, 2000)
        shards = [(path, []) for path in conversion.shards]
        sources = conversion.sources
        format_name = "coco"
    else:
        shards = raw_shards(directory, target)
        sources = None
        format_name = "jsonl"
    invalidate_image_cache(directory / "images", work)
    try:
        upload = upload_directory(source=directory / "images", dataset_id=identity.dataset_id,
            source_system="training-sync", checkpoint_path=work / "images.sqlite", api_url=api_url, api_key=key,
            batch_size=500, concurrency=4, max_attempts=5, chunk_size_bytes=16 * 1024 * 1024, custom_sources=sources if sources is not None else {})
    finally:
        if sources is not None:
            sources.connection.close()
    if upload.failed_files:
        raise RuntimeError(f"Image upload failed: dataset={relative}, files={upload.failed_files}")
    identifiers: list[str] = []
    for path, references in shards:
        digest = file_sha256(path, 1024 * 1024)
        hashes = upload.content_hashes.hashes_for(references) if isinstance(upload.content_hashes, CheckpointHashes) else [upload.content_hashes[value] for value in references]
        annotation = upload_annotation(source=path, annotation_set_id=uuid5(identity.dataset_id, f"sync:{task}:{fingerprint}:{digest}"),
            dataset_id=identity.dataset_id, task=task, annotation_format=format_name,
            media_type="application/json" if format_name == "coco" else "application/x-ndjson",
            source_system="training-sync", created_by="training-sync", assets=hashes,
            metadata={"source_directory": str(directory), "source_fingerprint": fingerprint}, supersedes=None,
            api_url=api_url, api_key=key, max_attempts=5, chunk_size_bytes=16 * 1024 * 1024, strict_match=True)
        identifiers.append(str(annotation.annotation_set_id))
    if fingerprint != source_fingerprint(directory):
        raise ValueError(f"Source Data changed during synchronization: {directory}; retry after writes finish")
    paths = list(upload.content_hashes)
    all_hashes = upload.content_hashes.hashes_for(paths) if isinstance(upload.content_hashes, CheckpointHashes) else [upload.content_hashes[path] for path in paths]
    removed = obsolete_hashes(api, identity.dataset_id, set(all_hashes))
    current = WorkingGeneration.model_validate(api.get_required(f"/v1/datasets/{identity.dataset_id}/working-state"))
    if current.generation != generation.generation:
        raise ValueError(f"Hub dataset changed during synchronization: dataset={identity.dataset_id}, expected_generation={generation.generation}, actual_generation={current.generation}; retry after the other edit finishes")
    for offset in range(0, max(1, len(removed)), 10000):
        current = WorkingGeneration.model_validate(api.post(f"/v1/datasets/{identity.dataset_id}/workspace/updates", {
            "update_id": str(uuid5(run_id, relative + fingerprint + str(offset))), "expected_generation": current.generation,
            "remove_hashes": removed[offset:offset + 10000], "annotation_set_ids": identifiers}))
    version = f"sync-{run_id.hex}-{fingerprint[:12]}-g{current.generation}"
    if api.get_optional(f"/v1/datasets/{identity.dataset_id}/versions/{version}") is None:
        api.post("/v1/versions", {"dataset_id": str(identity.dataset_id), "dataset_name": identity.slug.replace("/", "--"),
            "dataset_version": version, "created_by": "training-sync", "selector": {"dataset_id": str(identity.dataset_id)},
            "split": {"train": 100, "val": 0, "test": 0}})
    frozen_generation = WorkingGeneration.model_validate(api.get_required(f"/v1/datasets/{identity.dataset_id}/working-state"))
    if frozen_generation.generation != current.generation:
        raise ValueError(f"Hub dataset changed while freezing version: dataset={identity.dataset_id}; version is not attached to training")
    if fingerprint != source_fingerprint(directory):
        raise ValueError(f"Source Data changed while freezing Hub version: {directory}; this version is not attached to training")
    result = SyncedDataset(directory=relative, dataset_id=identity.dataset_id, version=version,
        fingerprint=fingerprint, generation=current.generation, images=upload.scanned_files,
        uploaded_files=upload.uploaded_files, reused=False)
    save_json(cache, result)
    return result


def synchronize(root: Path, api_url: str, key: str, run_id: UUID, state_dir: Path, report: Path) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    completed: list[SyncedDataset] = []
    try:
        with (state_dir / "sync.lock").open("a") as lock:
            print("Waiting for the shared data synchronization lock", flush=True)
            # ponytail: serialize shared source writes; use per-dataset locks if synchronization queues grow.
            fcntl.flock(lock, fcntl.LOCK_EX)
            directories = scan_directories(root)
            fingerprints = {str(directory): source_fingerprint(directory) for directory in directories}
            api = StorageApiConnector(api_url, 5, key)
            for directory in directories:
                completed.append(synchronize_dataset(api, root, directory, state_dir, api_url, key, run_id))
                save_json(report, SyncReport(state="running", datasets=completed, error=None))
                print(completed[-1].model_dump_json(), flush=True)
            if scan_directories(root) != directories or any(source_fingerprint(directory) != fingerprints[str(directory)] for directory in directories):
                raise ValueError("Data directory changed during synchronization; versions are not attached to training")
            save_json(report, SyncReport(state="succeeded", datasets=completed, error=None))
    except (OSError, ValueError, RuntimeError) as error:
        save_json(report, SyncReport(state="failed", datasets=completed, error=str(error).replace(key, "<redacted>")))
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--run", type=UUID, required=True)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    key = os.environ.get("DATASET_HUB_API_KEY", "")
    if not key:
        parser.error("DATASET_HUB_API_KEY is required")
    synchronize(args.root.resolve(), args.api_url, key, args.run, args.state_dir, args.report)


if __name__ == "__main__":
    main()
