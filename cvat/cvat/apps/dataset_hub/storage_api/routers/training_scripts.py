"""Admin Bash training runs and independently retryable data synchronization."""
import base64
import json
import inspect
import posixpath
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Request
from storage_api.native_database import NativeDatabaseRoute
from pydantic import BaseModel, ConfigDict, TypeAdapter
from psycopg.types.json import Jsonb

from dataset_hub_tools.sync_training_data import FAMILY_TASKS, SyncReport, scan_directories
from storage_api.coder_client import CoderConnectionError, configured_coder
from storage_api.deps import context
from storage_api.routers.training import training_admin, _run_in_workspace
from storage_api.gpu_status import GPU_SCRIPT, parse_gpu_status
from storage_api.training_prepare import hub_url_for_workspace, WORKSPACE_ROOT
from storage_api.training_scripts import ScriptTrainingRequest, issue_sync_token, launch_script, sync_runner, write_file
from storage_api.training_script_inspection import InspectedPath, ScriptInspection, ScriptInspectionRequest, inspect_script

router = APIRouter(route_class=NativeDatabaseRoute)


class RawDirectoryCheck(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    path: str
    valid: bool
    error: str | None


class ScriptPathChecks(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    statuses: list[Literal["unresolved", "directory", "file", "missing"]]
    raw_directories: list[RawDirectoryCheck]


@router.post("/v1/training/scripts/inspect", response_model=ScriptInspection)
def inspect_uploaded_script(body: ScriptInspectionRequest, request: Request) -> ScriptInspection:
    training_admin(request)
    try:
        home = _run_in_workspace("python3 -c 'from pathlib import Path; print(Path.home())'").strip()
        if not home.startswith("/") or "\n" in home:
            raise ValueError("Workspace returned an invalid home directory")
        inspection = inspect_script(body, home)
        candidates = [body.data_root] if body.data_root is not None else [inspection.data_root, posixpath.join(inspection.working_directory, "Data")]
        encoded = base64.b64encode(json.dumps({"paths": [item.path for item in inspection.paths],
            "candidates": list(dict.fromkeys(value for value in candidates if value is not None))}).encode()).decode()
        script = f"""python3 - <<'HUB_SCRIPT_PATHS'
import base64,json,os
from pathlib import Path
FAMILY_TASKS={FAMILY_TASKS!r}
{inspect.getsource(scan_directories)}
payload=json.loads(base64.b64decode('{encoded}'))
statuses=['unresolved' if value is None else 'directory' if Path(value).is_dir() else 'file' if Path(value).is_file() else 'missing' for value in payload['paths']]
raw=[]
for candidate in payload['candidates']:
    try:
        scan_directories(Path(candidate))
        raw.append(dict(path=candidate,valid=True,error=None))
    except ValueError as error:
        raw.append(dict(path=candidate,valid=False,error=str(error)))
print(json.dumps(dict(statuses=statuses,raw_directories=raw)))
HUB_SCRIPT_PATHS
"""
        checks = ScriptPathChecks.model_validate_json(_run_in_workspace(script))
        if len(checks.statuses) != len(inspection.paths):
            raise ValueError("Workspace returned the wrong number of path checks")
        source = next((item for item in checks.raw_directories if item.valid), None)
        data_root = body.data_root if body.data_root is not None else source.path if source else None
        paths = [item.model_copy(update={"status": state}) for item, state in zip(inspection.paths, checks.statuses, strict=True)]
        notes = list(inspection.notes)
        if source is not None:
            paths.append(InspectedPath(kind="data_root", name="Data đồng bộ lên Hub", expression="Cấu trúc images/labels đã kiểm tra",
                path=source.path, status="directory", line=None))
            if source.path != inspection.data_root:
                notes.append("DATA_ROOT trong script là dữ liệu training; thư mục Data thô đã được nhận diện riêng để đồng bộ lên Hub.")
        else:
            notes.extend(f"Data đồng bộ: {item.error}" for item in checks.raw_directories)
        return inspection.model_copy(update={"paths": paths, "data_root": data_root,
            "data_root_valid": source is not None, "notes": notes})
    except (CoderConnectionError, ValueError) as error:
        raise HTTPException(502, f"Cannot inspect training script paths: filename={body.filename}, {error}") from error


class RemoteScriptState(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: UUID
    running: bool
    launched: bool
    sync_running: bool
    exit_code: int | None
    sync: SyncReport | None
    sync_log: str


class ScriptRun(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: UUID
    created_at: datetime
    filename: str
    working_directory: str
    data_root: str
    gpu_devices: list[int]
    phase: Literal["starting", "training", "finished", "failed", "stopped"]
    sync_running: bool
    sync: SyncReport | None
    sync_log: str
    launch_error: str | None


def remote_states(ids: list[UUID]) -> list[RemoteScriptState]:
    if not ids:
        return []
    encoded = base64.b64encode(json.dumps([str(value) for value in ids]).encode()).decode()
    script = f"""python3 - <<'HUB_SCRIPT_STATES'
import base64,json
from pathlib import Path
root = Path.home() / 'Dataset-Hub' / 'runs'
result=[]
for name in json.loads(base64.b64decode('{encoded}')):
    run=root/name
    def running(filename):
        path=run/filename
        if not path.exists(): return False
        pid=path.read_text().strip()
        if not pid.isdecimal(): raise ValueError(f'Invalid PID in {{path}}')
        cwd=Path('/proc')/pid/'cwd'
        return cwd.exists() and cwd.resolve()==run.resolve()
    exit_path=run/'train.exit'
    status=run/'sync-status.json'
    log=run/'sync.log'
    tail=''
    if log.exists():
        with log.open('rb') as source:
            source.seek(-min(log.stat().st_size,8000),2)
            tail=source.read().decode('utf-8',errors='replace')
    result.append(dict(id=name,running=running('train.pid'),launched=(run/'train.started').exists() or exit_path.exists(),sync_running=running('sync.pid'),
        exit_code=int(exit_path.read_text()) if exit_path.exists() else None,
        sync=json.loads(status.read_text()) if status.exists() else None,
        sync_log=tail))
print(json.dumps(result))
HUB_SCRIPT_STATES
"""
    return TypeAdapter(list[RemoteScriptState]).validate_json(_run_in_workspace(script))


@router.get("/v1/training/scripts", response_model=list[ScriptRun])
def list_scripts(request: Request) -> list[ScriptRun]:
    training_admin(request)
    with context(request).database._pool.connection() as conn:
        rows = conn.execute("""SELECT s.id,s.created_at,s.payload,s.launch_error FROM training_scripts s
            WHERE NOT EXISTS (SELECT 1 FROM training_run_deletions d WHERE d.run_name=s.id::text)
            ORDER BY s.created_at DESC LIMIT 100""").fetchall()
    states = {state.id: state for state in remote_states([row[0] for row in rows])}
    result: list[ScriptRun] = []
    for identifier, created, payload, launch_error in rows:
        body = ScriptTrainingRequest.model_validate(payload)
        state = states[identifier]
        phase = "failed" if launch_error else "training" if state.running else "starting" if not state.launched else "finished" if state.exit_code == 0 else "failed" if state.exit_code is not None else "stopped"
        result.append(ScriptRun(id=identifier, created_at=created, filename=body.filename,
            working_directory=body.working_directory, data_root=body.data_root, gpu_devices=body.gpu_devices,
            phase=phase, sync_running=state.sync_running, sync=state.sync, sync_log=state.sync_log, launch_error=launch_error))
    return result


@router.post("/v1/training/scripts", status_code=202)
def start_script(body: ScriptTrainingRequest, request: Request) -> dict[str, str]:
    user = training_admin(request)
    try:
        coder = configured_coder()
        workspace = coder.workspace()
        status = parse_gpu_status(coder.run(workspace, GPU_SCRIPT, timeout=30), f"{workspace.owner_name}/{workspace.name}", datetime.now(UTC))
    except (CoderConnectionError, ValueError) as error:
        raise HTTPException(502, f"Cannot verify selected GPU availability: {error}") from error
    available = {card.index for card in status.gpus if card.free}
    unavailable = set(body.gpu_devices) - available
    if unavailable:
        raise HTTPException(409, f"Selected GPUs are unavailable: devices={sorted(unavailable)}, available={sorted(available)}")
    run_id = uuid4()
    storage = context(request)
    with storage.database._pool.connection() as conn:
        conn.execute("INSERT INTO training_scripts(id,created_by,payload) VALUES(%s,%s,%s)",
            (run_id, user.user_id, Jsonb(body.model_dump(mode="json"))))
    token = issue_sync_token(storage.database._pool, run_id)
    try:
        output = coder.run(workspace, launch_script(run_id, body, hub_url_for_workspace()), timeout=60, stdin_text=token + "\n")
        if output.strip() != "STARTED":
            raise CoderConnectionError(f"Unexpected script launch response: run={run_id}, response={output[-500:]!r}")
    except CoderConnectionError as error:
        with storage.database._pool.connection() as conn:
            conn.execute("UPDATE training_scripts SET launch_error=%s,token_hash=NULL,token_expires_at=NULL WHERE id=%s", (str(error),run_id))
        raise HTTPException(502, f"Bash training launch failed: run={run_id}, {error}") from error
    storage.database.record_audit(user.user_id, "training.script_started", None,
        {"run": str(run_id), "filename": body.filename, "gpu_devices": body.gpu_devices, "data_root": body.data_root})
    return {"run": str(run_id), "state": "started"}


@router.post("/v1/training/scripts/{run_id}/sync-finished")
def sync_finished(run_id: UUID, body: SyncReport, request: Request) -> dict[str, str]:
    training_admin(request)
    with context(request).database._pool.connection() as conn:
        row = conn.execute("UPDATE training_scripts SET sync_result=%s,token_hash=NULL,token_expires_at=NULL WHERE id=%s RETURNING id",
            (Jsonb(body.model_dump(mode="json")),run_id)).fetchone()
    if row is None:
        raise HTTPException(404, f"Bash training run does not exist: {run_id}")
    return {"state": body.state}


@router.post("/v1/training/scripts/{run_id}/sync", status_code=202)
def retry_sync(run_id: UUID, request: Request) -> dict[str, str]:
    user = training_admin(request)
    storage = context(request)
    with storage.database._pool.connection() as conn:
        row = conn.execute("SELECT payload FROM training_scripts WHERE id=%s AND NOT EXISTS "
            "(SELECT 1 FROM training_run_deletions d WHERE d.run_name=training_scripts.id::text)", (run_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f"Bash training run does not exist: {run_id}")
    with storage.database._pool.connection() as guard:
        locked = guard.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))", (f"script-sync:{run_id}",)).fetchone()
        if locked is None or not locked[0]:
            raise HTTPException(409, f"Another synchronization request is being processed: run={run_id}")
        if remote_states([run_id])[0].sync_running:
            raise HTTPException(409, f"Synchronization is already running: run={run_id}")
        body = ScriptTrainingRequest.model_validate(row[0])
        token = issue_sync_token(storage.database._pool, run_id)
        script = f"""set -eu
    cd {WORKSPACE_ROOT}/runs/{run_id}
    umask 077
    IFS= read -r TOKEN
    printf 'X-API-Key: %s\\n' "$TOKEN" > .auth-header
    printf '%s' "$TOKEN" > .sync-key
    unset TOKEN
    printf '{{"state":"running","datasets":[],"error":null}}' > .sync-status.tmp
    mv .sync-status.tmp sync-status.json
    {write_file('sync-data.sh', sync_runner(run_id, body.data_root, hub_url_for_workspace()))}
    rm -f sync.started
    tmux -L dataset-hub new-session -d -s sync-{run_id} -c "$PWD" "exec setsid -w bash sync-data.sh >> sync.log 2>&1"
    for attempt in $(seq 1 200); do
      if [ -f sync.started ]; then echo STARTED; exit 0; fi
      sleep 0.05
    done
    echo 'tmux did not start the synchronization process' >&2
    exit 4
    """
        try:
            coder = configured_coder()
            output = coder.run(coder.workspace(), script, timeout=30, stdin_text=token + "\n")
            if output.strip() != "STARTED":
                raise CoderConnectionError(f"Unexpected synchronization launch response: run={run_id}, response={output[-500:]!r}")
        except CoderConnectionError as error:
            raise HTTPException(502, str(error)) from error
    storage.database.record_audit(user.user_id, "training.script_sync_retried", None, {"run": str(run_id)})
    return {"state": "started"}
