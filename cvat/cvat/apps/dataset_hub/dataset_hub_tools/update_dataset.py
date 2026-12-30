"""Edit working data; frozen versions remain immutable.

Use DATASET_HUB_API_KEY for authentication:
    python -m dataset_hub_tools.update_dataset --api-url http://localhost:8086 \
        --dataset-id UUID update --images ./images --labels ./labels.json
    python -m dataset_hub_tools.update_dataset --api-url http://localhost:8086 \
        --dataset-id UUID diff --before v1
    python -m dataset_hub_tools.update_dataset --api-url http://localhost:8086 \
        --dataset-id UUID resume --update-id UUID

Custom input (matching images/page.jpeg and labels/page.labels.json):
    python -m dataset_hub_tools.update_dataset --api-url http://localhost:8086 \
        --dataset-id UUID update --images ./images --labels ./labels \
        --label-format custom --dry-run
    python -m dataset_hub_tools.update_dataset --api-url http://localhost:8086 \
        --dataset-id UUID update --images ./images --labels ./labels \
        --label-format custom

Custom JSON: {"pages":{"0":{"boxes":[{"bbox":[100,200,900,950],
"label":"Table","content":"OCR text or HTML"}]}}}. Bboxes are normalized
0–1000 corners, converted to pixels using each image's dimensions. The label
file must share the image's relative stem; .json and .labels.json are accepted.
If a label file has multiple pages, --custom-page 0 explicitly selects page 0
for the matching image. Other pages are not imported.

For sample folders containing document.labels.json and document_page_0001.png,
use --label-format custom --samples ./example instead of --images/--labels.
Relative folders, label paths, document IDs, zero-based page indexes and source
page counts are retained in image attributes and the canonical COCO artifact.
All JSON pages are imported: key "0" matches page_0001, key "1" page_0002.
An optional <image stem>.attrs.json object beside a page image is merged into
that image's attrs (not into COCO); relative_path and custom_source still win.
Each document's page images must sit beside its labels file. Page image filenames
must be unique across the dataset. Raw PDFs must already be rendered to images. Missing or ambiguous
matches fail before upload. Images without a label file remain unlabeled.
Content is preserved verbatim as COCO text and CVAT's editable content attribute
(up to 65535 characters per box); source labels are not modified.

Portable installation on another machine:
    python -m pip install dataset_hub_cli-0.1.18-py3-none-any.whl
    dataset-hub --api-url https://your-cvat --dataset-id UUID update \
        --label-format custom --samples ./example

Audio datasets (voice recordings + whole-file ASR transcripts, JSONL or CSV):
    dataset-hub-register ... --dataset-task automatic-speech-recognition   # registers media_kind=audio
    dataset-hub --api-url https://your-cvat --dataset-id UUID update \
        --audio ./recordings --labels ./transcripts.jsonl
Each transcript record is {"file_name": "call_001.wav", "text": "..."}; CSV uses the
same two columns. Recordings are decoded on upload; unplayable files are quarantined.
To correct transcripts, edit the file and upload it again under the same name: it
replaces that earlier upload as a whole.

A few random images with only their labels, for a quick look:
    dataset-hub --api-url https://your-cvat --dataset-id UUID sample --count 20

Images with an existing filename replace that logical image. --remove accepts an
image SHA-256 from assets/search. Uploads enter working data first; a failed CVAT
apply is resumable using the update ID reported in working-state.
"""

import argparse
import csv
import json
import logging
import os
import secrets
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4, uuid5
from pydantic import BaseModel, ConfigDict

from storage_client.api import StorageApiConnector
from storage_client.annotation_uploader import upload_annotation, file_sha256
from storage_client.dataset_downloader import _iter_pages, download_dataset
from storage_client.dataset_sampler import download_samples
from storage_client.dataset_tasks import add_dataset_tasks, validate_task_categories
from storage_client.uploader import upload_directory
from storage_client.custom_labels import stream_custom_to_coco, stream_samples_to_coco
from storage_client.workspace_upload import operation_directory, operation_lock, read_operation, save_operation, new_operation, annotation_references
from storage_client.kie_schema import parse_dataset_schemas


