"""Admin-only IVP publication, deployment and inference using the server-held upload token."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from psycopg.rows import dict_row
from uuid import uuid4

from storage_api.coder_client import configured_coder
from storage_api.deps import context
from storage_api.ivp import (DeployRequest, DeploymentChoice, DeploymentTemplate, InferRequest, InferResult, IvpIdentity,
    IvpRepository, IvpRevision, IvpCluster, IvpConnector, configured_ivp)
from storage_api.model_publications import Publication, enqueue_publication, read_publication, release_script, validate_release
from storage_api.routers.training import training_admin
from storage_api.training_runs import RUN_NAME, metrics_script, parse_run_metrics

router = APIRouter()


class PublishRequest(BaseModel):
    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    checkpoint: str | None = Field(default=None, min_length=1, max_length=4096)


@router.get("/v1/mlops/connection", response_model=IvpIdentity)
def connection(request: Request) -> IvpIdentity:
    training_admin(request)
    return configured_ivp().identity()


@router.get("/v1/mlops/models", response_model=list[IvpRepository])
def models(request: Request) -> list[IvpRepository]:
    training_admin(request)
    return configured_ivp().repositories()


def require_registry_removal(ivp: IvpConnector, repository: str) -> IvpRepository:
    identity = ivp.identity()
    if "delete:model" not in identity.permissions:
        raise HTTPException(403, "UPLOAD_TOKEN requires delete:model to remove IVP models")
    if repository.split("/", 1)[0] != identity.username:
        raise HTTPException(403, f"Only repositories owned by {identity.username} can be removed here: repository={repository}")
    model = next((item for item in ivp.repositories() if item.repository == repository), None)
    if model is None:
        raise HTTPException(404, f"IVP model repository does not exist: {repository}")
    return model


def require_unused_revisions(ivp: IvpConnector, revisions: list[IvpRevision]) -> None:
    identifiers = {revision.id for revision in revisions}
    references = {(revision.repository, revision.revision_id) for revision in revisions}
    deployments = [item for item in ivp.deployments() if item.model_version_id in identifiers
        or (item.model_repository, item.model_revision) in references]
    if deployments:
        raise HTTPException(409, "Remove deployments referencing this model in Infer first: "
            + ", ".join(f"{item.id} ({item.status})" for item in deployments))


@router.delete("/v1/mlops/models/{owner}/{model_name}/revisions/{revision_id}", status_code=204)
def delete_model_revision(owner: str, model_name: str, revision_id: str, request: Request) -> None:
    user = training_admin(request)
    repository = f"{owner}/{model_name}"
    ivp = configured_ivp()
    model = require_registry_removal(ivp, repository)
    revision = next((item for item in model.revisions if item.revision_id == revision_id), None)
    if revision is None:
        raise HTTPException(404, f"IVP revision does not exist: {repository}@{revision_id}")
    with context(request).database._pool.connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (repository,))
        busy = conn.execute("SELECT run_name FROM model_publications WHERE repository=%s "
            "AND state IN ('waiting_training','exporting','uploading')", (repository,)).fetchall()
        if busy:
            raise HTTPException(409, f"Model upload is in progress: repository={repository}, runs={[row[0] for row in busy]}")
        require_unused_revisions(ivp, [revision])
        ivp.delete_revision(repository, revision_id)
        conn.execute("UPDATE model_publications SET state='removed',deployment_id=NULL,verified_at=NULL,"
            "verified_model_version_id=NULL,error=NULL,updated_at=now() WHERE repository=%s AND revision_id=%s",
            (repository, revision_id))
    context(request).database.record_audit(user.user_id, "model.revision_removed", None,
        {"repository": repository, "revision_id": revision_id})


@router.delete("/v1/mlops/models/{owner}/{model_name}", status_code=204)
def delete_model_repository(owner: str, model_name: str, request: Request) -> None:
    user = training_admin(request)
    repository = f"{owner}/{model_name}"
    ivp = configured_ivp()
    model = require_registry_removal(ivp, repository)
    with context(request).database._pool.connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (repository,))
        busy = conn.execute("SELECT run_name FROM model_publications WHERE repository=%s "
            "AND state IN ('waiting_training','exporting','uploading')", (repository,)).fetchall()
        if busy:
            raise HTTPException(409, f"Model upload is in progress: repository={repository}, runs={[row[0] for row in busy]}")
        require_unused_revisions(ivp, model.revisions)
        ivp.delete_repository(repository)
        conn.execute("UPDATE model_publications SET state='removed',deployment_id=NULL,verified_at=NULL,"
            "verified_model_version_id=NULL,error=NULL,updated_at=now() WHERE repository=%s", (repository,))
    context(request).database.record_audit(user.user_id, "model.repository_removed", None, {"repository": repository})


@router.get("/v1/mlops/deployments", response_model=list[DeploymentChoice])
def deployments(request: Request) -> list[DeploymentChoice]:
    training_admin(request)
    return [DeploymentChoice.model_validate(item.model_dump()) for item in configured_ivp().deployments()]


@router.get("/v1/mlops/templates", response_model=list[DeploymentTemplate])
def templates(request: Request) -> list[DeploymentTemplate]:
    training_admin(request)
    return configured_ivp().templates()


@router.delete("/v1/mlops/deployments/{deployment_id}", status_code=204)
def delete_deployment(deployment_id: str, request: Request) -> None:
    user = training_admin(request)
    ivp = configured_ivp()
    deployment = ivp.deployment(deployment_id)
    if deployment.status not in ("FAILED", "STOPPED"):
        raise HTTPException(409, f"Only FAILED or STOPPED deployments can be deleted here; {deployment_id} is {deployment.status}")
    ivp.delete_deployment(deployment_id)
    with context(request).database._pool.connection() as conn:
        conn.execute("UPDATE model_publications SET deployment_id=NULL,state='uploaded',verified_at=NULL,"
            "verified_model_version_id=NULL,updated_at=now() WHERE deployment_id=%s AND state IN ('uploaded','ready')",
            (deployment_id,))
    context(request).database.record_audit(user.user_id, "model.deployment_deleted", None,
        {"deployment_id": deployment_id, "repository": deployment.model_repository, "revision_id": deployment.model_revision})


@router.get("/v1/mlops/clusters", response_model=list[IvpCluster])
def clusters(request: Request) -> list[IvpCluster]:
    training_admin(request)
    return configured_ivp().clusters()


@router.patch("/v1/mlops/deployments/{deployment_id}/start", response_model=DeploymentChoice)
def start_deployment(deployment_id: str, request: Request) -> DeploymentChoice:
    user = training_admin(request)
    ivp = configured_ivp()
    deployment = ivp.deployment(deployment_id)
    if deployment.status != "STOPPED":
        raise HTTPException(409, f"Cannot start deployment {deployment_id}: expected STOPPED, got {deployment.status}")
    result = ivp.start_deployment(deployment_id)
    context(request).database.record_audit(user.user_id, "model.deployment_started", None,
        {"deployment_id": result.id, "model_version_id": result.model_version_id})
    return DeploymentChoice.model_validate(result.model_dump())


@router.patch("/v1/mlops/deployments/{deployment_id}/stop", response_model=DeploymentChoice)
def stop_deployment(deployment_id: str, request: Request) -> DeploymentChoice:
    user = training_admin(request)
    ivp = configured_ivp()
    deployment = ivp.deployment(deployment_id)
    if deployment.status != "RUNNING":
        raise HTTPException(409, f"Cannot stop deployment {deployment_id}: expected RUNNING, got {deployment.status}")
    result = ivp.stop_deployment(deployment_id)
    context(request).database.record_audit(user.user_id, "model.deployment_stopped", None,
        {"deployment_id": result.id, "model_version_id": result.model_version_id})
    return DeploymentChoice.model_validate(result.model_dump())


@router.post("/v1/mlops/deployments", response_model=DeploymentChoice, status_code=201)
def deploy(body: DeployRequest, request: Request) -> DeploymentChoice:
    user = training_admin(request)
    ivp = configured_ivp()
    result = ivp.deploy(body)
    with context(request).database._pool.connection() as conn:
        conn.execute("UPDATE model_publications SET deployment_id=%s,state='uploaded',verified_at=NULL,"
            "verified_model_version_id=NULL,updated_at=now() WHERE repository=%s AND revision_id=%s AND state IN ('uploaded','ready')",
            (result.id, body.repository, body.revision_id))
    context(request).database.record_audit(user.user_id, "model.deployed", None,
        {"deployment_id": result.id, "repository": body.repository, "revision_id": body.revision_id})
    return DeploymentChoice.model_validate(result.model_dump())


@router.post("/v1/mlops/deployments/{deployment_id}/infer", response_model=InferResult)
def infer(deployment_id: str, body: InferRequest, request: Request) -> InferResult:
    user = training_admin(request)
    ivp = configured_ivp()
    deployment = ivp.deployment(deployment_id)
    try:
        result = ivp.infer(deployment, body)
    except (ValueError, OSError) as error:
        raise HTTPException(422, str(error)) from error
    # Read again after inference: a redeploy during the request must not validate another revision.
    current = ivp.deployment(deployment_id)
    if current.status != "RUNNING" or current.model_version_id != deployment.model_version_id:
        raise HTTPException(409, "Deployment changed during inference; run the test again")
    if current.model_repository and current.model_revision:
        revision = ivp.revision(current.model_repository, current.model_revision)
        if revision.id != current.model_version_id or revision.status != "COMPLETED":
            raise HTTPException(409, "Deployment does not match its completed registry revision")
        with context(request).database._pool.connection() as conn:
            conn.execute("UPDATE model_publications SET state='ready',deployment_id=%s,verified_model_version_id=%s,"
                "verified_at=now(),error=NULL,updated_at=now() WHERE repository=%s AND revision_id=%s AND state IN ('uploaded','ready')",
                (current.id, revision.id, revision.repository, revision.revision_id))
    context(request).database.record_audit(user.user_id, "model.inferred", None,
        {"deployment_id": deployment_id, "model_version_id": current.model_version_id, "elapsed_ms": result.elapsed_ms})
    return result


@router.get("/v1/mlops/publications", response_model=list[Publication])
def publications(request: Request) -> list[Publication]:
    training_admin(request)
    with context(request).database._pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute("SELECT * FROM model_publications ORDER BY created_at DESC LIMIT 200").fetchall()
    return [Publication.model_validate(row) for row in rows]


@router.post("/v1/training/runs/{name}/publish", response_model=Publication, status_code=202)
def publish(name: str, body: PublishRequest, request: Request) -> Publication:
    user = training_admin(request)
    if not RUN_NAME.fullmatch(name) or "--" in name:
        raise HTTPException(422, "Choose an original run; archived attempts share checkpoint folders")
    ivp = configured_ivp()
    identity = ivp.identity()
    if body.repository.split("/", 1)[0] != identity.username:
        raise HTTPException(422, f"Repository owner must be {identity.username}")
    coder = configured_coder()
    metrics = parse_run_metrics(name, coder.run(coder.workspace(), metrics_script(name), timeout=30, stdin_text=None))
    if metrics is None or metrics.phase != "finished":
        raise HTTPException(409, "Only finished training runs can be published")
    checkpoint = body.checkpoint or metrics.best_checkpoint or metrics.last_checkpoint
    if not checkpoint:
        raise HTTPException(409, f"Training run has no remaining checkpoint to upload: run={name}")
    if checkpoint not in {metrics.best_checkpoint, metrics.last_checkpoint}:
        raise HTTPException(422, f"Choose the run's best or last checkpoint: run={name}, checkpoint={checkpoint}")
    with context(request).database._pool.connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (body.repository,))
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (name,))
        existing = read_publication(conn, name)
        if existing:
            if existing.released_at is not None:
                raise HTTPException(409, "The local checkpoint has been released and cannot be uploaded again")
            if existing.state not in ("failed", "removed") or (existing.state == "failed" and existing.repository != body.repository):
                raise HTTPException(409, "This run already has a publication; use its existing repository")
            conn.execute("UPDATE model_publications SET id=%s,repository=%s,checkpoint=%s,state='waiting_training',"
                "revision_id=NULL,deployment_id=NULL,verified_at=NULL,verified_model_version_id=NULL,"
                "error=NULL,updated_at=now() WHERE id=%s", (uuid4(), body.repository, checkpoint, existing.id))
            result = read_publication(conn, name)
            if result is None:
                raise HTTPException(409, "Publication disappeared while retrying")
        else:
            result = enqueue_publication(conn, name, body.repository, checkpoint)
    context(request).database.record_audit(user.user_id, "model.publish_queued", None,
        {"run": name, "publication_id": str(result.id), "repository": body.repository, "checkpoint": checkpoint})
    return result


@router.post("/v1/training/runs/{name}/release", response_model=Publication)
def release(name: str, request: Request) -> Publication:
    user = training_admin(request)
    ivp = configured_ivp()
    with context(request).database._pool.connection() as conn:
        conn.execute("SELECT id FROM model_publications WHERE run_name=%s FOR UPDATE", (name,))
        publication = read_publication(conn, name)
        if publication is None:
            raise HTTPException(404, "This run has no publication")
        if publication.state == "released":
            return publication
        if (publication.state != "ready" or not publication.revision_id or not publication.deployment_id
                or not publication.verified_at or not publication.verified_model_version_id):
            raise HTTPException(409, "Upload, deployment and inference must all succeed before releasing the checkpoint")
        revision = ivp.revision(publication.repository, publication.revision_id)
        deployment = ivp.deployment(publication.deployment_id)
        try:
            validate_release(publication, revision, deployment)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        coder = configured_coder()
        output = coder.run(coder.workspace(), release_script(publication), timeout=60, stdin_text=None)
        if output.strip() != "RELEASED":
            raise HTTPException(502, f"Checkpoint release returned an unexpected result: {output[-500:]}")
        conn.execute("UPDATE model_publications SET state='released',released_at=now(),updated_at=now() WHERE id=%s", (publication.id,))
        result = read_publication(conn, name)
        if result is None:
            raise HTTPException(409, "Publication disappeared while releasing")
    context(request).database.record_audit(user.user_id, "model.checkpoint_released", None,
        {"run": name, "checkpoint": publication.checkpoint, "repository": publication.repository, "revision_id": publication.revision_id})
    return result
