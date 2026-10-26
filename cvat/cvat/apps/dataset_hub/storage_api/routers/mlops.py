"""Admin-only IVP publication, deployment and inference using the server-held upload token."""

import hashlib
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from pydantic import BaseModel, Field, SecretStr, model_validator
from psycopg.rows import dict_row

from storage_api.coder_client import configured_coder
from storage_api.db import infer_runs
from storage_api.deps import context
from storage_api.inference_geometry import PredictedRegion
from storage_api.models import Sha256Hex
from storage_api.ivp import (DeployRequest, DeploymentChoice, DeploymentTemplate, InferRequest, InferResult, IvpIdentity,
    IvpRepository, IvpRevision, IvpCluster, IvpConnector, configured_ivp)
from storage_api.model_publications import Publication, enqueue_publication, read_publication, release_script, validate_release
from storage_api.pdf_split import MAX_DPI, MIN_DPI, RENDER_DPI, PdfSplitError, count_pdf_pages, render_pdf_page
from storage_api.kie_extract import KieField, KieLanguage, check_schema, detect_language, render_extract_prompt
from storage_api.openai_infer import Endpoint, EndpointChoice, configured_endpoints, infer_endpoint
from storage_api.routers.prelabel import _list_all_active_images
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


class EndpointInferRequest(InferRequest):
    """A preset name (server-held URL, model and key win), or a URL and model typed for this run only."""
    preset: str | None = Field(default=None, max_length=80)
    url: str | None = Field(default=None, pattern=r"^https?://", max_length=2000)
    model: str | None = Field(default=None, max_length=200)
    api_key: str | None = Field(default=None, max_length=4096)

    @model_validator(mode="after")
    def endpoint_chosen(self) -> "EndpointInferRequest":
        if not self.preset and not (self.url and self.model):
            raise ValueError("Choose a preset or enter both endpoint URL and model")
        return self


class KiePromptRequest(BaseModel):
    fields: list[KieField] = Field(min_length=1, max_length=200)
    language: KieLanguage | None = None
    pages: int = Field(default=1, ge=1, le=50)


class KiePrompt(BaseModel):
    language: str
    prompt: str


@router.post("/v1/mlops/kie-prompt", response_model=KiePrompt)
def kie_prompt(body: KiePromptRequest, request: Request) -> KiePrompt:
    """The exact prompt a KIE run with this schema sends, so the page shows the model's input rather than its own copy."""
    training_admin(request)
    try:
        check_schema(body.fields)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    language = detect_language(body.fields, body.language)
    return KiePrompt(language=language, prompt=render_extract_prompt(body.fields, language, body.pages))


@router.get("/v1/mlops/endpoints", response_model=list[EndpointChoice])
def endpoints(request: Request) -> list[EndpointChoice]:
    training_admin(request)
    return [EndpointChoice.model_validate(item.model_dump(exclude={"api_key"})) for item in configured_endpoints()]


@router.post("/v1/mlops/infer", response_model=InferResult)
def infer_openai(body: EndpointInferRequest, request: Request) -> InferResult:
    user = training_admin(request)
    if body.preset:
        endpoint = next((item for item in configured_endpoints() if item.name == body.preset), None)
        if endpoint is None:
            raise HTTPException(404, f"Infer endpoint preset does not exist: {body.preset}")
    else:
        endpoint = Endpoint(name="custom", url=body.url, model=body.model, api_key=SecretStr(body.api_key) if body.api_key else None)
    try:
        result = infer_endpoint(endpoint, body)
    except (ValueError, OSError) as error:
        raise HTTPException(422, str(error)) from error
    context(request).database.record_audit(user.user_id, "model.inferred", None,
        {"endpoint": endpoint.url, "model": endpoint.model, "preset": body.preset, "elapsed_ms": result.elapsed_ms})
    return result


# The playground keeps an uploaded PDF on local disk for a few hours, so each page can be shown and run without
# uploading the file again. Nothing reaches a dataset; files are named by content hash and pruned on the next upload.
PLAYGROUND_DIR = Path(tempfile.gettempdir()) / "dataset-hub-playground"
PLAYGROUND_TTL_SECONDS = 6 * 3600


class PlaygroundPdf(BaseModel):
    id: Sha256Hex
    name: str
    n_pages: int


def keep_playground_pdf(content: bytes) -> tuple[str, int]:
    n_pages = count_pdf_pages(content)
    digest = hashlib.sha256(content).hexdigest()
    PLAYGROUND_DIR.mkdir(parents=True, exist_ok=True)
    expired = time.time() - PLAYGROUND_TTL_SECONDS
    for old in PLAYGROUND_DIR.glob("*.pdf"):
        if old.stat().st_mtime < expired:
            old.unlink(missing_ok=True)
    path = PLAYGROUND_DIR / f"{digest}.pdf"
    if path.exists():
        path.touch()
    else:
        partial = path.with_suffix(f".{uuid4().hex}.part")
        partial.write_bytes(content)
        partial.replace(path)
    return digest, n_pages


