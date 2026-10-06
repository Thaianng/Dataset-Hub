"""Immutable uploaded Bash runs with explicit GPU ownership and parallel data synchronization."""

import base64
import re
import secrets
import shlex
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from psycopg_pool import ConnectionPool

from storage_api.auth import CurrentUser, hash_api_key
from storage_api.gpu_status import MAX_USED_FRACTION
from storage_api.training_prepare import WORKSPACE_ROOT

SYNC_TOKEN_PREFIX = "dhsync_"
GPU_KEYS = ("CUDA_VISIBLE_DEVICES", "NPROC_PER_NODE")
ASSIGNMENT = re.compile(r"^\s*(?:export\s+)?(?:CUDA_VISIBLE_DEVICES|NPROC_PER_NODE)=(?:\"(?:[^\"\\]|\\.)*\"|'[^']*'|[^\s;#]+)\s*(?:#.*)?$")
GPU_ASSIGNMENT = re.compile(r"(?:^|[\s;])(?:CUDA_VISIBLE_DEVICES|NPROC_PER_NODE)\s*=")


class ScriptSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    filename: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,100}\.sh$")
    content: str = Field(min_length=1, max_length=262144)
    @model_validator(mode="after")
    def validate_source(self) -> "ScriptSource":
        if self.filename in {"uploaded.sh", "gpu-env.sh", "run-script.sh", "sync-data.sh"}:
            raise ValueError(f"Script filename is reserved: {self.filename}")
        if len(self.content.encode("utf-8")) > 262144:
            raise ValueError("Bash script exceeds 256 KB")
        effective_script(self.content)
        return self


class ScriptTrainingRequest(ScriptSource):
    working_directory: str = Field(min_length=1, max_length=2048)
    data_root: str = Field(min_length=1, max_length=2048)
    gpu_devices: list[int] = Field(min_length=1, max_length=16)
    environment: dict[str, str] = Field(max_length=40)

    @model_validator(mode="after")
    def validate_execution(self) -> "ScriptTrainingRequest":
        for value in (self.working_directory, self.data_root):
            if not PurePosixPath(value).is_absolute() or "\x00" in value or "\n" in value:
                raise ValueError(f"Workspace directory must be an absolute path: {value!r}")
        if len(set(self.gpu_devices)) != len(self.gpu_devices) or any(device < 0 for device in self.gpu_devices):
            raise ValueError("GPU device IDs must be unique nonnegative integers")
        for key, value in self.environment.items():
            if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", key) or key in {*GPU_KEYS, "BASH_ENV", "ENV", "SHELLOPTS", "BASHOPTS", "DATASET_HUB_API_KEY", "HOME", "PWD", "OLDPWD", "RUN"}:
                raise ValueError(f"Environment variable is reserved or invalid: {key}")
            if "\x00" in value or len(value) > 4096:
                raise ValueError(f"Environment value is invalid: {key}")
        return self


def effective_script(content: str) -> str:
    """Remove standalone GPU assignments; compound overrides fail explicitly before launch."""
    lines: list[str] = []
    for number, line in enumerate(content.replace("\r\n", "\n").splitlines(), 1):
        if not line.lstrip().startswith("#") and GPU_ASSIGNMENT.search(line):
            if not ASSIGNMENT.fullmatch(line) or re.search(r"[;]|\$\(|`|\\$", line):
                raise ValueError(f"GPU assignment on line {number} must be a standalone assignment or export")
            lines.append(": # GPU selection is supplied by Dataset Hub")
        else:
            lines.append(line)
    result = "\n".join(lines) + "\n"
    validation = subprocess.run(["bash", "-n"], input=result, text=True, capture_output=True, check=False)
    if validation.returncode:
        raise ValueError(f"Invalid Bash script: {validation.stderr.strip()}")
    return result


def write_file(path: str, content: str) -> str:
    encoded = base64.b64encode(content.encode()).decode()
    return f"printf %s {shlex.quote(encoded)} | base64 -d > {shlex.quote(path)}\n"


def issue_sync_token(pool: ConnectionPool, run_id: UUID) -> str:
    token = SYNC_TOKEN_PREFIX + secrets.token_urlsafe(32)
    with pool.connection() as conn:
        conn.execute("UPDATE training_scripts SET token_hash=%s, token_expires_at=%s WHERE id=%s",
            (hash_api_key(token), datetime.now(UTC) + timedelta(hours=48), run_id))
    return token


