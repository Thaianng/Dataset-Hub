"""Admin-only setup while one shared Coder credential is configured."""

import threading
import time
from datetime import UTC, datetime
from uuid import UUID, uuid4

import yaml
from fastapi import APIRouter, HTTPException, Request
from storage_api.native_database import NativeDatabaseRoute
from pydantic import BaseModel
from psycopg.types.json import Jsonb

from storage_api.auth import CurrentUser
from storage_api.coder_client import CoderConnectionError, CoderWorkspace, configured_coder
from storage_api.deps import current_user, context, require_owner
from storage_api.gpu_status import GPU_SCRIPT, GpuStatus, parse_gpu_status
from storage_api.training import TrainingDraft, TrainingPinnedSource, TrainingPlan, parse_training_yaml
from storage_api.training_convert import BOX_RESPONSE_PROMPT, KIE_PROMPT, LAYOUT_PROMPT
from storage_api.training_launch import LaunchOutcome, launch_script as train_launch_script, parse_launch
from storage_api.training_prepare import PrepareStatus, hub_url_for_workspace, launch_script, parse_status, status_script
from storage_api.training_tokens import issue_run_token, revoke_run_tokens
from storage_api.training_runs import (LIST_SCRIPT, RUN_NAME, STOP_GRACE_SECONDS, RunMetrics, RunSummary, StopOutcome,
    deletion_check_script, metrics_script, parse_run_list, parse_run_metrics, parse_stop, stop_script)
from storage_api.versioning import describe_version
from storage_api.ivp import configured_ivp
from storage_api.model_publications import enqueue_publication, read_publication
from storage_api.evaluation_metrics import EvaluationReport
from storage_api.training_evaluation import EVALUATIONS_SCRIPT, launch_evaluation_script
from storage_api.training_model_versions import ModelRegistryError, ModelVersionCatalog, read_model_versions
from pydantic import TypeAdapter

router = APIRouter(route_class=NativeDatabaseRoute)


def training_admin(request: Request) -> CurrentUser:
    user = current_user(request)
    if user is None or not user.is_admin:
        raise HTTPException(403, "Training setup with the shared Coder workspace requires Admin Hub")
    return user


def connected_workspace() -> CoderWorkspace:
    try:
        return configured_coder().workspace()
    except CoderConnectionError as error:
        raise HTTPException(502, str(error)) from error


@router.get("/v1/training/connection", response_model=CoderWorkspace)
def connection(request: Request) -> CoderWorkspace:
    training_admin(request)
    return connected_workspace()


class TrainingDefaults(BaseModel):
    layout_prompt: str
    kie_prompt: str
    detection_prompt: str
    text_detection_prompt: str


@router.get("/v1/training/defaults", response_model=TrainingDefaults)
def defaults(request: Request) -> TrainingDefaults:
    """Built-in prompts the converter uses when a plan leaves its own empty."""
    training_admin(request)
    return TrainingDefaults(layout_prompt=LAYOUT_PROMPT, kie_prompt=KIE_PROMPT,
        detection_prompt="Phát hiện các đối tượng trong ảnh. " + BOX_RESPONSE_PROMPT,
        text_detection_prompt="Phát hiện các vùng chữ trong ảnh, dùng label Text. " + BOX_RESPONSE_PROMPT)


# Every open Training tab polls; one nvidia-smi round trip per few seconds is enough for all of them.
GPU_CACHE_SECONDS = 3
_gpu_lock = threading.Lock()
_gpu_cache: tuple[float, GpuStatus] | None = None


def read_gpus() -> GpuStatus:
    global _gpu_cache
    with _gpu_lock:
        if _gpu_cache is not None and time.monotonic() - _gpu_cache[0] < GPU_CACHE_SECONDS:
            return _gpu_cache[1]
        try:
            coder = configured_coder()
            workspace = coder.workspace()
            output = coder.run(workspace, GPU_SCRIPT, timeout=20)
            status = parse_gpu_status(output, f"{workspace.owner_name}/{workspace.name}", datetime.now(UTC))
        except CoderConnectionError as error:
            raise HTTPException(502, str(error)) from error
        except ValueError as error:
            raise HTTPException(502, f"Unexpected nvidia-smi output: {error}") from error
        _gpu_cache = (time.monotonic(), status)
        return status