@router.post("/v1/mlops/playground/pdf", response_model=PlaygroundPdf)
async def playground_pdf(request: Request) -> PlaygroundPdf:
    """Keep a PDF for the playground and return its page count; the pages are then read one by one."""
    await run_in_threadpool(training_admin, request)
    form = await request.form(max_files=1, max_fields=1)
    upload = form.get("file")
    if not isinstance(upload, UploadFile):
        raise HTTPException(422, "Missing PDF file")
    limit = context(request).settings.max_pdf_bytes
    content = await upload.read(limit + 1)
    if len(content) > limit:
        raise HTTPException(413, f"PDF exceeds {limit} bytes")
    try:
        digest, n_pages = await run_in_threadpool(keep_playground_pdf, content)
    except PdfSplitError as error:
        raise HTTPException(422, str(error)) from error
    return PlaygroundPdf(id=digest, name=upload.filename or "document.pdf", n_pages=n_pages)


@router.get("/v1/mlops/playground/pdf/{pdf_id}/pages/{page}")
def playground_pdf_page(pdf_id: Sha256Hex, page: int, request: Request, width: int | None = Query(None, ge=32, le=1024),
                        dpi: int = Query(RENDER_DPI, ge=MIN_DPI, le=MAX_DPI)) -> Response:
    """A page as PNG at `dpi` (what the model gets), or a JPEG thumbnail when `width` is set."""
    training_admin(request)
    path = PLAYGROUND_DIR / f"{pdf_id}.pdf"
    if not path.exists():
        raise HTTPException(404, "PDF đã hết hạn trên server; chọn lại file.")
    try:
        image, _ = render_pdf_page(str(path), page, width, dpi)
    except PdfSplitError as error:
        raise HTTPException(422, str(error)) from error
    return Response(image, media_type="image/jpeg" if width else "image/png", headers={"Cache-Control": "private, max-age=3600"})


class InferRunRequest(BaseModel):
    """Batch runs keep no secrets: a preset's key stays in INFER_ENDPOINTS, a typed endpoint runs without one."""
    dataset_id: UUID
    preset: str | None = Field(default=None, max_length=80)
    url: str | None = Field(default=None, pattern=r"^https?://", max_length=2000)
    model: str | None = Field(default=None, max_length=200)
    task: Literal["document-layout", "object-detection", "text-detection"]
    prompt: str = Field(min_length=1, max_length=16000)
    max_tokens: int = Field(ge=1, le=32768)
    # Only these dataset images (e.g. the files just uploaded from the Infer page); all active images when omitted.
    content_sha256s: list[Sha256Hex] | None = Field(default=None, min_length=1, max_length=10000)

    @model_validator(mode="after")
    def endpoint_chosen(self) -> "InferRunRequest":
        if not self.preset and not (self.url and self.model):
            raise ValueError("Choose a preset or enter both endpoint URL and model")
        return self


class InferRun(BaseModel):
    run_id: UUID
    dataset_id: UUID
    status: str
    preset: str | None
    endpoint_url: str
    model: str
    task: str
    max_tokens: int
    n_total: int
    n_done: int
    n_failed: int
    n_truncated: int
    n_verified: int = 0
    n_saved: int = 0
    annotation_set_id: UUID | None
    verified_set_id: UUID | None = None
    sync_error: str | None = None
    error_msg: str | None
    created_by: str
    created_at: datetime
    updated_at: datetime


class InferRunItem(BaseModel):
    content_sha256: str
    original_name: str
    width: int
    height: int
    status: str
    truncated: bool
    elapsed_ms: int | None
    error_msg: str | None
    n_regions: int | None = None
    review_status: Literal["new", "edited", "verified", "removed"] = "new"
    edited: bool = False
    saved: bool = False


class InferRunDetail(InferRun):
    items: list[InferRunItem]


class InferRunItemResult(InferRunItem):
    raw_text: str | None
    regions: list[PredictedRegion] | None
    edited_regions: list[PredictedRegion] | None = None


class InferItemReview(BaseModel):
    """Edited blocks (upright 0-1000 frame), a return to the model's blocks, and/or a review decision."""
    regions: list[PredictedRegion] | None = Field(default=None, max_length=2000)
    revert: bool = False
    review_status: Literal["new", "edited", "verified", "removed"] | None = None

    @model_validator(mode="after")
    def one_change(self) -> "InferItemReview":
        if self.regions is not None and self.revert:
            raise ValueError("Send edited regions or revert, not both")
        if self.regions is None and not self.revert and self.review_status is None:
            raise ValueError("Nothing to change")
        return self


def infer_run_or_404(request: Request, run_id: UUID) -> dict:
    run = infer_runs.get_run(context(request).database._pool, run_id)
    if run is None:
        raise HTTPException(404, f"Infer run does not exist: {run_id}")
    return run


