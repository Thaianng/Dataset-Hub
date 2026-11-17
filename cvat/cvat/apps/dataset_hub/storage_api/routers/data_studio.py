"""Bounded SQL results over the existing version-aware annotation index."""

from datetime import date, datetime
from decimal import Decimal
import math
import re
import time
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from storage_api.native_database import NativeDatabaseRoute
from psycopg.errors import DataError, LockNotAvailable, ProgrammingError, QueryCanceled, UndefinedColumn
from pydantic import BaseModel, ConfigDict, Field

from storage_api.comparison_builder import working_key
from storage_api.deps import context, require_owner
from storage_api.models import AliasItem
from storage_api.routers.label_search import configure_search, index_readiness
from storage_api.routers.version_diff import select_index, member_image
from storage_api.workspace_state import WorkspaceMember
from storage_api.studio_sql import SCOPED_DATA, compile_query

router = APIRouter(route_class=NativeDatabaseRoute)
Scalar = str | int | float | bool | None
STUDIO_COLUMNS = ("image", "file_name", "path", "split", "width", "height", "category", "text")


class StudioQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(min_length=1, max_length=10000)
    version: str | None


class StudioResult(BaseModel):
    state: Literal["building", "failed", "ready"]
    error: str | None
    columns: list[str]
    rows: list[list[Scalar]]
    truncated: bool
    elapsed_ms: int
    index_key: str
    images: list[AliasItem]


def scalar(value: object) -> Scalar:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, (date, datetime, Decimal, UUID)):
        return str(value)
    raise ValueError(f"Kiểu kết quả SQL không hỗ trợ: {type(value).__name__}")


def undefined_column_message(message: str) -> str:
    match = re.search(r'column "([^"]+)" does not exist', message)
    column = match.group(1) if match else None
    available = ", ".join(STUDIO_COLUMNS)
    if column:
        return (f'Không có cột "{column}". Nếu "{column}" là loại nhãn, hãy dùng '
                f'WHERE category = \'{column}\'. Các cột hợp lệ: {available}.')
    return f"Không chạy được SQL: {message}. Các cột hợp lệ: {available}."


@router.post("/v1/datasets/{dataset_id}/studio/query", response_model=StudioResult)
def query_dataset(dataset_id: UUID, body: StudioQuery, request: Request) -> StudioResult:
    storage = context(request)
    require_owner(storage, request, dataset_id, min_role="viewer")
    start = time.monotonic()
    try:
        compiled = compile_query(body.sql)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    try:
        index = select_index(storage, dataset_id, body.version, "working")
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    state = "failed" if index.state=="failed" else "building"
    failure = index.error
    try:
        if index.state=="ready":
            with storage.database.comparison_connection() as connection:
                configure_search(connection)
                state, failure = index_readiness(connection, index.index_key)
        if state!="ready":
            return StudioResult(state=state, error=failure, columns=[], rows=[], truncated=False,
                elapsed_ms=round((time.monotonic()-start)*1000), index_key=index.index_key, images=[])
        with storage.database.comparison_connection() as connection:
            connection.execute("SET TRANSACTION READ ONLY")
            configure_search(connection)
            # Percent signs in SQL literals are escaped for psycopg parameter binding.
            with connection.cursor(name="studio_result") as cursor:
                cursor.execute(SCOPED_DATA + " SELECT * FROM (" + compiled.replace('%','%%') + ") studio_result LIMIT 101", (index.index_key,))
                rows: list[list[Scalar]] = []
                size = 0
                while (row := cursor.fetchone()) is not None:
                    if time.monotonic()-start>10:
                        raise HTTPException(503, "Truy vấn vượt giới hạn 10 giây. Hãy thu hẹp điều kiện.")
                    values = [scalar(value) for value in row]
                    size += sum(len(str(value).encode('utf-8')) for value in values)
                    if size>2_000_000:
                        raise HTTPException(413, "Kết quả vượt 2 MB. Chọn ít cột hoặc giảm LIMIT.")
                    rows.append(values)
                columns = [column.name for column in cursor.description]
            image_columns = [number for number, name in enumerate(columns) if name=="image"]
            hashes = list({bytes.fromhex(row[number]) for row in rows[:100] for number in image_columns
                if isinstance(row[number], str) and re.fullmatch(r"[0-9a-f]{64}", row[number])})
            members = connection.execute("SELECT DISTINCT ON(image_hash) member FROM comparison_members "
                "WHERE index_key=%s AND image_hash=ANY(%s)", (index.index_key, hashes)).fetchall() if hashes else []
    except (QueryCanceled, LockNotAvailable) as error:
        raise HTTPException(503, "Truy vấn vượt giới hạn 10 giây hoặc đang chờ khóa. Hãy thu hẹp điều kiện.") from error
    except UndefinedColumn as error:
        message = error.diag.message_primary or "column does not exist"
        raise HTTPException(422, undefined_column_message(message)) from error
    except (ProgrammingError, DataError) as error:
        raise HTTPException(422, f"Không chạy được SQL: {error.diag.message_primary}") from error
    if body.version is None:
        try:
            current = working_key(storage, dataset_id)[0]
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        if current!=index.index_key:
            raise HTTPException(409, "Bản đang làm đã thay đổi. Chạy lại truy vấn để lấy dữ liệu mới.")
    return StudioResult(state="ready", error=None, columns=columns, rows=rows[:100], truncated=len(rows)>100,
        elapsed_ms=round((time.monotonic()-start)*1000), index_key=index.index_key,
        images=[member_image(storage, WorkspaceMember.model_validate(row[0])) for row in members])
