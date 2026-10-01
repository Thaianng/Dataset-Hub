"""Admin-only IVP publication, deployment and inference using the server-held upload token."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from psycopg.rows import dict_row

from storage_api.coder_client import configured_coder
from storage_api.deps import context
from storage_api.ivp import (DeployRequest, DeploymentChoice, DeploymentTemplate, InferRequest, InferResult, IvpIdentity,
    IvpRepository, IvpCluster, configured_ivp)
from storage_api.model_publications import Publication, enqueue_publication, read_publication, release_script, validate_release
from storage_api.routers.training import training_admin
from storage_api.training_runs import RUN_NAME, metrics_script, parse_run_metrics

router = APIRouter()


class PublishRequest(BaseModel):
    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


@router.get("/v1/mlops/connection", response_model=IvpIdentity)
def connection(request: Request) -> IvpIdentity:
    training_admin(request)
    return configured_ivp().identity()


@router.get("/v1/mlops/models", response_model=list[IvpRepository])
def models(request: Request) -> list[IvpRepository]:
    training_admin(request)
    return configured_ivp().repositories()


@router.get("/v1/mlops/deployments", response_model=list[DeploymentChoice])
def deployments(request: Request) -> list[DeploymentChoice]:
    training_admin(request)
    return [DeploymentChoice.model_validate(item.model_dump()) for item in configured_ivp().deployments()]


@router.get("/v1/mlops/templates", response_model=list[DeploymentTemplate])
def templates(request: Request) -> list[DeploymentTemplate]:
    training_admin(request)
    return configured_ivp().templates()


@router.get("/v1/mlops/clusters", response_model=list[IvpCluster])
def clusters(request: Request) -> list[IvpCluster]:
    training_admin(request)
    return configured_ivp().clusters()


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
    with context(request).database._pool.connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (name,))
        existing = read_publication(conn, name)
        if existing:
            if existing.state != "failed" or existing.repository != body.repository:
                raise HTTPException(409, "This run already has a publication; use its existing repository")
            conn.execute("UPDATE model_publications SET state='waiting_training',error=NULL,updated_at=now() WHERE id=%s", (existing.id,))
            result = read_publication(conn, name)
            if result is None:
                raise HTTPException(409, "Publication disappeared while retrying")
        else:
            result = enqueue_publication(conn, name, body.repository)
    context(request).database.record_audit(user.user_id, "model.publish_queued", None,
        {"run": name, "publication_id": str(result.id), "repository": body.repository})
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