@router.get("/v1/training/gpus", response_model=GpuStatus)
def gpus(request: Request) -> GpuStatus:
    training_admin(request)
    return read_gpus()


class TrainingPlanListItem(TrainingPlan):
    # Lets the UI ask the workspace for status only for plans that were ever prepared.
    prepare_started_at: datetime | None = None


@router.get("/v1/training/plans", response_model=list[TrainingPlanListItem])
def plans(request: Request) -> list[TrainingPlanListItem]:
    training_admin(request)
    with context(request).database._pool.connection() as conn:
        rows = conn.execute("SELECT p.payload, (SELECT max(t.created_at) FROM training_run_tokens t WHERE t.plan_id=p.id) "
            "FROM training_plans p WHERE NOT EXISTS (SELECT 1 FROM training_run_deletions d WHERE d.run_name=p.id::text) "
            "ORDER BY p.created_at DESC LIMIT 50").fetchall()
    return [TrainingPlanListItem.model_validate({**row[0], "prepare_started_at": row[1]}) for row in rows]


@router.post("/v1/training/plans", response_model=TrainingPlan, status_code=201)
def create_plan(body: TrainingDraft, request: Request) -> TrainingPlan:
    user = training_admin(request)
    try:
        config = parse_training_yaml(body.yaml_config, body.base_model)
    except (ValueError, TypeError, yaml.YAMLError) as error:
        raise HTTPException(422, f"Invalid training YAML: {error}") from error
    storage = context(request)
    if body.task is not None and body.task not in {item["task"] for item in storage.database.task_catalog()}:
        raise HTTPException(422, f"Unknown training task: task={body.task}")
    sources: list[TrainingPinnedSource] = []
    for source in body.sources:
        require_owner(storage, request, source.dataset_id, min_role="viewer")
        if body.task is not None:
            with storage.database._pool.connection() as conn:
                matches = conn.execute("""
                    SELECT EXISTS (
                        SELECT 1 FROM datasets d WHERE d.dataset_id = %s
                        AND (%s = ANY(d.task_categories) OR EXISTS (
                            SELECT 1 FROM annotation_sets s WHERE s.dataset_id = d.dataset_id
                            AND s.task = %s AND s.discarded_at IS NULL
                            AND NOT EXISTS (SELECT 1 FROM annotation_sets newer
                                WHERE newer.supersedes = s.annotation_set_id AND newer.discarded_at IS NULL)
                        ))
                    )
                """, (source.dataset_id, body.task, body.task)).fetchone()
            if not matches[0]:
                raise HTTPException(422, f"Dataset does not match training task: dataset={source.dataset_id}, task={body.task}")
        raw = storage.database.version_by_dataset(source.dataset_id, source.version)
        if raw is None:
            raise HTTPException(404, f"Version does not exist: dataset={source.dataset_id}, version={source.version}")
        version = describe_version(raw)
        if version.release_status != "approved":
            raise HTTPException(409, f"Version must be approved: dataset={source.dataset_id}, version={source.version}")
        if version.member_count == 0:
            raise HTTPException(422, f"Version is empty: dataset={source.dataset_id}, version={source.version}")
        sources.append(TrainingPinnedSource(**source.model_dump(), content_digest=version.content_digest,
            members_snapshot_id=version.members_snapshot_id, member_count=version.member_count))
    workspace = connected_workspace()
    plan = TrainingPlan(id=uuid4(), created_at=datetime.now(UTC), created_by=user.user_id,
        workspace_id=workspace.id, workspace=f"{workspace.owner_name}/{workspace.name}",
        status="draft", draft=body, sources=sources, config=config)
    with storage.database._pool.connection() as conn:
        conn.execute("INSERT INTO training_plans(id, created_by, payload) VALUES (%s, %s, %s)",
            (plan.id, user.user_id, Jsonb(plan.model_dump(mode="json"))))
    return plan


def load_plan(request: Request, plan_id: UUID) -> TrainingPlan:
    with context(request).database._pool.connection() as conn:
        row = conn.execute("SELECT payload FROM training_plans p WHERE id=%s AND NOT EXISTS "
            "(SELECT 1 FROM training_run_deletions d WHERE d.run_name=p.id::text)", (plan_id,)).fetchone()
    if row is None:
        raise HTTPException(404, f"Training plan does not exist: {plan_id}")
    return TrainingPlan.model_validate(row[0])


