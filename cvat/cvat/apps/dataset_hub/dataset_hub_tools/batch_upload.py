"""Upload a directory tree through the existing CLI commands with an explicit mapping.

Example plan: {"datasets": [{"directory": "dla/hitab", "slug": "dla-table-hitab",
"pretty_name": "Hitab", "label_format": "custom", "labels": "labels",
"task": "object-detection"}]}. Every images/ directory under --root must be mapped.
task declares the dataset purpose and label task; task_categories adds other intended tasks.
Use label_format=manifest and manifest="labels/manifest.json" for original formats.
--dry-run validates every entry locally without registering datasets or contacting Hub.
"""
import argparse
import json
import os
import subprocess
import sys
from collections import deque
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from storage_client.api import StorageApiConnector
from storage_client.custom_labels import stream_custom_to_coco
from storage_client.dataset_uploader import validate_upload_inputs
from storage_client.dataset_tasks import validate_task_categories
from storage_client.uploader import walk_images
from storage_client.workspace_upload import annotation_references
from dataset_hub_tools.upload_dataset_full import resolve_dataset_id


class BatchDataset(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    directory: str = Field(min_length=1)
    slug: str = Field(min_length=1)
    pretty_name: str = Field(min_length=1)
    label_format: Literal["custom", "coco", "manifest"]
    labels: str
    task: str
    task_categories: list[str] = Field(default_factory=list)
    manifest: str | None = None
    dataset_id: UUID | None = None


class BatchPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    datasets: list[BatchDataset] = Field(min_length=1)


class BatchResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    directory: str
    slug: str
    dataset_id: UUID | None
    status: Literal["validated", "running", "completed", "failed"]
    images: int
    bytes: int
    error: str | None


def under_root(root: Path, relative: str) -> Path:
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"Plan path escapes its root: root={root}, path={relative!r}")
    return path


def inspect_plan(root: Path, plan: BatchPlan) -> list[BatchResult]:
    if not root.is_dir():
        raise ValueError(f"Dataset root is not a directory: {root}")
    expected = {(path.parent).resolve() for path in root.rglob("images") if path.is_dir()}
    directories = [under_root(root, item.directory) for item in plan.datasets]
    if len(set(directories)) != len(directories) or len({item.slug for item in plan.datasets}) != len(plan.datasets):
        raise ValueError("Plan contains duplicate directories or slugs")
    identifiers = [item.dataset_id for item in plan.datasets if item.dataset_id is not None]
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("Plan maps several directories into the same dataset ID")
    if set(directories) != expected:
        raise ValueError(f"Plan must cover the images/ directories exactly: unmapped={sorted(str(p) for p in expected-set(directories))}, "
                         f"missing={sorted(str(p) for p in set(directories)-expected)}")
    results: list[BatchResult] = []
    for item, directory in zip(plan.datasets, directories, strict=True):
        labels = under_root(directory, item.labels)
        images = directory / "images"
        records = list(walk_images(images))
        if not records:
            raise ValueError(f"No supported images: {images}")
        if item.label_format == "custom":
            with TemporaryDirectory(prefix="hub-batch-preflight-") as temporary:
                conversion = stream_custom_to_coco(images, labels, None, Path(temporary), 1000)
                conversion.sources.connection.close()
        elif item.label_format == "manifest":
            if item.manifest is None:
                raise ValueError(f"Manifest path is required: {item.directory}")
            validate_upload_inputs(images, labels, under_root(directory, item.manifest))
        else:
            annotation_references([labels])
        results.append(BatchResult(directory=item.directory, slug=item.slug, dataset_id=item.dataset_id,
            status="validated", images=len(records), bytes=sum(record.size_bytes for record in records), error=None))
    return results


def write_report(path: Path, results: list[BatchResult]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps({"complete": all(row.status == "completed" for row in results),
        "datasets": [row.model_dump(mode="json") for row in results]}, ensure_ascii=False, indent=2))
    temporary.replace(path)


def run_cli(command: list[str], log_path: Path, environment: dict[str, str], secret: str) -> None:
    tail: deque[str] = deque(maxlen=15)
    with log_path.open("a") as log, subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                                    text=True, env=environment) as process:
        if process.stdout is None:
            raise RuntimeError("CLI output pipe was not created")
        for line in process.stdout:
            safe = line.replace(secret, "<redacted>")
            log.write(safe)
            log.flush()
            print(safe, end="", file=sys.stderr, flush=True)
            tail.append(safe)
        code = process.wait()
    if code:
        raise RuntimeError(f"CLI failed: exit={code}, log={log_path}, detail={''.join(tail)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--checkpoint-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    plan = BatchPlan.model_validate_json(args.plan.read_bytes())
    results = inspect_plan(args.root, plan)
    write_report(args.report, results)
    if args.dry_run:
        print(json.dumps({"dry_run": True, "datasets": len(results), "images": sum(row.images for row in results),
                          "bytes": sum(row.bytes for row in results), "report": str(args.report)}))
        return
    key = os.environ.get("DATASET_HUB_API_KEY", "")
    if not key:
        parser.error("Set DATASET_HUB_API_KEY")
    api = StorageApiConnector(args.api_url, 5, key)
    for index, item in enumerate(plan.datasets):
        try:
            selected_tasks = validate_task_categories(api, [item.task, *item.task_categories])
            identifier, _ = resolve_dataset_id(api, item.slug, item.pretty_name, item.dataset_id, selected_tasks)
            results[index] = results[index].model_copy(update={"dataset_id": identifier, "status": "running"})
            write_report(args.report, results)
            work = args.checkpoint_dir.resolve() / str(identifier)
            work.mkdir(parents=True, exist_ok=True)
            source = under_root(args.root, item.directory)
            checkpoint = str(work / "images.sqlite")
            common = ["--api-url", args.api_url, "--dataset-id", str(identifier)]
            if item.label_format == "manifest":
                if item.manifest is None:
                    raise ValueError(f"Manifest path is required: {item.directory}")
                command = [sys.executable, "-m", "dataset_hub_tools.upload_dataset_full", *common,
                    "--images", str(source/"images"), "--labels", str(under_root(source, item.labels)),
                    "--manifest", str(under_root(source, item.manifest)), "--slug", item.slug,
                    "--pretty-name", item.pretty_name, "--checkpoint", checkpoint]
            else:
                command = [sys.executable, "-m", "dataset_hub_tools.update_dataset", *common, "update",
                    "--images", str(source/"images"), "--labels", str(under_root(source, item.labels)),
                    "--label-format", item.label_format, "--task", item.task, "--checkpoint", checkpoint]
            for task in selected_tasks:
                command.extend(["--dataset-task", task])
            run_cli(command, work/"cli.log", dict(os.environ), key)
            results[index] = results[index].model_copy(update={"status": "completed"})
        except (RuntimeError, ValueError, OSError) as error:
            results[index] = results[index].model_copy(update={"status": "failed", "error": str(error).replace(key, "<redacted>")})
        write_report(args.report, results)
        print(results[index].model_dump_json(), flush=True)
    if any(row.status == "failed" for row in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
