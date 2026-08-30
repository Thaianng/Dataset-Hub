"""Nguồn gốc dữ liệu (`created_by`) phải đến từ API key, không từ body.

Ba tầng kiểm tra khác nhau, không trùng nhau:
- `actor_name`/`stamp_creator` làm đúng việc của chúng;
- MỌI route HTTP nhận một body có `created_by` đều thật sự gọi `stamp_creator`
  — đây mới là test giữ cho quy tắc không bị quên khi thêm route mới;
- ngoại lệ duy nhất (route chỉ NiFi gọi được) được liệt kê tường minh ở đây
  chứ không im lặng lọt lưới.
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from typing import Any, cast
from uuid import uuid4

import pytest
from fastapi import HTTPException, Request
from pydantic import BaseModel

from storage_api.app import PUBLIC_PATH_PREFIXES, SERVICE_PATH_PREFIXES, path_matches_scope
from storage_api.auth import CurrentUser
from storage_api.deps import actor_name, stamp_creator
from storage_api.models import (
    AnnotationCommitRequest,
    FreezeVersionRequest,
    IngestSourceCreateRequest,
    PdfSplitRequest,
    PrelabelRunCreateRequest,
    RestoreVersionRequest,
)
from storage_api.routers import (
    admin,
    annotations,
    assets,
    datasets,
    ingest,
    labelstudio_bridge,
    pii_scan,
    prelabel,
    uploads,
    versions,
)

ROUTERS = (
    admin.router,
    annotations.router,
    assets.router,
    datasets.router,
    ingest.router,
    labelstudio_bridge.router,
    pii_scan.router,
    prelabel.router,
    uploads.router,
    versions.router,
)


def fake_request(user: CurrentUser | None) -> Request:
    """deps.current_user() chỉ đọc request.state.current_user — không cần dựng
    một Request thật (đòi ASGI scope đầy đủ) để kiểm đúng nhánh đó."""
    return cast(Request, SimpleNamespace(state=SimpleNamespace(current_user=user)))


ALICE = CurrentUser(user_id=uuid4(), display_name="alice", is_admin=False)


def freeze_body() -> FreezeVersionRequest:
    return FreezeVersionRequest(
        dataset_name="ds",
        dataset_version="v1.0.0",
        dataset_id=uuid4(),
        created_by="client-tu-khai",
        selector={"dataset_id": str(uuid4())},
    )


def restore_body() -> RestoreVersionRequest:
    return RestoreVersionRequest(dataset_version="v1.0.0-restored", created_by="client-tu-khai")


def annotation_body() -> AnnotationCommitRequest:
    return AnnotationCommitRequest(
        annotation_set_id=uuid4(),
        dataset_id=uuid4(),
        task="object-detection",
        annotation_format="coco",
        media_type="application/json",
        source_system="browser-upload",
        original_name="labels.json",
        landing_key="raw/landing/dt=2026-08-29/src=x/abc.json",
        created_by="client-tu-khai",
        assets=[],
    )


def source_body() -> IngestSourceCreateRequest:
    return IngestSourceCreateRequest(
        kind="huggingface",
        uri="hf://datasets/x/y",
        source_system="link-huggingface",
        created_by="client-tu-khai",
    )


def prelabel_body() -> PrelabelRunCreateRequest:
    return PrelabelRunCreateRequest(created_by="client-tu-khai")


def pdf_body() -> PdfSplitRequest:
    return PdfSplitRequest(
        dataset_id=uuid4(),
        source_system="browser-upload",
        landing_key="raw/landing/dt=2026-08-29/src=x/abc.pdf",
        created_by="client-tu-khai",
    )


BODIES = (freeze_body, restore_body, annotation_body, source_body, prelabel_body, pdf_body)


@pytest.mark.parametrize("build", BODIES, ids=lambda build: build.__name__)
def test_stamp_creator_overrides_client_value(build: Any) -> None:
    body = build()
    assert body.created_by == "client-tu-khai"
    stamped = stamp_creator(fake_request(ALICE), body)
    assert stamped.created_by == "alice"
    assert type(stamped) is type(body)
    # Model frozen: body gốc không bị sửa tại chỗ, route phải dùng giá trị trả về.
    assert body.created_by == "client-tu-khai"


@pytest.mark.parametrize("build", BODIES, ids=lambda build: build.__name__)
def test_stamp_creator_changes_nothing_else(build: Any) -> None:
    body = build()
    stamped = stamp_creator(fake_request(ALICE), body)
    assert body.model_dump(exclude={"created_by"}) == stamped.model_dump(exclude={"created_by"})


def test_actor_name_reads_the_authenticated_user() -> None:
    assert actor_name(fake_request(ALICE)) == "alice"


def test_actor_name_rejects_service_credentials() -> None:
    """X-Service-Key không đại diện cho ai — ghi một cái tên mặc định vào dữ
    liệu còn tệ hơn là từ chối, vì vết truy xuất trông như thật mà không phải."""
    with pytest.raises(HTTPException) as error:
        actor_name(fake_request(None))
    assert error.value.status_code == 403


def body_models(endpoint: Any) -> list[type[BaseModel]]:
    models: list[type[BaseModel]] = []
    for parameter in inspect.signature(endpoint).parameters.values():
        annotation = parameter.annotation
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            models.append(annotation)
    return models


def routes_taking_a_creator() -> list[tuple[str, Any]]:
    found: list[tuple[str, Any]] = []
    for router in ROUTERS:
        for route in router.routes:
            endpoint = getattr(route, "endpoint", None)
            if endpoint is None:
                continue
            if any("created_by" in model.model_fields for model in body_models(endpoint)):
                found.append((route.path, endpoint))
    return sorted(found, key=lambda item: (item[0], item[1].__name__))


# Chỉ NiFi gọi được (SERVICE_PATH_PREFIXES) nên không có user nào để đóng dấu:
# created_by của chúng lấy từ ingest_sources.created_by, tức là user đã đăng ký
# nguồn — chính giá trị đã được đóng dấu ở POST /v1/datasets/{id}/sources.
SERVICE_ONLY_CREATOR_ROUTES = {
    "/v1/ingest/sources/{source_id}/items/{item_index}/commit-label",
    "/v1/ingest/sources/{source_id}/items/{item_index}/commit-parquet",
}


def test_every_creator_route_is_classified() -> None:
    """Route mới nhận created_by mà quên đóng dấu sẽ làm test này đỏ."""
    assert routes_taking_a_creator(), "không tìm thấy route nào nhận created_by — test hỏng"
    for path, endpoint in routes_taking_a_creator():
        source = inspect.getsource(endpoint)
        stamped = "stamp_creator(" in source
        if path in SERVICE_ONLY_CREATOR_ROUTES:
            assert not stamped, f"{path} chỉ service gọi được, đóng dấu ở đây sẽ luôn 403"
            assert path_matches_scope(path, SERVICE_PATH_PREFIXES), (
                f"{path} nằm trong danh sách ngoại lệ nhưng không còn là route service"
            )
            continue
        assert stamped, f"{path} nhận created_by từ body mà không gọi stamp_creator()"
        assert not path_matches_scope(path, SERVICE_PATH_PREFIXES + PUBLIC_PATH_PREFIXES), (
            f"{path} vừa đóng dấu vừa cho phép caller không phải user — luôn 403"
        )