def read_prepare_status(request: Request, plan_id: UUID) -> PrepareStatus:
    pool = context(request).database._pool
    try:
        coder = configured_coder()
        status = parse_status(coder.run(coder.workspace(), status_script(plan_id), timeout=30))
    except CoderConnectionError as error:
        raise HTTPException(502, str(error)) from error
    if status.state in ("succeeded", "failed"):
        revoke_run_tokens(pool, plan_id)
    with pool.connection() as conn:
        started = conn.execute("SELECT u.display_name, t.created_at FROM training_run_tokens t "
            "JOIN users u ON u.user_id=t.user_id WHERE t.plan_id=%s ORDER BY t.created_at DESC LIMIT 1", (plan_id,)).fetchone()
    if started is not None:
        status = status.model_copy(update={"started_by": started[0], "started_at": started[1]})
    return status


@router.get("/v1/training/plans/{plan_id}/prepare", response_model=PrepareStatus)
def prepare_status(plan_id: UUID, request: Request) -> PrepareStatus:
    training_admin(request)
    load_plan(request, plan_id)
    return read_prepare_status(request, plan_id)


def launch_prepare(request: Request, user: CurrentUser, plan: TrainingPlan) -> None:
    """Download the plan's pinned versions in the workspace as `user`, with a run token scoped to them."""
    storage = context(request)
    pool = storage.database._pool
    token = issue_run_token(pool, plan.id, user.user_id, [(source.dataset_id, source.version) for source in plan.sources])
    try:
        coder = configured_coder()
        output = coder.run(coder.workspace(), launch_script(plan, hub_url_for_workspace()), timeout=60,
            stdin_text=token + "\n")
    except CoderConnectionError as error:
        revoke_run_tokens(pool, plan.id)
        raise HTTPException(502, str(error)) from error
    words = output.split()
    if "STARTED" not in words:
        revoke_run_tokens(pool, plan.id)
        raise HTTPException(409, "This plan is training; wait for it to end before downloading again" if "TRAINING" in words
            else "Data preparation for this plan is already running")
    storage.database.record_audit(user.user_id, "training.prepare_started", None, {"plan_id": str(plan.id),
        "sources": [{"dataset_id": str(source.dataset_id), "version": source.version} for source in plan.sources]})


@router.post("/v1/training/plans/{plan_id}/prepare", response_model=PrepareStatus, status_code=202)
def start_prepare(plan_id: UUID, request: Request) -> PrepareStatus:
    user = training_admin(request)
    plan = load_plan(request, plan_id)
    if read_prepare_status(request, plan_id).state in ("queued", "running"):
        raise HTTPException(409, "Data preparation for this plan is already running")
    launch_prepare(request, user, plan)
    return read_prepare_status(request, plan_id)


class TrainLaunch(BaseModel):
    # The run directory, named after the plan id: what the monitor selects.
    run: str
    outcome: LaunchOutcome


@router.post("/v1/training/plans/{plan_id}/train", response_model=TrainLaunch, status_code=202)
def start_training(plan_id: UUID, request: Request) -> TrainLaunch:
    """Start ms-swift for the plan; without prepared data, download first and train when that succeeds."""
    user = training_admin(request)
    plan = load_plan(request, plan_id)
    repository: str | None = None
    if plan.draft.publish_to_ivp:
        identity = configured_ivp().identity()
        repository = plan.draft.model_repository or f"{identity.username}/dataset-hub-{plan_id}"
        if repository.split("/", 1)[0] != identity.username:
            raise HTTPException(422, f"Model repository owner must be {identity.username}")
        missing = {"create:model", "read:model"} - set(identity.permissions)
        if missing:
            raise HTTPException(409, f"UPLOAD_TOKEN is missing permissions: {', '.join(sorted(missing))}")
    usable = read_gpus().free_count
    if usable < plan.draft.gpu_count:
        raise HTTPException(409, f"The plan needs {plan.draft.gpu_count} GPU(s) but only {usable} are unreserved with VRAM used <= 75%")
    with context(request).database._pool.connection() as conn:
        if repository is not None:
            conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (repository,))
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (str(plan_id),))
        if read_publication(conn, str(plan_id)) is not None:
            raise HTTPException(409, "This run is pinned to a model publication; create a copy to train again")
        try:
            outcome = parse_launch(_run_in_workspace(train_launch_script(plan), timeout=60))
        except ValueError as error:
            raise HTTPException(502, str(error)) from error
        if outcome == "busy":
            raise HTTPException(409, "This plan is already training")
        if outcome == "need_prepare":
            launch_prepare(request, user, plan)
            outcome = "waiting_data"
        if repository is not None:
            enqueue_publication(conn, str(plan_id), repository, None)
    context(request).database.record_audit(user.user_id, "training.run_started", None,
        {"plan_id": str(plan.id), "gpu_count": plan.draft.gpu_count, "outcome": outcome})
    return TrainLaunch(run=str(plan.id), outcome=outcome)


