"""IVP registry and deployment API contracts, verified against the server OpenAPI schema."""

import logging
import os
import time
from typing import Literal, TypeVar
from urllib.parse import quote

import httpx
from pydantic import AliasPath, BaseModel, ConfigDict, Field, JsonValue, NonNegativeInt, SecretStr, ValidationError, model_validator
from storage_api.inference_geometry import PredictedRegion, parse_regions

logger = logging.getLogger(__name__)
DEFAULT_IVP_SERVER = "https://vts-aip-core-h200.vts-ai.space/api/v1"
ResponseModel = TypeVar("ResponseModel", bound=BaseModel)


class IvpError(RuntimeError):
    pass


class IvpAuthenticationError(IvpError):
    """The upstream token was rejected; retrying the same credentials cannot fix it."""


class IvpIdentity(BaseModel):
    username: str
    permissions: list[str]


class RevisionManifest(BaseModel):
    file_count: int
    total_size: int


class IvpRevision(BaseModel):
    id: str
    repository: str
    revision_id: str
    status: str
    manifest: RevisionManifest


class IvpRepository(BaseModel):
    repository: str
    revisions: list[IvpRevision]


class DeletedRepository(BaseModel):
    status: Literal["DELETED"]
    repository: str


class DeletedRevision(DeletedRepository):
    revision_id: str


class RepositoryPage(BaseModel):
    items: list[IvpRepository]
    total: int


class DeploymentConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")
    cluster_id: str
    inference_service: str
    runtime_uri: str
    cluster_url: str
    cpu_request: float
    cpu_limit: float
    memory_request: float
    memory_limit: float
    gpu_type: str | None
    gpu_profile: str
    gpu_limit: int | None
    envs: dict[str, str] | None
    command: list[str] | None
    arguments: list[str] | None
    replicas: int
    openai_compatible: bool


class IvpDeployment(DeploymentConfig):
    id: str
    deployment_name: str
    model_version_id: str
    model_repository: str | None
    model_revision: str | None
    endpoint_url: str | None
    gateway_model_name: str | None
    status: Literal["PROCESSING", "RESTARTING", "RUNNING", "STOPPED", "FAILED"]


class DeploymentPage(BaseModel):
    items: list[IvpDeployment]
    total: int


class DeleteDeploymentResponse(BaseModel):
    success: bool
    message: str


class DeploymentChoice(BaseModel):
    """Only public deployment metadata crosses the Hub API boundary."""
    id: str
    deployment_name: str
    model_repository: str | None
    model_revision: str | None
    status: str
    openai_compatible: bool


class DeploymentTemplate(BaseModel):
    id: str
    name: str
    openai_compatible: bool = Field(validation_alias=AliasPath("default_values", "openai_compatible"))
    cpu_request: float = Field(validation_alias=AliasPath("default_values", "resources", "cpu", "request"))
    cpu_limit: float = Field(validation_alias=AliasPath("default_values", "resources", "cpu", "limit"))
    memory_request: float = Field(validation_alias=AliasPath("default_values", "resources", "memory", "request"))
    memory_limit: float = Field(validation_alias=AliasPath("default_values", "resources", "memory", "limit"))
    gpu_type: str | None = Field(validation_alias=AliasPath("default_values", "resources", "gpu", "type"))
    gpu_profile: str = Field(validation_alias=AliasPath("default_values", "resources", "gpu", "profile"))
    gpu_limit: int | None = Field(validation_alias=AliasPath("default_values", "resources", "gpu", "limit"))
    replicas: int = Field(gt=0, validation_alias=AliasPath("default_values", "scaling", "replicas"))


class TemplateRuntime(BaseModel):
    inference_service: str = Field(validation_alias=AliasPath("default_values", "inference_service"))
    runtime_uri: str = Field(validation_alias=AliasPath("default_values", "runtime", "image"))
    envs: dict[str, str] = Field(validation_alias=AliasPath("default_values", "runtime", "envs"))
    command: list[str] = Field(validation_alias=AliasPath("default_values", "runtime", "command"))
    arguments: list[str] = Field(validation_alias=AliasPath("default_values", "runtime", "arguments"))
    replicas: int = Field(validation_alias=AliasPath("default_values", "scaling", "replicas"))
    openai_compatible: bool = Field(validation_alias=AliasPath("default_values", "openai_compatible"))


class ClusterResources(BaseModel):
    cpu: float = Field(ge=0, allow_inf_nan=False)
    memory: float = Field(ge=0, allow_inf_nan=False)
    gpuDetail: dict[str, dict[str, NonNegativeInt]]


