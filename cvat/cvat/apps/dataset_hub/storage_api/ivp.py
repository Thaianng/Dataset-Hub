"""IVP registry and deployment API contracts, verified against the server OpenAPI schema."""

import logging
import os
import time
from typing import Literal, TypeVar
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ConfigDict, Field, JsonValue, SecretStr, ValidationError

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


class TemplatePage(BaseModel):
    items: list[DeploymentTemplate]
    total: int


class DeployRequest(BaseModel):
    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    revision_id: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    template_deployment_id: str = Field(min_length=1, max_length=160)
    template_id: str = Field(min_length=1, max_length=160)
    name: str = Field(min_length=1, max_length=120, pattern=r"^[a-z0-9][a-z0-9-]*$")


class InferRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=16000, pattern=r"\S")
    image: str | None = Field(max_length=14000000)
    max_tokens: int = Field(ge=1, le=4096)
    temperature: float = Field(ge=0, le=2)


class ChatMessage(BaseModel):
    content: str = Field(min_length=1)


class ChatChoice(BaseModel):
    message: ChatMessage


class ChatResponse(BaseModel):
    choices: list[ChatChoice] = Field(min_length=1)


class InferResult(BaseModel):
    text: str
    elapsed_ms: int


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
                    headers={"Secret-key": token, "Authorization": f"Bearer {token}"},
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
        template = self.deployment(body.template_deployment_id)
        if not template.openai_compatible:
            raise IvpError("Select an OpenAI-compatible deployment as the runtime template for SFT models")
        payload = DeploymentConfig.model_validate(template.model_dump()).model_dump(mode="json")
        return self.request("POST", "/deployments/", {**payload,
            "model_version_id": revision.id, "deployment_name": body.name, "template_id": body.template_id}, IvpDeployment)

    def infer(self, deployment: IvpDeployment, body: InferRequest) -> InferResult:
        if deployment.status != "RUNNING" or not deployment.openai_compatible:
            raise IvpError(f"Deployment {deployment.id} must be RUNNING and OpenAI-compatible to infer")
        content: JsonValue = body.prompt
        if body.image:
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
            content = [{"type": "text", "text": body.prompt}, {"type": "image_url", "image_url": {"url": body.image}}]
        started = time.monotonic()
        result = self.request("POST", f"/deployments/{quote(deployment.id, safe='')}/test-endpoint",
            {"model": "/models", "messages": [{"role": "user", "content": content}],
             "max_tokens": body.max_tokens, "temperature": body.temperature, "stream": False}, ChatResponse)
        text = result.choices[0].message.content
        if not text.strip():
            raise IvpError(f"Deployment {deployment.id} returned an empty completion")
        return InferResult(text=text, elapsed_ms=round((time.monotonic() - started) * 1000))


def configured_ivp() -> IvpConnector:
    token = os.environ.get("UPLOAD_TOKEN", "")
    if not token:
        raise IvpError("UPLOAD_TOKEN is missing from the Hub server environment")
    return IvpConnector(os.environ.get("IVP_SERVER", DEFAULT_IVP_SERVER), SecretStr(token))
