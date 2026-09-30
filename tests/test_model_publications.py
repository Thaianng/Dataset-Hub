"""Release safety uses real folders and locks; API evidence must pin one immutable revision."""

from datetime import UTC, datetime
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

from storage_api.ivp import IvpDeployment, IvpRevision
from storage_api.model_publications import Publication, validate_release
from storage_api.publish_remote import PublishJob, checkpoint_identity, checkpoint_path, release_checkpoint


def test_release_requires_exact_verified_revision() -> None:
    now = datetime.now(UTC)
    publication = Publication(id=uuid4(), run_name="run", repository="owner/model", state="ready",
        checkpoint="/runs/run/output/v1/checkpoint-1", revision_id="rev1", deployment_id="deploy1",
        verified_model_version_id="version1", verified_at=now, released_at=None, error=None, created_at=now, updated_at=now)
    revision = IvpRevision(id="version1", repository="owner/model", revision_id="rev1", status="COMPLETED",
        manifest={"file_count": 3, "total_size": 100})
    deployment = IvpDeployment(id="deploy1", deployment_name="test", model_version_id="version1",
        model_repository="owner/model", model_revision="rev1", endpoint_url="https://example.test", gateway_model_name=None,
        status="RUNNING", cluster_id="cluster1", inference_service="custom", runtime_uri="runtime", cluster_url="https://cluster.test",
        cpu_request=1, cpu_limit=1, memory_request=1, memory_limit=1, gpu_type=None, gpu_profile="gpu",
        gpu_limit=1, envs=None, command=None, arguments=None, replicas=1, openai_compatible=True)
    validate_release(publication, revision, deployment)
    for patch in ({"state": "uploaded"}, {"verified_at": None}, {"verified_model_version_id": "old"},
                  {"repository": "owner/other"}, {"revision_id": "old"}, {"deployment_id": "other"}):
        with pytest.raises(ValueError, match="exact revision"):
            validate_release(publication.model_copy(update=patch), revision, deployment)
    with pytest.raises(ValueError):
        validate_release(publication, revision.model_copy(update={"status": "UPLOADING"}), deployment)
    with pytest.raises(ValueError):
        validate_release(publication, revision, deployment.model_copy(update={"model_version_id": "new"}))
    with pytest.raises(ValueError):
        validate_release(publication, revision, deployment.model_copy(update={"status": "FAILED"}))


def test_release_preserves_other_artifacts_and_rejects_changed_or_running_checkpoint(tmp_path: Path) -> None:
    run = tmp_path / "runs/run1"
    checkpoint = run / "output/v1/checkpoint-1"
    checkpoint.mkdir(parents=True)
    weights = checkpoint / "model.safetensors"
    weights.write_bytes(b"checkpoint")
    other = run / "output/v1/checkpoint-2"
    other.mkdir()
    (other / "model.safetensors").write_bytes(b"other")
    log = run / "output/v1/logging.jsonl"
    log.write_text('{"loss":0.1}\n')
    directory = tmp_path / "publications/pub1"
    (directory / "model").mkdir(parents=True)
    (directory / "model/config.json").write_text("{}")
    identity = checkpoint_identity(checkpoint)
    (directory / "checkpoint-identity.json").write_text(json.dumps(identity))
    job = PublishJob(repository="owner/model", checkpoint=str(checkpoint), run_directory=str(run),
        server="https://example.test", alias="run1", lineage={"run": "run1"})
    (run / "train.pid").write_text(str(os.getpid()))
    with pytest.raises(ValueError, match="running"):
        release_checkpoint(job, directory)
    (run / "train.pid").unlink()
    weights.write_bytes(b"replaced")
    with pytest.raises(ValueError, match="changed"):
        release_checkpoint(job, directory)
    assert weights.exists() and log.exists()
    (directory / "checkpoint-identity.json").write_text(json.dumps(checkpoint_identity(checkpoint)))
    release_checkpoint(job, directory)
    assert not checkpoint.exists() and not (directory / "model").exists()
    assert (other / "model.safetensors").read_bytes() == b"other"
    assert log.exists()
    release_checkpoint(job, directory)
    with pytest.raises(ValueError, match="outside"):
        checkpoint_path(run, str(tmp_path / "checkpoint-1"))
    link = run / "output/v1/checkpoint-link"
    link.symlink_to(other)
    with pytest.raises(ValueError, match="symlink"):
        checkpoint_path(run, str(link))