def resolve_sync_token(pool: ConnectionPool, token: str) -> tuple[CurrentUser, UUID] | None:
    with pool.connection() as conn:
        row = conn.execute("""SELECT u.user_id,u.display_name,u.is_admin,s.id FROM training_scripts s
            JOIN users u ON u.user_id=s.created_by WHERE s.token_hash=%s AND s.token_expires_at>clock_timestamp()
            AND u.disabled_at IS NULL AND u.is_admin AND NOT u.is_annotator""", (hash_api_key(token),)).fetchone()
    return (CurrentUser(user_id=row[0], display_name=row[1], is_admin=row[2]), row[3]) if row else None


def sync_token_allows(method: str, path: str, run_id: UUID) -> bool:
    """Only the dataset CLI and this run's completion callback accept its temporary credential."""
    if method == "POST" and path == f"/v1/training/scripts/{run_id}/sync-finished":
        return True
    routes = {
        "GET": r"/v1/(?:client/python|me|tasks|datasets/[0-9a-f-]{36}(?:/working-state|/versions(?:/[^/]+)?|/upload-sessions/[^/]+/batches/[^/]+)?|annotation-sets/[0-9a-f-]{36})",
        "PATCH": r"/v1/datasets/[0-9a-f-]{36}",
        "POST": r"/v1/(?:datasets(?:/search|/[0-9a-f-]{36}/(?:workspace/(?:preflight|updates)|upload-sessions(?:/[^/]+/(?:progress|batches(?:/[^/]+)?))?))?|uploads/presign(?:/batch)?|ingest/commit|annotations/(?:presign|commit|validate)|annotation-sets/search|assets/search|versions)",
    }
    return method in routes and re.fullmatch(routes[method], path) is not None


def launch_script(run_id: UUID, body: ScriptTrainingRequest, hub_url: str) -> str:
    run = str(run_id)
    cards = ",".join(str(device) for device in body.gpu_devices)
    protected = f"export CUDA_VISIBLE_DEVICES={shlex.quote(cards)} NPROC_PER_NODE={len(body.gpu_devices)}\nreadonly CUDA_VISIBLE_DEVICES NPROC_PER_NODE\n"
    environment = "\n".join(f"export {key}={shlex.quote(value)}" for key, value in body.environment.items())
    runner = f"""#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
RUN="$PWD"
printf '%s\\n' "$$" > .train-pid.tmp; mv .train-pid.tmp train.pid
finish() {{ code=$?; printf '%s\\n' "$code" > .train-exit.tmp; mv .train-exit.tmp train.exit; rm -f train.pid; }}
trap finish EXIT
LOCKS={WORKSPACE_ROOT}/gpu-locks
mkdir -p "$LOCKS"
exec 7> "$HOME/Dataset-Hub/gpu-allocation.lock"
flock 7
for card in {" ".join(str(device) for device in body.gpu_devices)}; do
  exec {{gpu_fd}}> "$LOCKS/$card.lock"
  flock -n "$gpu_fd" || {{ echo "GPU $card is reserved by another Hub job" >&2; exit 3; }}
  usage=$(nvidia-smi -i "$card" --query-gpu=memory.used,memory.total --format=csv,noheader,nounits)
  awk -F', ' '$1 <= $2 * {MAX_USED_FRACTION} {{ok=1}} END {{exit !ok}}' <<< "$usage" || {{ echo "GPU $card exceeds {MAX_USED_FRACTION:.0%} VRAM" >&2; exit 3; }}
done
flock -u 7
exec 7>&-
{environment}
export CUDA_VISIBLE_DEVICES={shlex.quote(cards)} NPROC_PER_NODE={len(body.gpu_devices)}
unset WORLD_SIZE RANK LOCAL_RANK NNODES NODE_RANK MASTER_ADDR MASTER_PORT
export MASTER_PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1]); s.close()')
export BASH_ENV="$PWD/gpu-env.sh"
echo "CUDA_VISIBLE_DEVICES=$CUDA_VISIBLE_DEVICES NPROC_PER_NODE=$NPROC_PER_NODE"
touch train.started
(cd {shlex.quote(body.working_directory)}; bash "$RUN/{body.filename}")
"""
    output_directory = body.environment.get("OUTPUT_DIR")
    artifact_link = f"ln -s {shlex.quote(str(PurePosixPath(body.working_directory) / output_directory))} output\n" if output_directory else ""
    sync = sync_runner(run_id, body.data_root, hub_url)
    return f"""set -eu
command -v tmux >/dev/null || {{ echo 'tmux is missing from this workspace' >&2; exit 4; }}
test -d {shlex.quote(body.working_directory)} || {{ echo 'Working directory does not exist' >&2; exit 4; }}
test -d {shlex.quote(body.data_root)} || {{ echo 'Data directory does not exist' >&2; exit 4; }}
RUN={WORKSPACE_ROOT}/runs/{run}
mkdir -p "$RUN"; cd "$RUN"; umask 077
touch launch.pending
trap 'rm -f "$RUN/launch.pending"' EXIT
IFS= read -r TOKEN
printf 'X-API-Key: %s\n' "$TOKEN" > .auth-header
printf '%s' "$TOKEN" > .sync-key
unset TOKEN
{artifact_link}{write_file("uploaded.sh", body.content)}{write_file(body.filename, effective_script(body.content))}{write_file("gpu-env.sh", protected)}{write_file("script-request.json", body.model_dump_json())}{write_file("run-script.sh", runner)}{write_file("sync-data.sh", sync)}
export RUN
: > train.log
: > sync.log
tmux -L dataset-hub new-session -d -s train-{run} -c "$RUN" "exec setsid -w bash run-script.sh >> train.log 2>&1"
tmux -L dataset-hub new-session -d -s sync-{run} -c "$RUN" "exec setsid -w bash sync-data.sh >> sync.log 2>&1"
for attempt in $(seq 1 200); do
  if {{ [ -f train.pid ] || [ -f train.exit ]; }} && [ -f sync.started ]; then echo STARTED; exit 0; fi
  sleep 0.05
done
echo 'tmux did not start the training and synchronization processes' >&2
exit 4
"""