class TrainingRun(RunSummary):
    # Name of the plan when the run directory is a plan id (runs started by Hub).
    plan_name: str | None = None


def _run_in_workspace(script: str, timeout: int = 30) -> str:
    try:
        coder = configured_coder()
        return coder.run(coder.workspace(), script, timeout=timeout)
    except CoderConnectionError as error:
        raise HTTPException(502, str(error)) from error


@router.get("/v1/training/runs", response_model=list[TrainingRun])
def training_runs(request: Request) -> list[TrainingRun]:
    """Every run directory in the workspace that has ms-swift metrics, running ones first."""
    training_admin(request)
    deleted = deleted_run_names(request)
    runs = [run for run in parse_run_list(_run_in_workspace(LIST_SCRIPT)) if run.name not in deleted]
    plan_ids = []
    for run in runs:
        try:
            plan_ids.append(UUID(run.name.split("--", 1)[0]))
        except ValueError:
            pass
    names: dict[str, str] = {}
    if plan_ids:
        with context(request).database._pool.connection() as conn:
            names = {str(row[0]): row[1] for row in conn.execute(
                "SELECT id, payload->'draft'->>'name' FROM training_plans WHERE id = ANY(%s)", (plan_ids,)).fetchall()}
    with context(request).database._pool.connection() as conn:
        names.update({str(row[0]): row[1] for row in conn.execute("SELECT id,payload->>'filename' FROM training_scripts")})
    return [TrainingRun(**run.model_dump(), plan_name=names.get(run.name.split("--", 1)[0])) for run in runs]


@router.get("/v1/training/model-versions", response_model=ModelVersionCatalog)
def training_model_versions(request: Request) -> ModelVersionCatalog:
    """Historical DLA/KIE training snapshots and evaluation results from the Frontier registry."""
    training_admin(request)
    try:
        return read_model_versions()
    except ModelRegistryError as error:
        raise HTTPException(500, str(error)) from error


@router.get("/v1/training/evaluations", response_model=list[EvaluationReport])
def training_evaluations(request: Request) -> list[EvaluationReport]:
    training_admin(request)
    deleted = deleted_run_names(request)
    return [report for report in TypeAdapter(list[EvaluationReport]).validate_json(_run_in_workspace(EVALUATIONS_SCRIPT))
        if report.run_name not in deleted]


def deleted_run_names(request: Request) -> set[str]:
    with context(request).database._pool.connection() as conn:
        return {row[0] for row in conn.execute("SELECT run_name FROM training_run_deletions")}


