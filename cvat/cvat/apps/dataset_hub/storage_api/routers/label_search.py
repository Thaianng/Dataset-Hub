"""Search category and visible annotation text within one dataset revision."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from storage_api.native_database import NativeDatabaseRoute
from pydantic import BaseModel, ConfigDict, Field
from psycopg import Connection
from psycopg.errors import QueryCanceled, LockNotAvailable
from storage_api.deps import context, require_owner
from storage_api.label_search import SEARCH_SQL, literal_pattern, normalized_text
from storage_api.models import AliasItem
from storage_api.routers.version_diff import member_image, select_index
from storage_api.comparison_builder import working_key
from storage_api.workspace_state import WorkspaceMember

router = APIRouter(route_class=NativeDatabaseRoute)


class LabelSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str | None
    category: str = Field(max_length=200)
    text: str = Field(max_length=500)
    limit: int = Field(ge=1, le=100)
    cursor: UUID | None
    index_key: str | None = Field(max_length=500)


class LabelSearchResponse(BaseModel):
    state: Literal["building", "failed", "ready"]
    error: str | None
    items: list[AliasItem]
    next_cursor: UUID | None
    index_key: str


@router.post("/v1/datasets/{dataset_id}/labels/search", response_model=LabelSearchResponse)
def search_labels(dataset_id: UUID, body: LabelSearchRequest, request: Request) -> LabelSearchResponse:
    try:
        return run_search(dataset_id, body, request)
    except (QueryCanceled, LockNotAvailable) as error:
        raise HTTPException(503, "Tìm nhãn vượt giới hạn tài nguyên/thời gian. Thu hẹp nội dung hoặc thử lại.",
            headers={"Retry-After": "5"}) from error


def run_search(dataset_id: UUID, body: LabelSearchRequest, request: Request) -> LabelSearchResponse:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    category, text = normalized_text(body.category), normalized_text(body.text)
    if not category and len(text) < 3:
        raise HTTPException(422, "Chọn loại nhãn hoặc nhập nội dung tìm kiếm từ 3 ký tự.")
    try:
        index = select_index(storage, dataset_id, body.version, "working")
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    if body.index_key is not None and body.index_key != index.index_key:
        raise HTTPException(409, "Dữ liệu đã thay đổi. Tìm lại từ trang đầu để dùng phiên bản mới.")
    if body.cursor is not None and body.index_key is None:
        raise HTTPException(422, "Phân trang tìm kiếm cần index_key từ kết quả trang đầu.")
    if index.state != "ready":
        return LabelSearchResponse(state="failed" if index.state=="failed" else "building",
            error=index.error, items=[], next_cursor=None, index_key=index.index_key)
    with storage.database.comparison_connection() as connection:
        configure_search(connection)
        state, failure = index_readiness(connection, index.index_key)
        if state != "ready":
            return LabelSearchResponse(state=state, error=failure, items=[], next_cursor=None, index_key=index.index_key)
        # Escaped LIKE implements literal substring matching, including percent/underscore.
        rows = connection.execute(SEARCH_SQL, (index.index_key, body.cursor, body.cursor, category, category,
            text, literal_pattern(text), body.limit+1, index.index_key)).fetchall()
    if body.version is None:
        try:
            current = working_key(storage, dataset_id)[0]
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        if current != index.index_key:
            raise HTTPException(409, "Bản đang làm đã thay đổi trong lúc tìm kiếm. Vui lòng tìm lại.")
    return LabelSearchResponse(state="ready", error=None,
        items=[member_image(storage, WorkspaceMember.model_validate(row[1])) for row in rows[:body.limit]],
        next_cursor=rows[body.limit-1][0] if len(rows)>body.limit else None, index_key=index.index_key)


def configure_search(connection: Connection) -> None:
    connection.execute("SET LOCAL statement_timeout='10s'")
    connection.execute("SET LOCAL lock_timeout='1s'")
    connection.execute("SET LOCAL work_mem='4MB'")
    connection.execute("SET LOCAL max_parallel_workers_per_gather=0")
    slot = next((key for key in (4387912311,4387912312)
        if connection.execute("SELECT pg_try_advisory_xact_lock(%s)", (key,)).fetchone()[0]), None)
    if slot is None:
        raise HTTPException(429, "Đang có nhiều truy vấn. Vui lòng thử lại sau vài giây.", headers={"Retry-After": "5"})


def index_readiness(connection: Connection, index_key: str) -> tuple[Literal["building", "failed", "ready"], str | None]:
    ready, linked, failure = connection.execute("SELECT search_ready,search_linked,search_error FROM comparison_indexes WHERE index_key=%s", (index_key,)).fetchone()
    if failure:
        return "failed", failure
    if not linked:
        connection.execute("UPDATE comparison_indexes SET search_requested=true WHERE index_key=%s", (index_key,))
        return "building", None
    if not ready:
        pending = connection.execute("SELECT j.state,j.error FROM annotation_search_jobs j WHERE j.state<>'ready' "
            "AND EXISTS(SELECT 1 FROM annotation_search_members r WHERE r.index_key=%s AND r.artifact_key=j.artifact_key) "
            "ORDER BY (j.state='failed') DESC LIMIT 1", (index_key,)).fetchone()
        if pending:
            return ('failed' if pending[0]=='failed' else 'building'), pending[1]
        connection.execute("UPDATE comparison_indexes SET search_ready=true WHERE index_key=%s", (index_key,))
    return "ready", None
