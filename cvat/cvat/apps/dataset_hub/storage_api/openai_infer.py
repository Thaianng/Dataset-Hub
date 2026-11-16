"""Interactive inference against any OpenAI-compatible endpoint (POST {base}/v1/chat/completions).

Endpoints are typed per run in the Infer page, or preset by admins through the INFER_ENDPOINTS
environment variable. Keys only come from the request or the environment; nothing is stored.
"""

import os
import time
import logging

import httpx
from pydantic import BaseModel, Field, SecretStr, TypeAdapter, ValidationError, field_validator

from storage_api.inference_geometry import parse_regions
from storage_api.ivp import ChatResponse, InferRequest, InferResult, InferTask, InferTimings, user_content

logger = logging.getLogger(__name__)

HTML_LAYOUT_PROMPT = """OCR this image to HTML, arranged as layout blocks. Each layout block must be a div with a data-bbox attribute in x0 y0 x1 y1 format. Bounding boxes are normalized to the 0-1000 range. The data-label attribute must contain exactly one of these labels:

- Title: the main title of the document
- Section Header: a heading that introduces a section
- Header: repeated or auxiliary content at the top of a page
- Footer: repeated or auxiliary content at the bottom of a page
- Paragraph: normal textual content that does not belong to another label
- Table: a table, preserving rows, columns, colspan, and rowspan in HTML
- Barcode: a one-dimensional barcode
- QR Code: a QR code
- Signature: a handwritten signature
- Stamp: an ink or digital stamp/seal
- Image: any other image, figure, photo, chart, or diagram

Preserve the natural reading order. Preserve all visible text accurately. Use HTML inside each block; tables must remain HTML tables. Use the simplest HTML structure that accurately represents the content. Return only the HTML layout blocks, without Markdown fences, explanations, JSON, or a surrounding html/body tag.
"""
# A preset's "prompt" may name one of these instead of carrying the full text in the environment.
PROMPT_TEMPLATES = {"html-layout": HTML_LAYOUT_PROMPT}


class InferError(RuntimeError):
    pass


class EndpointChoice(BaseModel):
    """Only public endpoint metadata crosses the Hub API boundary."""
    name: str = Field(min_length=1, max_length=80)
    url: str = Field(pattern=r"^https?://", max_length=2000)
    model: str = Field(min_length=1, max_length=200)
    task: InferTask | None = None
    prompt: str | None = Field(default=None, max_length=16000)
    max_tokens: int | None = Field(default=None, ge=1, le=32768)

    @field_validator("prompt")
    @classmethod
    def resolve_template(cls, value: str | None) -> str | None:
        return PROMPT_TEMPLATES.get(value, value) if value else value


class Endpoint(EndpointChoice):
    api_key: SecretStr | None = None


def configured_endpoints() -> list[Endpoint]:
    raw = os.environ.get("INFER_ENDPOINTS", "").strip()
    if not raw:
        return []
    try:
        return TypeAdapter(list[Endpoint]).validate_json(raw)
    except ValidationError as error:
        raise InferError(f"INFER_ENDPOINTS is not a valid JSON list of endpoints: {error}") from error


def chat_completions_url(url: str) -> str:
    base = url.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    return base + ("/chat/completions" if base.endswith("/v1") else "/v1/chat/completions")


def infer_endpoint(endpoint: Endpoint, body: InferRequest) -> InferResult:
    started = time.monotonic()
    content = user_content(body)
    key = endpoint.api_key.get_secret_value() if endpoint.api_key else ""
    target = chat_completions_url(endpoint.url)
    prepared = time.monotonic()
    try:
        response = httpx.post(target, json={"model": endpoint.model, "messages": [{"role": "user", "content": content}],
            "max_tokens": body.max_tokens, "temperature": body.temperature, "top_p": 0.1, "stream": False},
            headers={"Authorization": f"Bearer {key}"} if key else {}, timeout=600, follow_redirects=False)
        response.raise_for_status()
        received = time.monotonic()
        result = ChatResponse.model_validate_json(response.content)
    except (httpx.HTTPStatusError, ValidationError) as error:
        detail = response.text[:1000]
        raise InferError(f"{endpoint.model} at {target}: status={response.status_code}, "
            f"response={detail.replace(key, '<redacted>') if key else detail}") from error
    except httpx.TransportError as error:
        raise InferError(f"{endpoint.model} at {target}: {error}") from error
    choice = result.choices[0]
    text = choice.message.content
    if not text.strip():
        raise InferError(f"{endpoint.model} at {target} returned an empty completion")
    truncated = choice.finish_reason == "length"
    regions = parse_regions(text, truncated) if body.task != "question-answering" else []
    finished = time.monotonic()
    timings = InferTimings(prepare_ms=round((prepared - started) * 1000),
        endpoint_ms=round((received - prepared) * 1000), parse_ms=round((finished - received) * 1000))
    logger.info("infer.endpoint_completed", extra={"endpoint": target, "model": endpoint.model, "task": body.task,
        "request_image_chars": len(body.image) if body.image else 0, "response_bytes": len(response.content),
        **timings.model_dump()})
    return InferResult(text=text, elapsed_ms=round((finished - started) * 1000), regions=regions,
        truncated=truncated, timings=timings)