class IvpCluster(BaseModel):
    id: str
    name: str
    cluster_url: str = Field(min_length=1)
    is_active: bool
    total_resources: ClusterResources | None
    used_resources: ClusterResources | None


class ClusterPage(BaseModel):
    items: list[IvpCluster]
    total: int


class TemplatePage(BaseModel):
    items: list[DeploymentTemplate]
    total: int


class DeployRequest(BaseModel):
    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    revision_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    cluster_id: str = Field(min_length=1, max_length=160)
    template_id: str = Field(min_length=1, max_length=160)
    name: str = Field(min_length=1, max_length=120, pattern=r"^[a-z0-9][a-z0-9-]*$")
    cpu_request: float = Field(gt=0, allow_inf_nan=False)
    cpu_limit: float = Field(gt=0, allow_inf_nan=False)
    memory_request: float = Field(gt=0, allow_inf_nan=False)
    memory_limit: float = Field(gt=0, allow_inf_nan=False)
    gpu_type: str | None
    gpu_profile: str = Field(min_length=1)
    gpu_limit: int | None = Field(ge=0)

    @model_validator(mode="after")
    def validate_resources(self) -> "DeployRequest":
        if self.cpu_request > self.cpu_limit or self.memory_request > self.memory_limit:
            raise ValueError("CPU and memory requests must not exceed their limits")
        return self


InferTask = Literal["question-answering", "object-detection", "text-detection", "document-layout"]


class InferRequest(BaseModel):
    task: InferTask = "question-answering"
    prompt: str = Field(min_length=1, max_length=16000, pattern=r"\S")
    image: str | None = Field(max_length=14000000)
    max_tokens: int = Field(ge=1, le=32768)
    temperature: float = Field(ge=0, le=2)

    @model_validator(mode="after")
    def box_image_required(self) -> "InferRequest":
        if self.task != "question-answering" and not self.image:
            raise ValueError("Box inference requires an attached image")
        return self


class ChatMessage(BaseModel):
    content: str = Field(min_length=1)


class ChatChoice(BaseModel):
    message: ChatMessage
    finish_reason: str | None = None


class ChatResponse(BaseModel):
    choices: list[ChatChoice] = Field(min_length=1)


class InferTimings(BaseModel):
    prepare_ms: int
    endpoint_ms: int
    parse_ms: int
    storage_ms: int = 0
    queue_ms: int = 0


class InferResult(BaseModel):
    text: str
    elapsed_ms: int
    regions: list[PredictedRegion] = Field(default_factory=list)
    # The model hit max_tokens: regions are the blocks that finished before the cut.
    truncated: bool = False
    timings: InferTimings | None = None


def upright(content: bytes) -> tuple[bytes, str, int]:
    """Bake the EXIF orientation into the pixels: browsers show phone photos rotated, vLLM reads raw pixels.

    Returns (bytes, PIL format, EXIF orientation); unrotated images come back unchanged.
    """
    from io import BytesIO
    from PIL import Image, ImageOps
    with Image.open(BytesIO(content)) as image:
        kind = image.format or "PNG"
        orientation = image.getexif().get(0x0112, 1)
        if orientation not in range(2, 9):
            return content, kind, 1
        rotated = ImageOps.exif_transpose(image)
        buffer = BytesIO()
        rotated.save(buffer, format=kind, **({"quality": 95} if kind in {"JPEG", "WEBP"} else {}))
        return buffer.getvalue(), kind, orientation


def user_content(body: InferRequest) -> JsonValue:
    """Validate the image, then send it before the newline-terminated prompt as in multimodal training."""
    if not body.image:
        return body.prompt
    import base64
    import binascii
    from io import BytesIO
    from PIL import Image
    if not body.image.startswith(("data:image/png;base64,", "data:image/jpeg;base64,", "data:image/webp;base64,")):
        raise ValueError("Image must be a base64 PNG, JPEG or WebP data URL")
    try:
        image_bytes = base64.b64decode(body.image.split(",", 1)[1], validate=True)
    except binascii.Error as error:
        raise ValueError("Image contains invalid base64") from error
    if len(image_bytes) > 10 * 1024 * 1024:
        raise ValueError("Image exceeds 10 MB")
    with Image.open(BytesIO(image_bytes)) as image:
        image.verify()
    image_bytes, kind, orientation = upright(image_bytes)
    url = body.image if orientation == 1 else f"data:image/{kind.lower()};base64,{base64.b64encode(image_bytes).decode('ascii')}"
    return [{"type": "image_url", "image_url": {"url": url}},
        {"type": "text", "text": body.prompt.removesuffix("\n") + "\n"}]


