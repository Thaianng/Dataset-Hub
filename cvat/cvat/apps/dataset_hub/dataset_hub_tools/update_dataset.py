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
    python -m pip install dataset_hub_cli-0.1.15-py3-none-any.whl
    dataset-hub --api-url https://your-cvat --dataset-id UUID update \
        --label-format custom --samples ./example

Images with an existing filename replace that logical image. --remove accepts an
image SHA-256 from assets/search. Uploads enter working data first; a failed CVAT
apply is resumable using the update ID reported in working-state.
"""

import argparse
import json
import logging
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4, uuid5
from pydantic import BaseModel, ConfigDict

from storage_client.api import StorageApiConnector
from storage_client.annotation_uploader import upload_annotation, file_sha256
from storage_client.dataset_downloader import download_dataset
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


def update(arguments: argparse.Namespace, api: StorageApiConnector) -> None:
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
        "output": str(output.resolve()),
        "images_dir": str(result.images_dir.resolve()),
        "annotations_dir": str(result.annotations_dir.resolve()),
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
    edit.add_argument("--labels", type=Path)
    edit.add_argument("--label-format", choices=["coco", "custom"], default="coco")
    edit.add_argument("--custom-page", help="Page key for paired Custom --images/--labels input; --samples imports all pages")
    edit.add_argument("--dry-run", action="store_true", help="Validate local input without network requests")
    edit.add_argument("--task", default="object-detection")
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
    arguments = parser.parse_args()
    if not arguments.api_key and not getattr(arguments, "dry_run", False):
        parser.error("Set DATASET_HUB_API_KEY or supply --api-key")
    arguments.custom_sources = {}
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
