"""Runs on Coder: export a self-contained model and upload through the official IVP SDK."""

import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Literal

from pydantic import BaseModel, Field


class PublishJob(BaseModel):
    repository: str
    checkpoint: str
    run_directory: str
    server: str
    alias: str
    lineage: dict[str, str]


class UploadResult(BaseModel):
    revision_id: str = Field(min_length=1)


class RemotePublishStatus(BaseModel):
    state: Literal["exporting", "uploading", "uploaded", "failed"]
    revision_id: str | None
    error: str | None


def checkpoint_identity(checkpoint: Path) -> dict[str, list[int]]:
    return {str(path.relative_to(checkpoint)): [path.stat().st_ino, path.stat().st_size, path.stat().st_mtime_ns]
        for path in sorted(checkpoint.rglob("*")) if path.is_file()}


def checkpoint_path(run: Path, checkpoint: str) -> Path:
    """Only real checkpoint folders inside this run may be exported or released."""
    path = Path(checkpoint)
    if not path.is_absolute() or path.is_symlink():
        raise ValueError(f"Checkpoint must be an absolute, non-symlink directory: {path}")
    resolved = path.resolve()
    output = run.resolve() / "output"
    if not resolved.is_relative_to(output) or not path.name.startswith("checkpoint-") or resolved.parent == output:
        raise ValueError(f"Checkpoint is outside the run output: run={run}, checkpoint={path}")
    return resolved


def write_status(directory: Path, status: RemotePublishStatus) -> None:
    temporary = directory / "status.tmp"
    temporary.write_text(status.model_dump_json())
    temporary.replace(directory / "status.json")


def export_model(job: PublishJob, directory: Path) -> Path:
    checkpoint = checkpoint_path(Path(job.run_directory), job.checkpoint)
    if not checkpoint.is_dir():
        raise FileNotFoundError(f"Training checkpoint is missing: {checkpoint}")
    target = directory / "model"
    if (directory / "export-complete").exists():
        recorded = json.loads((directory / "checkpoint-identity.json").read_text())
        if recorded != checkpoint_identity(checkpoint):
            raise ValueError("Checkpoint changed since export; start a new publication")
        return target
    if target.exists():
        raise FileExistsError(f"Incomplete export exists at {target}; inspect/remove it before retrying")
    identity = checkpoint_identity(checkpoint)
    if (checkpoint / "adapter_config.json").exists():
        swift = Path.home() / "Dataset-Hub/.venv/bin/swift"
        # CPU merge avoids taking a GPU from a different training run.
        subprocess.run([str(swift), "export", "--adapters", str(checkpoint), "--merge_lora", "true",
            "--device_map", "cpu", "--output_dir", str(target)], check=True,
            env={key: value for key, value in os.environ.items() if key not in
                 {"NPROC_PER_NODE", "WORLD_SIZE", "RANK", "LOCAL_RANK", "MASTER_PORT", "MASTER_ADDR"}})
    else:
        shutil.copytree(checkpoint, target, ignore=shutil.ignore_patterns("optimizer*", "scheduler*", "rng_state*"))
    if not (target / "config.json").is_file() or not list(target.glob("*.safetensors")):
        raise ValueError(f"Export must contain config.json and safetensors weights: {target}")
    if not (target / "tokenizer_config.json").is_file():
        raise ValueError(f"Export is missing tokenizer_config.json: {target}")
    (target / "hub-lineage.json").write_text(json.dumps(job.lineage, ensure_ascii=False, indent=2))
    if identity != checkpoint_identity(checkpoint):
        raise ValueError("Checkpoint changed during export; inspect the incomplete export before retrying")
    (directory / "checkpoint-identity.json").write_text(json.dumps(identity))
    (directory / "export-complete").touch()
    return target


def publish(job: PublishJob, directory: Path, token: str) -> str:
    from ivp_sdk import IvpApi
    from ivp_sdk.errors import IvpHTTPError

    api = IvpApi(endpoint=job.server, token=token)
    # A retry after a lost completion response reuses the immutable run alias.
    try:
        revision = api.get_revision(job.repository, job.alias)
    except IvpHTTPError as error:
        if error.status_code != 404:
            raise
    else:
        if revision["status"] != "COMPLETED":
            raise ValueError(f"Run alias points to an incomplete revision: {job.repository}@{job.alias}")
        return UploadResult.model_validate(revision).revision_id
    write_status(directory, RemotePublishStatus(state="exporting", revision_id=None, error=None))
    model = export_model(job, directory)
    write_status(directory, RemotePublishStatus(state="uploading", revision_id=None, error=None))
    result = api.upload_model(repo_id=job.repository, local_path=str(model), aliases=[job.alias],
        tags=["dataset-hub", job.alias], message=f"Dataset Hub run {job.lineage['run']}",
        visibility="private", exclude=["optimizer*", "scheduler*", "rng_state*", "args.json", "training_args.bin"], verbose=False)
    return UploadResult.model_validate(result).revision_id


def main(directory: Path) -> int:
    from ivp_sdk.errors import IvpError

    job = PublishJob.model_validate_json((directory / "job.json").read_text())
    token_file = directory / "token"
    token = token_file.read_text().strip()
    token_file.unlink()
    try:
        revision = publish(job, directory, token)
        write_status(directory, RemotePublishStatus(state="uploaded", revision_id=revision, error=None))
        return 0
    except (IvpError, OSError, ValueError, subprocess.CalledProcessError) as error:
        detail = str(error).replace(token, "<redacted>")
        write_status(directory, RemotePublishStatus(state="failed", revision_id=None, error=detail))
        print(detail, file=sys.stderr)
        return 1


def release_checkpoint(job: PublishJob, directory: Path) -> None:
    """Delete only this publication's checkpoint and exported copy; preserve metrics and other checkpoints."""
    run = Path(job.run_directory).resolve()
    checkpoint = checkpoint_path(run, job.checkpoint)
    with (run / "train.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        recorded = json.loads((directory / "checkpoint-identity.json").read_text())
        if checkpoint.exists() and recorded != checkpoint_identity(checkpoint):
            raise ValueError("Checkpoint changed since upload; refusing to release it")
        if (run / "train.requested").exists():
            raise ValueError("Cannot release a checkpoint while training is queued")
        if (run / "train.pid").exists():
            pid = int((run / "train.pid").read_text())
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                pass
            else:
                raise ValueError("Cannot release a checkpoint while training is running")
        for path in (checkpoint, directory / "model"):
            if path.is_symlink():
                raise ValueError(f"Refusing to remove a symlink: {path}")
            if path.exists():
                shutil.rmtree(path)


if __name__ == "__main__":
    sys.exit(main(Path(__file__).resolve().parent))