class IvpConnector:
    def __init__(self, server: str, token: SecretStr) -> None:
        self.server = server.rstrip("/")
        self.token = token

    def request(self, method: str, path: str, body: dict[str, JsonValue] | None,
                response_model: type[ResponseModel]) -> ResponseModel:
        token = self.token.get_secret_value()
        for attempt in range(1, 4):
            try:
                response = httpx.request(method, self.server + path, json=body,
                    headers={"Secret-key": token},
                    timeout=180 if path.endswith("test-endpoint") else 30, follow_redirects=False)
                response.raise_for_status()
                return response_model.model_validate_json(response.content)
            except ValidationError as error:
                detail = response.text[:1000].replace(token, "<redacted>")
                raise IvpError(f"IVP {method} {path}: invalid {response_model.__name__} response, "
                    f"status={response.status_code}, body={detail}") from error
            except (httpx.HTTPStatusError, httpx.TransportError) as error:
                status = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None
                detail = error.response.text[:1500] if isinstance(error, httpx.HTTPStatusError) else str(error)
                detail = detail.replace(token, "<redacted>")
                if status in (401, 403):
                    raise IvpAuthenticationError(f"IVP {method} {path}: status={status}, response={detail}") from error
                # Creation is not idempotent: a timeout may already have created a deployment.
                retryable = status == 429 or (method == "GET" and (status is None or status >= 500))
                if attempt == 3 or not retryable:
                    raise IvpError(f"IVP {method} {path}: status={status}, response={detail}") from error
                logger.warning("IVP request will be retried", extra={"method": method, "path": path,
                    "status": status, "attempt": attempt})
                time.sleep(attempt)
        raise IvpError(f"IVP {method} {path} exhausted its attempts")

    def identity(self) -> IvpIdentity:
        return self.request("GET", "/auth/sdk-token/verify", None, IvpIdentity)

    def repositories(self) -> list[IvpRepository]:
        items: list[IvpRepository] = []
        while True:
            page = self.request("GET", f"/models?limit=100&offset={len(items)}", None, RepositoryPage)
            items = [*items, *page.items]
            if len(items) >= page.total:
                return items
            if not page.items:
                raise IvpError("IVP model pagination returned an empty page before total was reached")

    def revision(self, repository: str, revision_id: str) -> IvpRevision:
        return self.request("GET",
            f"/models/{quote(repository, safe='/')}/revisions/{quote(revision_id, safe='')}", None, IvpRevision)

    def delete_repository(self, repository: str) -> None:
        result = self.request("DELETE", f"/models/{quote(repository, safe='/')}", None, DeletedRepository)
        if result.repository != repository:
            raise IvpError(f"IVP deleted an unexpected repository: requested={repository}, response={result.repository}")

    def delete_revision(self, repository: str, revision_id: str) -> None:
        result = self.request("DELETE", f"/models/{quote(repository, safe='/')}/revisions/{quote(revision_id, safe='')}", None, DeletedRevision)
        if result.repository != repository or result.revision_id != revision_id:
            raise IvpError(f"IVP deleted an unexpected revision: requested={repository}@{revision_id}, response={result.repository}@{result.revision_id}")

    def deployments(self) -> list[IvpDeployment]:
        items: list[IvpDeployment] = []
        while True:
            page = self.request("GET", f"/deployments/?limit=100&offset={len(items)}", None, DeploymentPage)
            items = [*items, *page.items]
            if len(items) >= page.total:
                return items
            if not page.items:
                raise IvpError("IVP deployment pagination returned an empty page before total was reached")

    def deployment(self, identifier: str) -> IvpDeployment:
        return self.request("GET", f"/deployments/{quote(identifier, safe='')}", None, IvpDeployment)

    def delete_deployment(self, identifier: str) -> None:
        result = self.request("DELETE", f"/deployments/{quote(identifier, safe='')}", None, DeleteDeploymentResponse)
        if not result.success:
            raise IvpError(f"IVP could not delete deployment {identifier}: {result.message}")

    def start_deployment(self, identifier: str) -> IvpDeployment:
        return self.request("PATCH", f"/deployments/{quote(identifier, safe='')}/start", None, IvpDeployment)

    def stop_deployment(self, identifier: str) -> IvpDeployment:
        return self.request("PATCH", f"/deployments/{quote(identifier, safe='')}/stop", None, IvpDeployment)

    def templates(self) -> list[DeploymentTemplate]:
        items: list[DeploymentTemplate] = []
        while True:
            page = self.request("GET", f"/templates?type=DEPLOYMENT&limit=100&offset={len(items)}", None, TemplatePage)
            items = [*items, *page.items]
            if len(items) >= page.total:
                return items
            if not page.items:
                raise IvpError("IVP template pagination returned an empty page before total was reached")

    def deploy(self, body: DeployRequest) -> IvpDeployment:
        revision = self.revision(body.repository, body.revision_id)
        if revision.status != "COMPLETED" or revision.manifest.file_count == 0:
            raise IvpError(f"Revision is not ready: {body.repository}@{body.revision_id}, status={revision.status}")
        template = self.request("GET", f"/templates/{quote(body.template_id, safe='')}", None, TemplateRuntime)
        if not template.openai_compatible:
            raise IvpError("Select an OpenAI-compatible runtime template for SFT models")
        cluster = next((item for item in self.clusters() if item.id == body.cluster_id), None)
        if cluster is None or not cluster.is_active:
            raise IvpError(f"Cluster {body.cluster_id} is missing or inactive")
        if body.gpu_limit:
            if cluster.total_resources is None or cluster.used_resources is None:
                raise IvpError(f"Cluster {cluster.name} has no GPU capacity data; refresh resources before deploying")
            profiles = cluster.total_resources.gpuDetail.get(body.gpu_type or "", {})
            if body.gpu_profile not in profiles:
                raise IvpError(f"Cluster {cluster.name} does not support GPU {body.gpu_type}, profile {body.gpu_profile}")
            total = profiles[body.gpu_profile]
            used_profiles = cluster.used_resources.gpuDetail.get(body.gpu_type or "", {})
            if body.gpu_profile not in used_profiles:
                raise IvpError(f"Cluster {cluster.name} has no usage data for {body.gpu_type}/{body.gpu_profile}")
            available = max(0, total - used_profiles[body.gpu_profile])
            requested = body.gpu_limit * template.replicas
            if requested > available:
                raise IvpError(f"Cluster {cluster.name}: {body.gpu_type}/{body.gpu_profile} has {available}/{total} free; "
                    f"requested {body.gpu_limit} GPU x {template.replicas} replicas = {requested}. Choose another profile or cluster")
        payload = {**template.model_dump(mode="json"),
            **body.model_dump(mode="json", exclude={"repository", "revision_id", "name"}),
            "cluster_url": cluster.cluster_url}
        return self.request("POST", "/deployments/", {**payload,
            "model_version_id": revision.id, "deployment_name": body.name, "template_id": body.template_id}, IvpDeployment)

    def clusters(self) -> list[IvpCluster]:
        items: list[IvpCluster] = []
        while True:
            page = self.request("GET", f"/clusters/?limit=100&offset={len(items)}", None, ClusterPage)
            items = [*items, *page.items]
            if len(items) >= page.total:
                return items
            if not page.items:
                raise IvpError("IVP cluster pagination returned an empty page before total was reached")

    def infer(self, deployment: IvpDeployment, body: InferRequest) -> InferResult:
        if deployment.status != "RUNNING" or not deployment.openai_compatible:
            raise IvpError(f"Deployment {deployment.id} must be RUNNING and OpenAI-compatible to infer")
        content = user_content(body)
        started = time.monotonic()
        result = self.request("POST", f"/deployments/{quote(deployment.id, safe='')}/test-endpoint",
            {"model": "/models", "messages": [{"role": "user", "content": content}],
             "max_tokens": body.max_tokens, "temperature": body.temperature, "top_p": 0.1, "stream": False}, ChatResponse)
        text = result.choices[0].message.content
        if not text.strip():
            raise IvpError(f"Deployment {deployment.id} returned an empty completion")
        truncated = result.choices[0].finish_reason == "length"
        regions = parse_regions(text, truncated) if body.task != "question-answering" else []
        return InferResult(text=text, elapsed_ms=round((time.monotonic() - started) * 1000), regions=regions, truncated=truncated)


def configured_ivp() -> IvpConnector:
    token = os.environ.get("UPLOAD_TOKEN", "")
    if not token:
        raise IvpError("UPLOAD_TOKEN is missing from the Hub server environment")
    return IvpConnector(os.environ.get("IVP_SERVER", DEFAULT_IVP_SERVER), SecretStr(token))
