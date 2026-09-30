import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest

from storage_client.api import StorageProtocolError, decode_response
from storage_client.uploader import walk_images
from storage_client.workspace_upload import new_operation, operation_directory, operation_lock, read_operation, save_operation
from storage_api.workspace_preflight import CapacityLoad, ReopeningJob, capacity_conflicts


def test_symlink_and_durable_operation(tmp_path: Path) -> None:
    images = tmp_path / 'images'
    images.mkdir()
    (images / 'a.png').write_bytes(b'image')
    link = tmp_path / 'linked'
    link.symlink_to(images, target_is_directory=True)
    assert [row.relative_path for row in walk_images(link)] == ['a.png']
    labels = tmp_path / 'labels.json'
    labels.write_text('{"images": []}')
    copied = tmp_path / 'regenerated.json'
    copied.write_bytes(labels.read_bytes())
    identifier = uuid4()
    checkpoint = tmp_path / 'checkpoint.sqlite'
    directory = operation_directory(checkpoint, 'https://hub', identifier, images, [labels], 'object-detection', [], 'coco')
    assert directory == operation_directory(checkpoint, 'https://hub/', identifier, link, [copied], 'object-detection', [], 'coco')
    with operation_lock(directory):
        operation = new_operation(3)
        save_operation(directory, operation)
        assert read_operation(directory) == operation
        with pytest.raises(RuntimeError, match='already running'):
            with operation_lock(directory):
                pass
    labels.write_text('{"images": [{"file_name":"a.png"}]}')
    assert directory != operation_directory(checkpoint, 'https://hub', identifier, images, [labels], 'object-detection', [], 'coco')


def test_capacity_reopening_thresholds() -> None:
    jobs = [ReopeningJob(job_id=323, assignee_id=1, images=50)]
    load = CapacityLoad(assignee_id=1, active_jobs=9, active_images=100, max_jobs=10, max_images=150)
    assert capacity_conflicts(jobs, [load]) == []
    assert 'jobs_after=11' in capacity_conflicts(jobs, [load.model_copy(update={'active_jobs': 10})])[0]
    assert 'images_after=151' in capacity_conflicts(jobs, [load.model_copy(update={'active_images': 101})])[0]


def test_protocol_error_redacts_credentials() -> None:
    with pytest.raises(StorageProtocolError) as captured:
        decode_response(b'<html>secret-token</html>', 'text/html', 'GET', '/v1/me', 200, 'secret-token')
    assert 'secret-token' not in str(captured.value)
    assert 'non-JSON' in str(captured.value)
    assert '/v1/me' in str(captured.value)


def test_full_and_batch_dry_run_need_no_server(tmp_path: Path) -> None:
    source = tmp_path / 'dataset'
    images = source / 'images'
    labels = source / 'labels'
    images.mkdir(parents=True)
    labels.mkdir()
    (images / 'a.png').write_bytes(b'image')
    (labels / 'original.json').write_text('{"text":"hello"}')
    manifest = labels / 'manifest.json'
    manifest.write_text(json.dumps({'annotations': [{
        'annotation_set_id': str(uuid4()), 'path': 'original.json',
        'task': 'image-text-to-text', 'annotation_format': 'json',
        'media_type': 'application/json', 'assets': ['a.png'], 'metadata': {}, 'supersedes': None,
    }]}))
    environment = dict(os.environ)
    environment.pop('DATASET_HUB_API_KEY', None)
    command = [sys.executable, '-m', 'dataset_hub_tools.upload_dataset_full', '--api-url', 'http://127.0.0.1:1',
               '--images', str(images), '--labels', str(labels), '--manifest', str(manifest), '--slug', 'dry-run', '--dry-run']
    result = subprocess.run(command, capture_output=True, text=True, env=environment, timeout=15)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['dry_run'] is True
    plan = tmp_path / 'plan.json'
    plan.write_text(json.dumps({'datasets': [{'directory': 'dataset', 'slug': 'dry-run', 'pretty_name': 'Dry run',
        'label_format': 'manifest', 'labels': 'labels', 'manifest': 'labels/manifest.json', 'task': 'image-text-to-text'}]}))
    report = tmp_path / 'report.json'
    result = subprocess.run([sys.executable, '-m', 'dataset_hub_tools.batch_upload', '--api-url', 'http://127.0.0.1:1',
        '--root', str(tmp_path), '--plan', str(plan), '--checkpoint-dir', str(tmp_path/'checkpoints'),
        '--report', str(report), '--dry-run'], capture_output=True, text=True, env=environment, timeout=15)
    assert result.returncode == 0, result.stderr
    assert json.loads(report.read_text())['datasets'][0]['status'] == 'validated'
    assert not (tmp_path/'checkpoints').exists()