class WorkingState(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    base_version: str | None
    reverting_to: str | None
    generation: int


def positive_integer(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError(f"value must be positive: value={value!r}")
    return parsed


SPEECH_TASKS = frozenset({"automatic-speech-recognition"})
TRANSCRIPT_FORMATS = {"jsonl": "application/x-ndjson", "csv": "text/csv"}


def transcript_format(arguments: argparse.Namespace) -> str:
    """jsonl or csv, from --label-format or the label file's suffix."""
    if arguments.label_format in TRANSCRIPT_FORMATS:
        return arguments.label_format
    suffix = arguments.labels.suffix.lower() if arguments.labels is not None else ""
    if suffix in {".jsonl", ".ndjson"}:
        return "jsonl"
    if suffix == ".csv":
        return "csv"
    raise ValueError(f"Transcripts must be JSONL or CSV; pass --label-format jsonl|csv: {arguments.labels}")


def count_transcripts(path: Path, label_format: str) -> int:
    """Check every record names a file and carries text before anything is uploaded."""
    with path.open(encoding="utf-8-sig", newline="") as handle:
        if label_format == "csv":
            rows = list(csv.DictReader(handle))
        else:
            rows = [json.loads(line) for line in handle if line.strip()]
    for number, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise TypeError(f"Transcript record {number} is not an object: {path}")
        if not isinstance(row.get("file_name"), str) or not row["file_name"].strip():
            raise ValueError(f"Transcript record {number} has no file_name: {path}")
        if not isinstance(row.get("text"), str):
            raise ValueError(f"Transcript record {number} has no text: {path}")  # noqa: TRY004 — missing field
    if not rows:
        raise ValueError(f"Transcript file has no records: {path}")
    return len(rows)


def active_transcript_files(api: StorageApiConnector, dataset_id: UUID, task: str) -> set[str]:
    """Names of the transcript files currently in use. The Hub replaces a transcript file only when
    a file with the same name is uploaded again; a new name adds a second transcript per recording."""
    names: set[str] = set()
    for item in _iter_pages(api, "/v1/annotation-sets/search", dataset_id, {"active_only": True, "effective_only": True}):
        if item.get("task") != task:
            continue
        metadata = item.get("metadata")
        marker = metadata.get("hub_normalization") if isinstance(metadata, dict) else None
        source = marker.get("source_name") if isinstance(marker, dict) else None
        name = source if isinstance(source, str) else item.get("original_name")
        if isinstance(name, str):
            names.add(name)
    return names


def update_speech(arguments: argparse.Namespace, api: StorageApiConnector) -> None:
    """Audio datasets: upload recordings, then attach one transcript file (JSONL/CSV).

    This mirrors the web wizard: recordings are not edited in CVAT, so there is
    no workspace update or job reopening, only ingest and a validated commit.
    """
    if arguments.remove:
        raise ValueError("--remove is not supported for audio datasets yet; remove files from the web viewer")
    if arguments.images is None and arguments.labels is None:
        raise ValueError("Supply --audio (recording folder), --labels (transcripts), or both")
    if arguments.images is not None and not arguments.images.is_dir():
        raise ValueError(f"Audio directory does not exist: {arguments.images}")
    task = arguments.task if arguments.task in SPEECH_TASKS else "automatic-speech-recognition"
    label_format = None
    if arguments.labels is not None:
        if not arguments.labels.is_file():
            raise ValueError(f"Transcript file does not exist: {arguments.labels}")
        label_format = transcript_format(arguments)
        count_transcripts(arguments.labels, label_format)
        active = active_transcript_files(api, arguments.dataset_id, task)
        if active and arguments.labels.name not in active and not arguments.add_transcripts:
            raise ValueError(
                f"This dataset already has transcripts from {sorted(active)}. Uploading {arguments.labels.name!r} under a new "
                "name would give recordings a second transcript. To correct transcripts, edit that file and upload it "
                "again with the same name (it replaces the previous upload as a whole); pass --add-transcripts only "
                "if the new file covers different recordings.")
    selected_tasks = validate_task_categories(api, arguments.dataset_task or [task])
    add_dataset_tasks(api, arguments.dataset_id, selected_tasks)
    result: dict[str, object] = {"phase": "completed", "media_kind": "audio"}
    if arguments.images is not None:
        checkpoint = arguments.checkpoint or arguments.images.resolve().parent / f".audio-{arguments.dataset_id}.sqlite"
        summary = upload_directory(custom_sources={}, source=arguments.images, dataset_id=arguments.dataset_id,
            source_system="workspace-cli", checkpoint_path=checkpoint, api_url=arguments.api_url,
            api_key=arguments.api_key, batch_size=arguments.batch_size, concurrency=arguments.concurrency,
            max_attempts=arguments.max_attempts, chunk_size_bytes=arguments.chunk_size_mib * 1024 * 1024)
        result.update({"scanned_files": summary.scanned_files, "new_in_hub_storage": summary.new_images,
                       "already_in_hub_storage": summary.duplicate_in_lake, "quarantined": summary.failed_files})
        if summary.failed_files:
            # Transcripts must not be attached on top of a partial ingest; fix or drop the files first.
            print(json.dumps(result, ensure_ascii=False, indent=2))
            raise RuntimeError(f"Audio ingest rejected {len(summary.failed_files)} file(s); accepted recordings remain in working data")
    if arguments.labels is not None and label_format is not None:
        digest = file_sha256(arguments.labels, arguments.chunk_size_mib * 1024 * 1024)
        # Same file -> same annotation set ID, so re-running replays instead of adding a duplicate.
        labels = upload_annotation(source=arguments.labels, annotation_set_id=uuid5(arguments.dataset_id, f"transcripts:{digest}"),
            dataset_id=arguments.dataset_id, task=task, annotation_format=label_format,
            media_type=TRANSCRIPT_FORMATS[label_format], source_system="workspace-cli", created_by="workspace-cli",
            assets=[], metadata={"input_format": label_format, "cli_source_sha256": digest}, supersedes=None,
            api_url=arguments.api_url, api_key=arguments.api_key, max_attempts=arguments.max_attempts,
            chunk_size_bytes=arguments.chunk_size_mib * 1024 * 1024, strict_match=True)
        result.update({"annotation_set_id": str(labels.annotation_set_id), "transcript_format": label_format,
                       "replayed": labels.replayed})
    print(json.dumps(result, ensure_ascii=False, indent=2))


def update(arguments: argparse.Namespace, api: StorageApiConnector) -> None:
    if api.require_dataset(arguments.dataset_id).get("media_kind") == "audio":
        update_speech(arguments, api)
        return
    if arguments.task in SPEECH_TASKS:
        raise ValueError("Speech transcripts need an audio dataset; register it with --media-kind audio")
    annotation_files: list[Path] = getattr(arguments, "annotation_files", [])
    if arguments.images is None and arguments.labels is None and not annotation_files and not arguments.remove:
        raise ValueError("Supply --images, --labels, or --remove")
    if arguments.images is not None and not arguments.images.is_dir():
        raise ValueError(f"Image directory does not exist: {arguments.images}")
    if arguments.labels is not None and not arguments.labels.is_file():
        raise ValueError(f"COCO label file does not exist: {arguments.labels}")
    if arguments.labels is not None:
        annotation_files = [arguments.labels]
    if len(annotation_files) > 100:
        raise ValueError("At most 100 annotation shards per update; increase --annotation-shard-size")
    references = annotation_references(annotation_files)
    selected_tasks = validate_task_categories(api, arguments.dataset_task or ([arguments.task] if annotation_files else []))
    add_dataset_tasks(api, arguments.dataset_id, selected_tasks)
    checkpoint = arguments.checkpoint or (arguments.images.resolve().parent if arguments.images else Path.cwd()) / f".workspace-{arguments.dataset_id}.sqlite"
    directory = operation_directory(checkpoint, arguments.api_url, arguments.dataset_id, arguments.images,
                                    annotation_files, arguments.task, arguments.remove, arguments.label_format)
    with operation_lock(directory):
        operation = read_operation(directory)
        state = WorkingState.model_validate(api.get_required(f"/v1/datasets/{arguments.dataset_id}/working-state"))
        if operation is not None and operation.phase == "completed":
            if state.generation != operation.completed_generation or state.reverting_to is not None:
                raise ValueError("Dataset changed since this upload completed; use a new --checkpoint for a new operation")
            print(json.dumps({"phase": "completed", "replayed": True, "update_id": str(operation.update_id)}))
            return
        if state.reverting_to is not None and (operation is None or state.reverting_to != f"@update/{operation.update_id}"):
            raise ValueError(f"Another update is pending: {state.reverting_to}; use dataset-hub resume with its update ID")
        if operation is None or operation.phase == "images":
            preflight = api.post(f"/v1/datasets/{arguments.dataset_id}/workspace/preflight", {
                "task": arguments.task, "annotation_references": sorted(references), "remove_hashes": arguments.remove})
            print(json.dumps({"phase": "preflight", **preflight}), file=sys.stderr, flush=True)
            if operation is None:
                operation = new_operation(state.generation)
                save_operation(directory, operation)
            if arguments.images is not None:
                summary = upload_directory(custom_sources=arguments.custom_sources, source=arguments.images,
                    dataset_id=arguments.dataset_id, source_system="workspace-cli", checkpoint_path=checkpoint,
                    api_url=arguments.api_url, api_key=arguments.api_key, batch_size=arguments.batch_size,
                    concurrency=arguments.concurrency, max_attempts=arguments.max_attempts,
                    chunk_size_bytes=arguments.chunk_size_mib * 1024 * 1024)
                if summary.failed_files:
                    raise RuntimeError(f"Image ingest failed: {summary.failed_files}; accepted images remain in working data")
            operation = operation.model_copy(update={"phase": "annotations"})
            save_operation(directory, operation)
        if operation.phase == "annotations":
            staged: list[Path] = []
            for index, source in enumerate(annotation_files):
                target = directory / f"labels-{index:04d}.json"
                shutil.copyfile(source, target)
                staged.append(target)
            update_id = operation.update_id
            def upload_shard(item: tuple[int, Path]) -> str:
                index, path = item
                digest = file_sha256(path, arguments.chunk_size_mib * 1024 * 1024)
                labels = upload_annotation(source=path, annotation_set_id=uuid5(update_id, f"{index}:{digest}"),
                    dataset_id=arguments.dataset_id, task=arguments.task, annotation_format="coco",
                    media_type="application/json", source_system="workspace-cli", created_by="workspace-cli", assets=[],
                    metadata={"input_format": arguments.label_format, "custom_page": arguments.custom_page,
                              "shard_index": index, "shard_count": len(staged), "cli_source_sha256": digest},
                    supersedes=None, api_url=arguments.api_url, api_key=arguments.api_key,
                    max_attempts=arguments.max_attempts, chunk_size_bytes=arguments.chunk_size_mib * 1024 * 1024,
                    strict_match=True)
                print(json.dumps({"phase": "annotations", "shard": index + 1, "total": len(staged),
                    "annotation_id": str(labels.annotation_set_id)}), file=sys.stderr, flush=True)
                return str(labels.annotation_set_id)
            with ThreadPoolExecutor(max_workers=min(arguments.concurrency, 4)) as executor:
                identifiers = list(executor.map(upload_shard, enumerate(staged)))
            operation = operation.model_copy(update={"phase": "applying", "annotation_ids": identifiers})
            save_operation(directory, operation)
        print(json.dumps({"phase": "applying", "update_id": str(operation.update_id),
                          "checkpoint": str(directory)}), file=sys.stderr, flush=True)
        result = api.post(f"/v1/datasets/{arguments.dataset_id}/workspace/updates", {
            "update_id": str(operation.update_id), "expected_generation": operation.generation,
            "remove_hashes": arguments.remove, "annotation_set_ids": operation.annotation_ids})
        completed = WorkingState.model_validate(result)
        save_operation(directory, operation.model_copy(update={"phase": "completed", "completed_generation": completed.generation}))
        print(json.dumps({"phase": "completed", "update_id": str(operation.update_id), **result}, ensure_ascii=False, indent=2))


def diff(arguments: argparse.Namespace, api: StorageApiConnector) -> None:
    state = WorkingState.model_validate(api.get_required(f"/v1/datasets/{arguments.dataset_id}/working-state"))
    result = api.post(f"/v1/datasets/{arguments.dataset_id}/versions/diff", {
        "before": arguments.before or state.base_version, "after": arguments.after,
        "offset": arguments.offset, "limit": 60,
    })
    print(json.dumps(result, ensure_ascii=False, indent=2))


def resume(arguments: argparse.Namespace, api: StorageApiConnector) -> None:
    print(json.dumps(api.post(f"/v1/datasets/{arguments.dataset_id}/workspace/updates/{arguments.update_id}/resume", {}), indent=2))


def upload_schema(arguments: argparse.Namespace, api: StorageApiConnector) -> None:
    schemas = parse_dataset_schemas(json.loads(arguments.file.read_text(encoding="utf-8-sig")))
    state = WorkingState.model_validate(api.get_required(f"/v1/datasets/{arguments.dataset_id}/working-state"))
    if state.reverting_to is not None:
        raise ValueError(f"Resume the pending operation before uploading a schema: {state.reverting_to}")
    identifier = uuid4()
    print(json.dumps({"phase": "applying", "update_id": str(identifier)}), file=sys.stderr, flush=True)
    result = api.post(f"/v1/datasets/{arguments.dataset_id}/workspace/updates", {
        "update_id": str(identifier), "expected_generation": state.generation,
        "remove_hashes": [], "annotation_set_ids": [], "kie_schemas": schemas.model_dump(mode="json", exclude_none=True)})
    print(json.dumps({"phase": "completed", "update_id": str(identifier), **result}, ensure_ascii=False, indent=2))


def download(arguments: argparse.Namespace, api: StorageApiConnector) -> None:
    api.require_dataset(arguments.dataset_id)
    output = arguments.output or Path(f"dataset-{arguments.dataset_id}")
    result = download_dataset(
        dataset_id=arguments.dataset_id,
        output_dir=output,
        api_url=arguments.api_url,
        api_key=arguments.api_key,
        concurrency=arguments.concurrency,
        max_attempts=arguments.max_attempts,
        dataset_version=arguments.version,
    )
    print(json.dumps({
        "dataset_id": str(result.dataset_id),
        "version": result.dataset_version or "working",
        "images": result.n_images,
        "annotation_sets": result.n_annotation_sets,
        "rotated_images": result.n_rotated_images,
        "images_with_conflicting_orientations": result.n_conflicting_images,
        "output": str(output.resolve()),
        "images_dir": str(result.images_dir.resolve()),
        "annotations_dir": str(result.annotations_dir.resolve()),
    }, ensure_ascii=False, indent=2))


def sample(arguments: argparse.Namespace, api: StorageApiConnector) -> None:
    output = arguments.output or Path(f"dataset-{arguments.dataset_id}-sample")
    result = download_samples(
        dataset_id=arguments.dataset_id,
        output_dir=output,
        api_url=arguments.api_url,
        api_key=arguments.api_key,
        count=arguments.count,
        seed=arguments.seed if arguments.seed is not None else secrets.randbelow(1_000_000),
        dataset_version=arguments.version,
        labeled_only=not arguments.include_unlabeled,
        concurrency=arguments.concurrency,
        max_attempts=arguments.max_attempts,
    )
    print(json.dumps({
        "dataset_id": str(result.dataset_id),
        "version": result.dataset_version or "working",
        "seed": result.seed,
        "images": result.n_images,
        "images_without_labels": result.n_unlabeled_images,
        "labels": result.labels,
        "partial_documents": result.partial_documents,
        "output": str(output.resolve()),
    }, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--api-key", default=os.environ.get("DATASET_HUB_API_KEY"))
    parser.add_argument("--dataset-id", required=True, type=UUID)
    commands = parser.add_subparsers(required=True)
    edit = commands.add_parser("update")
    edit.add_argument("--samples", type=Path, help="Custom sample root containing document labels and rendered page images")
    edit.add_argument("--images", type=Path)
    edit.add_argument("--audio", type=Path, dest="images", help="Recording folder for an audio dataset (same as --images)")
    edit.add_argument("--labels", type=Path, help="COCO JSON, Custom labels, or ASR transcripts (JSONL/CSV)")
    edit.add_argument("--label-format", choices=["coco", "custom", "jsonl", "csv"], default="coco",
        help="jsonl/csv apply to ASR transcripts; the file suffix is used when omitted")
    edit.add_argument("--add-transcripts", action="store_true",
        help="Allow a transcript file with a new name when the dataset already has transcripts from another file")
    edit.add_argument("--custom-page", help="Page key for paired Custom --images/--labels input; --samples imports all pages")
    edit.add_argument("--dry-run", action="store_true", help="Validate local input without network requests")
    edit.add_argument("--task", help="Label task; default object-detection, or automatic-speech-recognition for transcripts")
    edit.add_argument("--dataset-task", action="append", help="Add an intended dataset task; repeat for multiple tasks. Omit to use the uploaded label task")
    edit.add_argument("--remove", action="append", default=[])
    edit.add_argument("--checkpoint", type=Path, help="Defaults to a dataset-specific checkpoint beside the image directory")
    edit.add_argument("--batch-size", type=positive_integer, default=500, help="Files per server batch (maximum 1000)")
    edit.add_argument("--concurrency", type=positive_integer, default=8, help="Concurrent S3 uploads (maximum 128)")
    edit.add_argument("--max-attempts", type=positive_integer, default=5, help="Attempts for transient HTTP and S3 failures")
    edit.add_argument("--chunk-size-mib", type=positive_integer, default=8, help="Read buffer per upload in MiB")
    edit.add_argument("--annotation-shard-size", type=positive_integer, default=1000,
        help="Images per generated Custom COCO shard")
    edit.set_defaults(handler=update)
    comparison = commands.add_parser("diff")
    comparison.add_argument("--before")
    comparison.add_argument("--after", help="Omit to compare with working data")
    comparison.add_argument("--offset", type=int, default=0)
    comparison.set_defaults(handler=diff)
    recovery = commands.add_parser("resume")
    recovery.add_argument("--update-id", type=UUID, required=True)
    recovery.set_defaults(handler=resume)
    schema = commands.add_parser("schema", help="Set shared or schema_id-specific KIE schemas, including on an empty dataset")
    schema.add_argument("--file", type=Path, required=True)
    schema.add_argument("--dry-run", action="store_true", help="Validate schema JSON without network requests")
    schema.set_defaults(handler=upload_schema)
    downloader = commands.add_parser("download", help="Download images and annotations")
    downloader.add_argument("--output", type=Path, help="Default: ./dataset-<dataset-id>")
    downloader.add_argument("--version", help="Frozen version; omit to download working data")
    downloader.add_argument("--concurrency", type=positive_integer, default=16)
    downloader.add_argument("--max-attempts", type=positive_integer, default=5)
    downloader.set_defaults(handler=download)

    sampler = commands.add_parser("sample", help="Download a few random images with only their labels")
    sampler.add_argument("--count", type=positive_integer, default=50, help="Number of images (default 50, maximum 1000)")
    sampler.add_argument("--output", type=Path, help="Empty or new directory; default: ./dataset-<dataset-id>-sample")
    sampler.add_argument("--version", help="Frozen version; omit to sample working data")
    sampler.add_argument("--seed", type=int, help="Repeat the seed printed by an earlier run to get the same images")
    sampler.add_argument("--include-unlabeled", action="store_true", help="Also pick images that have no labels")
    sampler.add_argument("--concurrency", type=positive_integer, default=16)
    sampler.add_argument("--max-attempts", type=positive_integer, default=5)
    sampler.set_defaults(handler=sample)
    arguments = parser.parse_args()
    if arguments.handler is sample and arguments.count > 1000:
        parser.error("sample --count is at most 1000; use download for the whole dataset")
    if not arguments.api_key and not getattr(arguments, "dry_run", False):
        parser.error("Set DATASET_HUB_API_KEY or supply --api-key")
    arguments.custom_sources = {}
    if arguments.handler is update and arguments.task is None and arguments.label_format not in TRANSCRIPT_FORMATS \
            and not (arguments.labels is not None and arguments.labels.suffix.lower() in {".jsonl", ".ndjson", ".csv"}):
        arguments.task = "object-detection"
    logging.basicConfig(level=logging.INFO)
    if arguments.handler is upload_schema and arguments.dry_run:
        print(parse_dataset_schemas(json.loads(arguments.file.read_text(encoding="utf-8-sig"))).model_dump_json(indent=2))
        return
    if arguments.handler is update and arguments.label_format == "custom":
        if arguments.task not in {"object-detection", "key-information-extraction", "visual-question-answering"}:
            parser.error("Custom supports object-detection, key-information-extraction or visual-question-answering")
        if arguments.samples is not None:
            if arguments.images is not None or arguments.labels is not None or arguments.custom_page is not None:
                parser.error("--samples imports every page; do not combine with --images, --labels, or --custom-page")
            image_root = arguments.samples
        else:
            if arguments.images is None or arguments.labels is None:
                parser.error("Custom requires --samples or both --images and --labels directories")
            image_root = arguments.images
        with TemporaryDirectory(prefix="hub-custom-") as directory:
            output = Path(directory)
            conversion = stream_samples_to_coco(arguments.samples, output, arguments.annotation_shard_size) \
                if arguments.samples is not None else stream_custom_to_coco(
                    arguments.images, arguments.labels, arguments.custom_page, output,
                    arguments.annotation_shard_size)
            if arguments.dry_run:
                print(json.dumps({"format": "custom", "images_with_labels": conversion.image_count,
                    "documents": conversion.document_count, "boxes": conversion.box_count,
                    "annotation_shards": len(conversion.shards), "categories": list(conversion.categories),
                    "task_categories": list(dict.fromkeys(arguments.dataset_task or [arguments.task]))},
                    ensure_ascii=False, indent=2))
                return
            converted_arguments = argparse.Namespace(**{**vars(arguments), "labels": None,
                "images": image_root, "annotation_files": list(conversion.shards),
                "custom_sources": conversion.sources})
            update(converted_arguments, StorageApiConnector(arguments.api_url, arguments.max_attempts, arguments.api_key))
        return
    if getattr(arguments, "samples", None) is not None:
        parser.error("--samples applies to --label-format custom")
    if getattr(arguments, "custom_page", None) is not None:
        parser.error("--custom-page applies to --label-format custom")
    speech_labels = getattr(arguments, "labels", None) is not None and arguments.labels.suffix.lower() in {".jsonl", ".ndjson", ".csv"}
    if arguments.handler is update and (arguments.task in SPEECH_TASKS or arguments.label_format in TRANSCRIPT_FORMATS or speech_labels):
        if arguments.task not in {None, *SPEECH_TASKS}:
            parser.error("JSONL/CSV transcripts apply to --task automatic-speech-recognition")
        arguments.task = "automatic-speech-recognition"
        if arguments.dry_run:
            label_format = transcript_format(arguments) if arguments.labels is not None else None
            print(json.dumps({"dry_run": True, "media_kind": "audio",
                "transcripts": count_transcripts(arguments.labels, label_format) if label_format else 0,
                "transcript_format": label_format, "server_preflight": "not_run"}))
            return
    if getattr(arguments, "dry_run", False):
        if arguments.images is None and arguments.labels is None and not arguments.remove:
            parser.error("Supply --images, --labels, or --remove")
        if arguments.images is not None and not arguments.images.is_dir():
            parser.error(f"Image directory does not exist: {arguments.images}")
        references = annotation_references([arguments.labels] if arguments.labels else [])
        print(json.dumps({"dry_run": True, "annotation_references": len(references),
                          "remove_hashes": arguments.remove, "server_preflight": "not_run",
                          "task_categories": list(dict.fromkeys(arguments.dataset_task or ([arguments.task] if arguments.labels else [])))}))
        return
    arguments.handler(arguments, StorageApiConnector(
        arguments.api_url,
        getattr(arguments, "max_attempts", 5),
        arguments.api_key,
    ))


if __name__ == "__main__":
    main()
