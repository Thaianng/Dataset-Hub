"""Preview and persist OpenAI prelabel settings before a dataset run is approved."""

import logging
import time
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from storage_api.database import DatabaseConnector
from storage_api.errors import ConflictError
from storage_api.infer_worker import image_data_url
from storage_api.ivp import InferRequest, InferResult
from storage_api.models import PrelabelEndpointConfig, Sha256Hex
from storage_api.openai_infer import Endpoint, InferError, configured_endpoints, infer_endpoint
from storage_api.s3 import S3Connector
from storage_api.settings import Settings

logger = logging.getLogger(__name__)

class PrelabelEndpointDefaults(BaseModel):
    prompt: str
    max_tokens: int


class PrelabelPreviewRequest(PrelabelEndpointConfig):
    content_sha256: Sha256Hex


class PrelabelPreviewResponse(BaseModel):
    preview_id: UUID
    content_sha256: Sha256Hex
    status: Literal["pending", "running", "done", "failed"]
    result: InferResult | None
    error_msg: str | None


class PrelabelPreviewRow(PrelabelPreviewResponse):
    dataset_id: UUID
    actor_id: UUID
    config: PrelabelEndpointConfig
    created_at: datetime
    claimed_at: datetime | None = None


class EndpointPrelabelStart(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    preview_id: UUID


class PrelabelRetryState(BaseModel):
    retry_count: int = Field(ge=0, strict=True)
    error_msg: str | None


def prelabel_correction_config(config: PrelabelEndpointConfig, error_msg: str, attempt: int) -> PrelabelEndpointConfig:
    """Regenerate invalid HTML with model feedback without changing the saved run configuration."""
    prompt = (f"{config.prompt}\n\nCorrection attempt {attempt}. The previous response failed validation: {error_msg}\n"
        "Re-read the image and return the full corrected HTML layout. Every data-bbox must contain four finite "
        "numbers between 0 and 1000 with x0 < x1 and y0 < y1. Every layout block must have a non-empty "
        "data-label. Return only the complete corrected HTML, without explanations.\n")
    return PrelabelEndpointConfig.model_validate({**config.model_dump(), "prompt": prompt})


def prelabel_slots(config: PrelabelEndpointConfig, legacy_concurrency: int) -> list[PrelabelEndpointConfig]:
    primary = config.model_copy(update={"additional_endpoints": []})
    slots = [primary] * (config.concurrency or legacy_concurrency)
    for replica in config.additional_endpoints:
        slots.extend([primary.model_copy(update={"preset": None, "url": replica.url,
                                                "concurrency": replica.concurrency})] * replica.concurrency)
    return slots


def configured_prelabel_endpoint(config: PrelabelEndpointConfig) -> Endpoint:
    if config.preset is None:
        return Endpoint(name="custom", url=config.url, model=config.model)
    endpoint = next((item for item in configured_endpoints() if item.name == config.preset), None)
    if endpoint is None:
        raise InferError(f"Prelabel endpoint preset no longer exists: preset={config.preset!r}")
    if endpoint.url != config.url or endpoint.model != config.model:
        raise InferError(f"Prelabel endpoint preset changed; preview it again: preset={config.preset!r}")
    return endpoint


def infer_dataset_image(
    database: DatabaseConnector, s3: S3Connector, settings: Settings,
    config: PrelabelEndpointConfig, content_sha256: str,
) -> InferResult:
    started = time.monotonic()
    image = database.image(bytes.fromhex(content_sha256))
    if image is None:
        raise InferError(f"Prelabel image no longer exists: content_sha256={content_sha256}")
    content = s3.read_object(str(image["s3_bucket"]), str(image["s3_key"]), settings.max_image_bytes, "MAX_IMAGE_BYTES")
    loaded = time.monotonic()
    image_url, _orientation = image_data_url(content)
    prepared = time.monotonic()
    result = infer_endpoint(configured_prelabel_endpoint(config), InferRequest(
        task=config.task, prompt=config.prompt, image=image_url,
        max_tokens=config.max_tokens, temperature=config.temperature,
    ))
    if result.timings is not None:
        result = result.model_copy(update={"timings": result.timings.model_copy(update={
            "storage_ms": round((loaded - started) * 1000),
            "prepare_ms": result.timings.prepare_ms + round((prepared - loaded) * 1000),
        }), "elapsed_ms": round((time.monotonic() - started) * 1000)})
    logger.info("prelabel.image_inferred", extra={
        "content_sha256": content_sha256, "image_bytes": len(content),
        "storage_ms": round((loaded - started) * 1000),
        "image_prepare_ms": round((prepared - loaded) * 1000),
        "endpoint_ms": result.timings.endpoint_ms if result.timings is not None else None,
        "total_ms": round((time.monotonic() - started) * 1000),
    })
    return result


def save_preview(pool: ConnectionPool, row: PrelabelPreviewRow) -> None:
    with pool.connection() as connection:
        connection.execute("DELETE FROM prelabel_endpoint_previews WHERE created_at < clock_timestamp() - interval '1 hour'")
        connection.execute(
            "INSERT INTO prelabel_endpoint_previews "
            "(preview_id,dataset_id,actor_id,content_sha256,config,result,created_at) VALUES(%s,%s,%s,%s,%s,%s,%s)",
            (row.preview_id, row.dataset_id, row.actor_id, row.content_sha256,
             Jsonb(row.config.model_dump(mode="json")), None, row.created_at),
        )


def claim_preview(pool: ConnectionPool) -> PrelabelPreviewRow | None:
    """The caller holds the worker lock; an existing running row therefore survived a restart."""
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                "UPDATE prelabel_endpoint_previews SET status='running',claimed_at=clock_timestamp() WHERE preview_id=("
                "SELECT preview_id FROM prelabel_endpoint_previews WHERE created_at > clock_timestamp() - interval '1 hour' "
                "AND status IN ('pending','running') "
                "ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *",
            ).fetchone()
    return PrelabelPreviewRow.model_validate(row) if row is not None else None


def finish_preview(pool: ConnectionPool, preview_id: UUID, result: InferResult) -> None:
    with pool.connection() as connection:
        connection.execute("UPDATE prelabel_endpoint_previews SET status='done',result=%s WHERE preview_id=%s",
            (Jsonb(result.model_dump(mode="json")), preview_id))


def fail_preview(pool: ConnectionPool, preview_id: UUID, error: str) -> None:
    with pool.connection() as connection:
        connection.execute("UPDATE prelabel_endpoint_previews SET status='failed',error_msg=%s WHERE preview_id=%s",
            (error, preview_id))


def get_preview(pool: ConnectionPool, preview_id: UUID, dataset_id: UUID, actor_id: UUID) -> PrelabelPreviewRow:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            row = cursor.execute(
                "SELECT * FROM prelabel_endpoint_previews WHERE preview_id=%s AND dataset_id=%s AND actor_id=%s "
                "AND created_at > clock_timestamp() - interval '1 hour'", (preview_id, dataset_id, actor_id),
            ).fetchone()
    if row is None:
        raise ConflictError(f"Prelabel preview is missing, expired or belongs to another user; preview again: preview_id={preview_id}")
    return PrelabelPreviewRow.model_validate(row)


def checked_preview_result(result: InferResult) -> None:
    if result.truncated:
        raise InferError("Prelabel output reached max_tokens; increase the token limit and preview the complete result before starting the dataset")
    if not result.regions and not result.text.strip().startswith(("[", "```json")):
        raise InferError("Prelabel returned no bounding boxes in its HTML; use data-bbox/data-label blocks or a JSON array of label/bbox_2d objects")