@router.post("/v1/mlops/infer-runs", response_model=InferRun, status_code=201)
def create_infer_run(body: InferRunRequest, request: Request) -> InferRun:
    user = training_admin(request)
    storage = context(request)
    if body.preset:
        endpoint = next((item for item in configured_endpoints() if item.name == body.preset), None)
        if endpoint is None:
            raise HTTPException(404, f"Infer endpoint preset does not exist: {body.preset}")
        url, model = endpoint.url, endpoint.model
    else:
        url, model = body.url, body.model
    images = _list_all_active_images(storage, body.dataset_id)
    if body.content_sha256s is not None:
        wanted = set(body.content_sha256s)
        images = [image for image in images if image[0] in wanted]
        if len(images) != len(wanted):
            raise HTTPException(422, f"{len(wanted) - len(images)} requested images are not active in dataset {body.dataset_id}")
    if not images:
        raise HTTPException(422, f"Dataset has no active images: {body.dataset_id}")
    if len(images) > 10000:
        raise HTTPException(422, f"One annotation set holds at most 10000 images; this dataset has {len(images)}")
    run_id = uuid4()
    infer_runs.create_run(storage.database._pool, {"run_id": run_id, "dataset_id": body.dataset_id, "preset": body.preset,
        "endpoint_url": url, "model": model, "task": body.task, "prompt": body.prompt, "max_tokens": body.max_tokens,
        "created_by": user.user_id}, images)
    storage.database.record_audit(user.user_id, "model.infer_run_created", body.dataset_id,
        {"run_id": str(run_id), "endpoint": url, "model": model, "preset": body.preset, "images": len(images)})
    return InferRun.model_validate(infer_run_or_404(request, run_id))


@router.get("/v1/mlops/infer-runs", response_model=list[InferRun])
def list_infer_runs(request: Request, dataset_id: UUID | None = None) -> list[InferRun]:
    training_admin(request)
    return [InferRun.model_validate(row) for row in infer_runs.list_runs(context(request).database._pool, dataset_id)]


@router.get("/v1/mlops/infer-runs/{run_id}", response_model=InferRunDetail)
def get_infer_run(run_id: UUID, request: Request) -> InferRunDetail:
    training_admin(request)
    run = infer_run_or_404(request, run_id)
    return InferRunDetail.model_validate({**run, "items": infer_runs.list_items(context(request).database._pool, run_id)})


@router.get("/v1/mlops/infer-runs/{run_id}/items/{content_sha256}", response_model=InferRunItemResult)
def get_infer_run_item(run_id: UUID, content_sha256: str, request: Request) -> InferRunItemResult:
    training_admin(request)
    item = infer_runs.get_item(context(request).database._pool, run_id, content_sha256)
    if item is None:
        raise HTTPException(404, f"Image is not part of infer run {run_id}: {content_sha256}")
    return item_result(item)


def item_result(item: dict) -> InferRunItemResult:
    regions = item["edited_regions"] if item["edited_regions"] is not None else item["regions"]
    return InferRunItemResult.model_validate({**item, "edited": item["edited_regions"] is not None,
                                              "n_regions": len(regions) if regions is not None else None})


@router.patch("/v1/mlops/infer-runs/{run_id}/items/{content_sha256}", response_model=InferRunItemResult)
def review_infer_run_item(run_id: UUID, content_sha256: str, body: InferItemReview, request: Request) -> InferRunItemResult:
    user = training_admin(request)
    regions = None if body.regions is None else [region.model_dump(mode="json") for region in body.regions]
    try:
        item = infer_runs.review_item(context(request).database._pool, run_id, content_sha256, regions, body.revert,
                                      body.review_status, user.user_id)
    except infer_runs.ReviewConflict as error:
        raise HTTPException(409, str(error)) from error
    if item is None:
        raise HTTPException(404, f"Image is not part of infer run {run_id}: {content_sha256}")
    if body.review_status == "removed":
        context(request).database.record_audit(user.user_id, "model.infer_item_removed", None,
            {"run_id": str(run_id), "content_sha256": content_sha256})
    return item_result(item)


@router.post("/v1/mlops/infer-runs/{run_id}/items/{content_sha256}/retry")
def retry_infer_run_item(run_id: UUID, content_sha256: str, request: Request) -> None:
    training_admin(request)
    if not infer_runs.retry_item(context(request).database._pool, run_id, content_sha256):
        raise HTTPException(409, "Only a finished or failed image that is still in the run can be run again")


@router.post("/v1/mlops/infer-runs/{run_id}/items/{content_sha256}/prioritize")
def prioritize_infer_run_item(run_id: UUID, content_sha256: str, request: Request) -> None:
    training_admin(request)
    infer_runs.prioritize_item(context(request).database._pool, run_id, content_sha256)


@router.post("/v1/mlops/infer-runs/{run_id}/cancel")
def cancel_infer_run(run_id: UUID, request: Request) -> None:
    user = training_admin(request)
    run = infer_run_or_404(request, run_id)
    if not infer_runs.cancel_run(context(request).database._pool, run_id):
        raise HTTPException(409, f"Only a running infer run can be cancelled; status={run['status']}")
    context(request).database.record_audit(user.user_id, "model.infer_run_cancelled", run["dataset_id"], {"run_id": str(run_id)})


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
