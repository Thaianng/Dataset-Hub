"""Real Bash execution checks GPU ownership; real files check sync receipts and multi-image labels."""
import json
import os
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from storage_api.training_scripts import ScriptTrainingRequest, effective_script, sync_token_allows
from dataset_hub_tools.sync_training_data import raw_shards, source_fingerprint, scan_directories
from uuid import uuid4


def test_gpu_settings_come_from_launcher(tmp_path: Path) -> None:
    startup = tmp_path / "gpu-env.sh"
    startup.write_text('export CUDA_VISIBLE_DEVICES=2,3 NPROC_PER_NODE=2\nreadonly CUDA_VISIBLE_DEVICES NPROC_PER_NODE\n')
    script = tmp_path / "train.sh"
    script.write_text(effective_script('''#!/usr/bin/env bash
set -euo pipefail
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0,1}"
export NPROC_PER_NODE=99
printf '%s %s\\n' "$CUDA_VISIBLE_DEVICES" "$NPROC_PER_NODE"
bash -c 'printf "%s %s\\n" "$CUDA_VISIBLE_DEVICES" "$NPROC_PER_NODE"'
'''))
    result = subprocess.run(["bash", str(script)], env={**os.environ, "BASH_ENV": str(startup)}, capture_output=True, text=True, check=True)
    assert result.stdout.splitlines() == ["2,3 2", "2,3 2"]


@pytest.mark.parametrize("script", ['export CUDA_VISIBLE_DEVICES=0 OMP_NUM_THREADS=8', 'CUDA_VISIBLE_DEVICES=0 python train.py', 'export CUDA_VISIBLE_DEVICES=0; echo x', 'if true; then'])
def test_invalid_script_fails_before_launch(script: str) -> None:
    with pytest.raises(ValueError):
        effective_script(script)


def test_shell_startup_cannot_be_overridden() -> None:
    with pytest.raises(ValidationError, match="reserved"):
        ScriptTrainingRequest(filename="a.sh", content="true", working_directory="/tmp", data_root="/tmp",
            gpu_devices=[0], environment={"BASH_ENV": "/tmp/override"})


