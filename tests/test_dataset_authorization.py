"""Mọi route chạm vào một dataset phải UỶ QUYỀN, không chỉ kiểm tồn tại.

Middleware chỉ trả lời "request này là ai" (storage_api/app.py::authenticate);
"được đụng bộ nào" là việc của từng route. Test này duyệt mọi route và bắt ba
kiểu lọt lưới: route user-facing không gọi guard nào, route dùng lại kiểu kiểm
"bộ có tồn tại không" đã bị bỏ, và route ngoại lệ bị thêm vào im lặng.
"""

from __future__ import annotations

import ast
import inspect
import textwrap
from typing import Any

import pytest

from storage_api import deps
from storage_api.app import (
    DUAL_AUTH_PATH_PREFIXES,
    PUBLIC_PATH_PREFIXES,
    SERVICE_PATH_PREFIXES,
    path_matches_scope,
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

# Cửa uỷ quyền theo dataset. _require_project/_require_version_owner/
# _require_owner_or_admin đều gọi lại require_owner bên trong — liệt kê ở đây
# để test đọc được ý định ngay tại route, không phải lần theo hai tầng.
GUARDS = (
    "require_owner(",
    "_require_owner_or_admin(",
    "_require_admin(",
    "require_blob_access(",
    "_require_version_owner(",
    "_require_project(",
)

# Route user-facing chạm dataset mà KHÔNG gọi guard nào ở trên. Mỗi cái phải có
# lý do riêng, viết ra đây để cái thứ tư không lọt vào im lặng.
AUTHORIZED_ANOTHER_WAY = {
    "/v1/datasets": "chưa có dataset nào để uỷ quyền — route tự 403 nếu caller là service key",
    "/v1/datasets/{dataset_id}/publish-requests/{request_id}/approve": "chỉ admin, kiểm is_admin ngay trong route",
    "/v1/datasets/{dataset_id}/publish-requests/{request_id}/reject": "chỉ admin, kiểm is_admin ngay trong route",
}


def dataset_routes() -> list[tuple[str, Any]]:
    found: list[tuple[str, Any]] = []
    for router in ROUTERS:
        for route in router.routes:
            endpoint = getattr(route, "endpoint", None)
            if endpoint is None:
                continue
            if "dataset_id" in inspect.getsource(endpoint):
                found.append((route.path, endpoint))
    return sorted(found, key=lambda item: (item[0], item[1].__name__))


def test_every_dataset_route_authorizes() -> None:
    assert dataset_routes(), "không tìm thấy route nào chạm dataset — test hỏng"
    for path, endpoint in dataset_routes():
        source = inspect.getsource(endpoint)
        if any(guard in source for guard in GUARDS):
            continue
        if path_matches_scope(path, SERVICE_PATH_PREFIXES + PUBLIC_PATH_PREFIXES):
            # Caller là NiFi hoặc Label Studio, không đại diện user nào —
            # credential riêng đã được middleware/route tự verify.
            continue
        assert path in AUTHORIZED_ANOTHER_WAY, (
            f"{path} ({endpoint.__name__}) chạm dataset nhưng không uỷ quyền: "
            "gọi require_owner(), hoặc ghi lý do vào AUTHORIZED_ANOTHER_WAY"
        )
        assert "current_user(" in source, f"{path} không đọc danh tính nào để tự kiểm quyền"


@pytest.mark.parametrize("path", sorted(AUTHORIZED_ANOTHER_WAY))
def test_exception_list_has_no_stale_entry(path: str) -> None:
    """Route trong danh sách ngoại lệ mà sau này gọi require_owner thì phải bỏ
    khỏi danh sách — ngoại lệ còn sót lại làm test trên yếu đi mà không ai biết."""
    matching = [endpoint for route_path, endpoint in dataset_routes() if route_path == path]
    assert matching, f"{path} không còn là route chạm dataset — bỏ khỏi danh sách ngoại lệ"
    assert not any(
        guard in inspect.getsource(endpoint) for endpoint in matching for guard in GUARDS
    ), f"{path} giờ đã gọi guard thật — bỏ khỏi danh sách ngoại lệ"


def test_existence_only_check_is_gone() -> None:
    """`require_dataset()` chỉ hỏi "bộ này có tồn tại không". routers/uploads.py
    từng dùng nó, nên BẤT KỲ user nào cũng đổ được byte vào vùng landing dưới
    dataset_id của người khác. Xoá hẳn helper thay vì để lại một lựa chọn yếu
    hơn nằm sẵn cạnh require_owner cho route sau dùng nhầm."""
    assert not hasattr(deps, "require_dataset")
    for path, endpoint in dataset_routes():
        assert "require_dataset(" not in inspect.getsource(endpoint), (
            f"{path} dùng lại kiểu kiểm chỉ-tồn-tại — dùng require_owner(min_role='viewer')"
        )


@pytest.mark.parametrize("path", ["/v1/uploads/direct", "/v1/uploads/presign", "/v1/annotations/presign"])
def test_upload_routes_require_ownership(path: str) -> None:
    """Chốt lại đúng lỗ hổng vừa vá: hai đường đổ byte vào landing (upload trực
    tiếp qua API và presign cho CLI) đều phải kiểm quyền trên dataset đích."""
    endpoints = [endpoint for route_path, endpoint in dataset_routes() if route_path == path]
    assert endpoints, f"{path} không còn tồn tại"
    for endpoint in endpoints:
        assert "require_owner(" in inspect.getsource(endpoint)


def test_direct_upload_is_not_service_scoped() -> None:
    """/v1/uploads/direct CHỈ nhận X-API-Key — khác /v1/*/presign vốn dual-auth
    (CLI dùng API key, smoke dùng service key). Đưa nó vào SERVICE_PATH_PREFIXES
    hay DUAL_AUTH_PATH_PREFIXES đều khiến require_owner cho qua vô điều kiện khi
    caller gửi service key, tức là mất luôn hàng rào vừa dựng."""
    assert not path_matches_scope("/v1/uploads/direct", SERVICE_PATH_PREFIXES)
    assert not path_matches_scope("/v1/uploads/direct", PUBLIC_PATH_PREFIXES)
    assert not path_matches_scope("/v1/uploads/direct", DUAL_AUTH_PATH_PREFIXES)


# ── require_owner trả về row GỌN, không phải cả metadata ─────────────────────
# db/datasets.py::dataset_access chỉ SELECT 6 cột này. Router đọc một cột ngoài
# danh sách sẽ KeyError lúc chạy — test dưới bắt trước ở CI.
ACCESS_ROW_COLUMNS = {"dataset_id", "slug", "status", "owner_id", "deleted_at", "delete_at"}

AUTHORIZERS_RETURNING_A_DATASET_ROW = {"require_owner", "_require_owner_or_admin"}


def dataset_row_field_reads() -> list[tuple[str, str, str]]:
    """(module, hàm, tên cột) cho mọi `row = require_owner(...)` rồi `row["x"]`."""
    reads: list[tuple[str, str, str]] = []
    for router in ROUTERS:
        for route in router.routes:
            endpoint = getattr(route, "endpoint", None)
            if endpoint is None:
                continue
            module = inspect.getmodule(endpoint)
            if module is None:
                continue
            tree = ast.parse(inspect.getsource(module))
            for function in ast.walk(tree):
                if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                bound: set[str] = set()
                for node in ast.walk(function):
                    if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Call):
                        continue
                    called = node.value.func
                    name = called.id if isinstance(called, ast.Name) else getattr(called, "attr", "")
                    if name not in AUTHORIZERS_RETURNING_A_DATASET_ROW:
                        continue
                    bound.update(
                        target.id for target in node.targets if isinstance(target, ast.Name)
                    )
                if not bound:
                    continue
                for node in ast.walk(function):
                    if (
                        isinstance(node, ast.Subscript)
                        and isinstance(node.value, ast.Name)
                        and node.value.id in bound
                        and isinstance(node.slice, ast.Constant)
                        and isinstance(node.slice.value, str)
                    ):
                        reads.append((module.__name__, function.name, node.slice.value))
    return sorted(set(reads))