def sync_runner(run_id: UUID, data_root: str, hub_url: str) -> str:
    return f"""#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
printf '%s\\n' "$$" > .sync-pid.tmp; mv .sync-pid.tmp sync.pid
touch sync.started
finish() {{
  code=$?
  if [ "$code" -ne 0 ]; then
    python3 -c 'import json,pathlib; p=pathlib.Path("sync-status.json"); d=json.loads(p.read_text()) if p.exists() else {{}}; d.update(state="failed",error=d.get("error") or "Synchronization process failed; inspect sync.log"); t=p.with_suffix(".tmp"); t.write_text(json.dumps(d)); t.replace(p)'
  fi
  curl -fsS --retry 3 --retry-all-errors --retry-delay 1 -X POST -H @.auth-header -H 'Content-Type: application/json' --data-binary @sync-status.json {shlex.quote(hub_url + f"/v1/training/scripts/{run_id}/sync-finished")} > /dev/null || echo 'Cannot revoke synchronization token; it will expire' >&2
  rm -f .auth-header .sync-key sync.pid
}}
trap finish EXIT
printf '{{"state":"running","datasets":[],"error":null}}' > .sync-status.tmp
mv .sync-status.tmp sync-status.json
CLI={WORKSPACE_ROOT}/.cli-venv
exec 8> {WORKSPACE_ROOT}/cli-install.lock
flock 8
[ -x "$CLI/bin/python" ] || python3 -m venv "$CLI"
mkdir -p .wheel
rm -f .wheel/*.whl
(cd .wheel; curl -fsSOJ -H @../.auth-header {shlex.quote(hub_url + "/v1/client/python")})
"$CLI/bin/python" -m pip install --quiet --disable-pip-version-check --upgrade .wheel/*.whl
flock -u 8
export DATASET_HUB_API_KEY="$(cat .sync-key)"
"$CLI/bin/python" -m dataset_hub_tools.sync_training_data --root {shlex.quote(data_root)} --api-url {shlex.quote(hub_url)} --run {run_id} --state-dir {WORKSPACE_ROOT}/data-sync --report "$PWD/sync-status.json"
"""