def test_multi_image_documents_and_source_changes(tmp_path: Path) -> None:
    folder = tmp_path / "kie" / "records"
    (folder / "images").mkdir(parents=True)
    (folder / "labels").mkdir()
    for name in ("p1.png", "p2.png"):
        (folder / "images" / name).write_bytes(b"image")
    original = {"source_files": ["p1.png", "p2.png"], "question": "number?", "answer": "12", "pages": {"0": {"fields": []}}}
    label = folder / "labels" / "doc.json"
    label.write_text(json.dumps(original))
    assert scan_directories(tmp_path) == [folder]
    before = source_fingerprint(folder)
    output = tmp_path / "shards"
    output.mkdir()
    shard, references = raw_shards(folder, output)[0]
    record = json.loads(shard.read_text())
    assert references == ["p1.png", "p2.png"]
    assert all(record[key] == value for key, value in original.items())
    assert record["images"] == references
    label.write_text(json.dumps({**original, "answer": "13"}))
    # The fingerprint reads file metadata, not contents. This rewrite keeps the size and can land in the
    # same filesystem timestamp tick as the first write, so date it the way a later edit would be.
    stat = label.stat()
    os.utime(label, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    assert source_fingerprint(folder) != before
    (folder / "images" / "p2.png").unlink()
    with pytest.raises(ValueError, match="missing image"):
        raw_shards(folder, output)


def test_sync_token_cannot_touch_other_services() -> None:
    run_id = uuid4()
    assert sync_token_allows("POST", "/v1/annotations/validate", run_id)
    assert sync_token_allows("POST", f"/v1/training/scripts/{run_id}/sync-finished", run_id)
    assert not sync_token_allows("POST", "/v1/training/scripts", run_id)
    assert not sync_token_allows("DELETE", f"/v1/datasets/{uuid4()}", run_id)
    assert not sync_token_allows("POST", f"/v1/training/scripts/{uuid4()}/sync-finished", run_id)
    assert not sync_token_allows("POST", "/v1/mlops/deployments", run_id)


def test_resumed_images_detect_changes_even_when_mtime_is_preserved(tmp_path: Path) -> None:
    from dataset_hub_tools.sync_training_data import invalidate_image_cache
    from storage_client.checkpoint import CheckpointConnector
    from storage_client.uploader import walk_images
    images = tmp_path / "images"
    work = tmp_path / "work"
    images.mkdir()
    work.mkdir()
    for name in ("changed.png", "same.png"):
        (images / name).write_bytes(b"aaaa")
    invalidate_image_cache(images, work)
    checkpoint = CheckpointConnector(work / "images.sqlite")
    context = checkpoint.bind_context("http://localhost", str(uuid4()), str(images.resolve()))
    records = list(walk_images(images))
    checkpoint.add_inventory(context, records)
    checkpoint.mark_inventory_committed(context, [(record, "a" * 64) for record in records])
    checkpoint.close()
    changed = images / "changed.png"
    stat = changed.stat()
    changed.write_bytes(b"bbbb")
    os.utime(changed, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    invalidate_image_cache(images, work)
    checkpoint = CheckpointConnector(work / "images.sqlite")
    assert checkpoint.inventory_progress(context)["committed_files"] == 1
    assert checkpoint.inventory_hashes(context, ["same.png"]) == ["a" * 64]
    checkpoint.close()


def test_script_inspection_matches_bash_paths_without_executing_commands(tmp_path: Path) -> None:
    from storage_api.training_script_inspection import ScriptInspectionRequest, inspect_script
    root = tmp_path / "Dataset-Hub"
    run = root / "runs" / str(uuid4())
    run.mkdir(parents=True)
    content = '''#!/usr/bin/env bash
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/../.." && pwd)"
DATA_ROOT="${DATA_ROOT:-${REPO_ROOT}/Data}"
MODEL_PATH="${MODEL_PATH:-/weights/base model}"
DLA_VERSION="${DLA_VERSION:-v5.2}"
OUTPUT_DIR="${OUTPUT_DIR:-${REPO_ROOT}/outputs/model-${DLA_VERSION}}"
printf '%s\\n' "$REPO_ROOT" "$DATA_ROOT" "$MODEL_PATH" "$OUTPUT_DIR"
'''
    script = run / "train.sh"
    script.write_text(content)
    body = ScriptInspectionRequest(filename="train.sh", content=content, working_directory=None, data_root=None, environment={})
    result = inspect_script(body, str(tmp_path))
    actual = subprocess.run(["bash", str(script)], env={"PATH": os.environ["PATH"]}, capture_output=True, text=True, check=True).stdout.splitlines()
    assert result.working_directory == actual[0]
    assert result.data_root == actual[1]
    assert [item.path for item in result.paths if item.kind in ("model", "output")] == actual[2:]
    env_content = content + 'source "${REPO_ROOT}/.env"\nsource "${REPO_ROOT}/.venv/bin/activate"\n'
    result = inspect_script(body.model_copy(update={"content": env_content}), str(tmp_path))
    assert next(item.path for item in result.paths if item.kind == "environment_file") == str(root / ".env")
    assert next(item.path for item in result.paths if item.kind == "virtual_environment") == str(root / ".venv/bin/activate")
    marker = tmp_path / "must-not-run"
    dynamic = f'MODEL_PATH="$(touch {marker}; echo /dynamic)"\nif false; then\nDATA_ROOT="/conditional"\nfi\n'
    result = inspect_script(body.model_copy(update={"content": dynamic}), str(tmp_path))
    assert not marker.exists()
    assert all(item.status == "unresolved" for item in result.paths if item.kind in ("model", "data_root"))