def sql_literals(function: Any) -> list[str]:
    """Chuỗi SQL trong THÂN hàm, bỏ docstring — docstring của dataset_access()
    nhắc tên `dataset_readiness` để giải thích vì sao tránh nó, đọc cả file thì
    chính lời giải thích làm test đỏ."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
    definition = tree.body[0]
    assert isinstance(definition, ast.FunctionDef)
    body = definition.body[1:] if ast.get_docstring(definition) else definition.body
    literals: list[str] = []
    for statement in body:
        for node in ast.walk(statement):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                literals.append(node.value)
    assert literals, f"{function.__name__} không có literal SQL nào — test hỏng"
    return literals


def test_routers_only_read_columns_the_access_query_returns() -> None:
    reads = dataset_row_field_reads()
    assert reads, "không tìm thấy chỗ nào đọc row của require_owner — test hỏng"
    for module_name, function_name, column in reads:
        assert column in ACCESS_ROW_COLUMNS, (
            f"{module_name}::{function_name} đọc row[{column!r}] từ require_owner, "
            f"nhưng dataset_access() không SELECT cột đó — dùng describe_dataset() "
            "nếu thật sự cần metadata đầy đủ"
        )


def test_authorization_does_not_touch_the_readiness_view() -> None:
    """dataset_readiness quét lại image_aliases/annotation_sets của TOÀN BỘ lake
    mỗi lần đọc (hai CTE của nó bị tham chiếu hai lần nên PostgreSQL không
    inline được). Nó không được nằm trên đường uỷ quyền, vốn chạy ở mọi route —
    kể cả vòng lặp presign/commit của CLI khi nạp hàng trăm nghìn ảnh."""
    from storage_api.db import datasets as db_datasets

    assert "dataset_access(" in inspect.getsource(deps.require_owner)
    assert "database.dataset(" not in inspect.getsource(deps.require_owner)
    for statement in sql_literals(db_datasets.dataset_access):
        assert "dataset_readiness" not in statement
        assert "JOIN" not in statement.upper()