@router.delete("/v1/training/runs/{name}")
def delete_training_run(name: str, request: Request) -> dict[str, str]:
    """Remove completed runs and drafts from Training, retaining local artifacts and IVP models."""
    user = training_admin(request)
    if not RUN_NAME.fullmatch(name):
        raise HTTPException(422, f"Invalid run name: {name!r}")
    storage = context(request)
    with storage.database._pool.connection() as conn:
        if conn.execute("SELECT 1 FROM training_run_deletions WHERE run_name=%s", (name,)).fetchone():
            return {"run": name, "state": "deleted"}
        plan = conn.execute("SELECT 1 FROM training_plans WHERE id::text=%s UNION ALL SELECT 1 FROM training_scripts WHERE id::text=%s", (name,name)).fetchone()
        script_job = conn.execute("SELECT launch_error FROM training_scripts WHERE id::text=%s", (name,)).fetchone()
        publication = conn.execute("SELECT state FROM model_publications WHERE run_name=%s", (name,)).fetchone()
    if publication and publication[0] in {"waiting_training", "exporting", "uploading"}:
        raise HTTPException(409, f"Finish the IVP upload before deleting this training job: run={name}, publication={publication[0]}")
    run = next((item for item in parse_run_list(_run_in_workspace(LIST_SCRIPT)) if item.name == name), None)
    if run is None and script_job is not None and script_job[0] is None:
        raise HTTPException(409, f"Training script launch is still pending: run={name}")
    if run is None and plan is None:
        raise HTTPException(404, f"Training job does not exist: run={name}")
    if run is not None and run.running:
        raise HTTPException(409, f"Stop training before deleting this job: run={name}, phase={run.phase}")
    state = _run_in_workspace(deletion_check_script(name)).strip()
    if state == "ACTIVE":
        raise HTTPException(409, f"Data synchronization, preparation, training or evaluation is still running: run={name}")
    if state != "IDLE":
        raise HTTPException(502, f"Cannot verify training job state: run={name}, response={state!r}")
    with storage.database._pool.connection() as conn:
        conn.execute("INSERT INTO training_run_deletions(run_name,deleted_by) VALUES(%s,%s) ON CONFLICT DO NOTHING", (name,user.user_id))
        conn.execute("UPDATE training_run_tokens SET revoked_at=clock_timestamp() WHERE plan_id::text=%s AND revoked_at IS NULL", (name,))
        conn.execute("INSERT INTO audit_log(actor_id,action,detail) VALUES(%s,'training.run_deleted',%s)",
            (user.user_id, Jsonb({"run": name, "artifacts_retained": True})))
    return {"run": name, "state": "deleted"}


@router.post("/v1/training/runs/{name}/evaluate", status_code=202)
def evaluate_training_run(name: str, request: Request) -> dict[str, str]:
    user = training_admin(request)
    if not RUN_NAME.fullmatch(name):
        raise HTTPException(422, f"Invalid run name: {name!r}")
    metrics = parse_run_metrics(name, _run_in_workspace(metrics_script(name)))
    if metrics is None or metrics.phase != "finished":
        raise HTTPException(409, f"Evaluation requires a completed training run: {name}")
    cards = [card.index for card in read_gpus().gpus if card.free]
    if not cards:
        raise HTTPException(409, "No unreserved GPU with VRAM usage <= 75% is available for evaluation")
    output = _run_in_workspace(launch_evaluation_script(name, cards[0]), timeout=60)
    if output.strip() != "STARTED":
        raise HTTPException(502, f"Evaluation did not start: run={name}, response={output[-500:]}")
    context(request).database.record_audit(user.user_id, "training.evaluation_started", None, {"run": name})
    return {"run": name, "state": "running"}


@router.get("/v1/training/runs/{name}/metrics", response_model=RunMetrics)
def training_run_metrics(name: str, request: Request) -> RunMetrics:
    training_admin(request)
    if not RUN_NAME.fullmatch(name):
        raise HTTPException(422, f"Invalid run name: {name!r}")
    metrics = parse_run_metrics(name, _run_in_workspace(metrics_script(name)))
    if metrics is None:
        raise HTTPException(404, f"Training run has no ms-swift metrics yet: {name}")
    return metrics


class RunStop(BaseModel):
    outcome: StopOutcome


@router.post("/v1/training/runs/{name}/stop", response_model=RunStop)
def stop_training_run(name: str, request: Request) -> RunStop:
    """Stop a live run (or cancel one waiting for its data); checkpoints already saved stay in place."""
    user = training_admin(request)
    if not RUN_NAME.fullmatch(name):
        raise HTTPException(422, f"Invalid run name: {name!r}")
    try:
        outcome = parse_stop(_run_in_workspace(stop_script(name), timeout=STOP_GRACE_SECONDS + 30))
    except ValueError as error:
        raise HTTPException(502, str(error)) from error
    if outcome == "missing":
        raise HTTPException(404, f"Training run does not exist: {name}")
    if outcome == "not_running":
        raise HTTPException(409, "This run is not training")
    context(request).database.record_audit(user.user_id, "training.run_stopped", None, {"run": name, "outcome": outcome})
    return RunStop(outcome=outcome)
