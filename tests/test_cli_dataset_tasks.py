"""Run the packaged CLI against a live Hub using disposable datasets."""

import json
import os
import subprocess
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import pytest
from PIL import Image
from pydantic import BaseModel, ConfigDict

from storage_client.dataset_tasks import DatasetTaskMetadata
from storage_client.dataset_uploader import UploadManifest


class DatasetInfo(DatasetTaskMetadata):
    updated_at: datetime
    n_assets: int
    n_annotation_sets: int


class DatasetSearch(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    items: tuple[DatasetInfo, ...]


def run_cli(python: str, module: str, arguments: list[str]) -> subprocess.CompletedProcess[str]:
    environment = dict(os.environ)
    environment.pop("PYTHONPATH", None)
    command = [python, "-m", module, *arguments]
    result = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=180, check=False)
    secret = environment["DATASET_HUB_API_KEY"]
    return subprocess.CompletedProcess([value.replace(secret, "<redacted>") for value in command],
        result.returncode, result.stdout.replace(secret, "<redacted>"), result.stderr.replace(secret, "<redacted>"))


def test_packaged_cli_declares_tasks_and_preserves_resume_metadata(tmp_path: Path) -> None:
    api_url = os.environ.get("DATASET_HUB_API_URL")
    key = os.environ.get("DATASET_HUB_API_KEY")
    if api_url is None or key is None:
        pytest.skip("Set DATASET_HUB_API_URL and DATASET_HUB_API_KEY for the live CLI integration")
    python = os.environ["DATASET_HUB_CLI_PYTHON"]
    identifiers: list[UUID] = [uuid4() for _ in range(3)]
    registered, full, batch = identifiers
    with httpx.Client(base_url=api_url, headers={"X-API-Key": key}, timeout=30) as api:
        try:
            register = ["--api-url", api_url, "--api-key", key, "--max-attempts", "2",
                        "--dataset-id", str(registered), "--slug", f"cli-task-{registered}",
                        "--pretty-name", "CLI task smoke"]
            created = run_cli(python, "dataset_hub_tools.register_dataset", register + [
                "--dataset-task", "object-detection", "--dataset-task", "image-classification",
                "--dataset-task", "object-detection"])
            assert created.returncode == 0, created.stderr
            initial = DatasetInfo.model_validate(api.get(f"/v1/datasets/{registered}").raise_for_status().json())
            assert initial.task_categories == ("object-detection", "image-classification")
            addition = register + ["--dataset-task", "text-recognition"]
            added = run_cli(python, "dataset_hub_tools.register_dataset", addition)
            assert added.returncode == 0, added.stderr
            before_replay = DatasetInfo.model_validate(api.get(f"/v1/datasets/{registered}").raise_for_status().json())
            replay = run_cli(python, "dataset_hub_tools.register_dataset", addition)
            assert replay.returncode == 0, replay.stderr
            after_replay = DatasetInfo.model_validate(api.get(f"/v1/datasets/{registered}").raise_for_status().json())
            assert after_replay.task_categories == ("object-detection", "image-classification", "text-recognition")
            assert after_replay.updated_at == before_replay.updated_at
            found = DatasetSearch.model_validate(api.post("/v1/datasets/search", json={
                "query": f"cli-task-{registered}", "task_categories": ["text-recognition"],
            }).raise_for_status().json())
            assert [item.dataset_id for item in found.items] == [registered]
            invalid_id = uuid4()
            rejected = run_cli(python, "dataset_hub_tools.register_dataset", [
                "--api-url", api_url, "--api-key", key, "--max-attempts", "2",
                "--dataset-id", str(invalid_id), "--slug", f"cli-invalid-{invalid_id}",
                "--pretty-name", "Invalid task smoke", "--dataset-task", "not-a-real-task"])
            assert rejected.returncode != 0 and "Unknown dataset tasks" in rejected.stderr
            assert api.get(f"/v1/datasets/{invalid_id}").status_code == 404

            root = tmp_path / "batch"
            source = root / "ocr"
            images, labels = source / "images", source / "labels"
            images.mkdir(parents=True)
            labels.mkdir()
            Image.new("RGB", (64, 64), (80, 125, 199)).save(images / "line.png")
            (labels / "ocr.jsonl").write_text(json.dumps({"file_name": "line.png", "text": "CLI task smoke"}) + "\n")
            manifest = labels / "manifest.json"
            manifest.write_text(json.dumps({"annotations": [{
                "annotation_set_id": str(uuid4()), "path": "ocr.jsonl", "task": "text-recognition",
                "annotation_format": "jsonl", "media_type": "application/x-ndjson",
                "assets": ["line.png"], "metadata": {}, "supersedes": None,
            }]}))
            upload = ["--api-url", api_url, "--dataset-id", str(full), "--slug", f"cli-full-{full}",
                      "--images", str(images), "--labels", str(labels), "--manifest", str(manifest)]
            uploaded = run_cli(python, "dataset_hub_tools.upload_dataset_full", upload)
            assert uploaded.returncode == 0, uploaded.stderr
            inferred = DatasetInfo.model_validate(api.get(f"/v1/datasets/{full}").raise_for_status().json())
            assert inferred.task_categories == ("text-recognition",)
            resumed = run_cli(python, "dataset_hub_tools.upload_dataset_full", upload + [
                "--dataset-task", "visual-question-answering", "--dataset-task", "image-text-to-text"])
            assert resumed.returncode == 0, resumed.stderr
            retained = DatasetInfo.model_validate(api.get(f"/v1/datasets/{full}").raise_for_status().json())
            assert retained.task_categories == ("text-recognition", "visual-question-answering", "image-text-to-text")
            assert retained.n_assets == inferred.n_assets == 1
            assert retained.n_annotation_sets == inferred.n_annotation_sets == 1

            updated = run_cli(python, "dataset_hub_tools.update_dataset", [
                "--api-url", api_url, "--dataset-id", str(registered), "update", "--images", str(images),
                "--dataset-task", "image-segmentation", "--checkpoint", str(tmp_path / "update.sqlite")])
            assert updated.returncode == 0, updated.stderr
            changed = DatasetInfo.model_validate(api.get(f"/v1/datasets/{registered}").raise_for_status().json())
            assert changed.task_categories == (*after_replay.task_categories, "image-segmentation")

            plan = tmp_path / "plan.json"
            original = UploadManifest.model_validate_json(manifest.read_bytes())
            manifest.write_text(original.model_copy(update={"annotations": [
                item.model_copy(update={"annotation_set_id": uuid4()}) for item in original.annotations
            ]}).model_dump_json())
            plan.write_text(json.dumps({"datasets": [{"directory": "ocr", "slug": f"cli-batch-{batch}",
                "pretty_name": "CLI batch task smoke", "dataset_id": str(batch), "label_format": "manifest",
                "labels": "labels", "manifest": "labels/manifest.json", "task": "text-recognition",
                "task_categories": ["visual-question-answering"]}]}))
            report = tmp_path / "report.json"
            result = run_cli(python, "dataset_hub_tools.batch_upload", ["--api-url", api_url,
                "--root", str(root), "--plan", str(plan), "--checkpoint-dir", str(tmp_path / "checkpoints"),
                "--report", str(report)])
            assert result.returncode == 0, result.stderr
            grouped = DatasetInfo.model_validate(api.get(f"/v1/datasets/{batch}").raise_for_status().json())
            assert grouped.task_categories == ("text-recognition", "visual-question-answering")
        finally:
            for identifier in identifiers:
                assert api.delete(f"/v1/datasets/{identifier}").status_code in {204, 404}
