"""Only guarded manual and accepted-engagement paths may freeze versions.

Ingest must never publish automatically without checkpointing CVAT and holding
the dataset version lock. Engagement publication also requires admin acceptance.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

from storage_api import ingest
from storage_api.routers import versions

ROOT = Path(__file__).resolve().parent.parent / "cvat/cvat/apps/dataset_hub"

# Version metadata and Iceberg writes are restricted to guarded entry points.
MODULES_ALLOWED_TO_FREEZE = {"storage_api/versioning.py", "storage_api/routers/versions.py", "engagement_release.py"}


def modules_calling(function_name: str) -> set[str]:
    found: set[str] = set()
    for path in [*sorted((ROOT / "storage_api").rglob("*.py")), ROOT / "engagement_release.py"]:
        if "__pycache__" in path.parts:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
                if name == function_name:
                    found.add(path.relative_to(ROOT).as_posix())
    return found


def test_only_guarded_entry_points_freeze_versions() -> None:
    callers = modules_calling("freeze_version")
    assert callers, "không tìm thấy chỗ nào gọi freeze_version — test hỏng"
    unexpected = callers - MODULES_ALLOWED_TO_FREEZE
    assert not unexpected, (
        f"Unexpected freeze_version callers: {sorted(unexpected)}. "
        "Use a guarded entry point with dataset locking, checkpointing and prelabel checks."
    )


def test_ingest_no_longer_creates_versions() -> None:
    """Ingest chỉ được ghi ảnh vào kho, không được tự sinh release artifact."""
    assert not hasattr(ingest, "maybe_auto_freeze")
    source = inspect.getsource(ingest)
    assert "freeze_version" not in source
    assert "IcebergConnector" not in source, (
        "ingest.py chỉ nhận iceberg để phục vụ auto-freeze — bỏ auto-freeze thì bỏ luôn"
    )


@pytest.mark.parametrize(
    "guard",
    [
        "try_acquire_dataset_version_lock",
        "active_prelabel_run_for_dataset",
        "checkpoint_cvat",
    ],
)
def test_freeze_route_keeps_every_guard(guard: str) -> None:
    assert guard in inspect.getsource(versions.freeze), (
        f"route freeze mất hàng rào {guard}() — đây là lý do auto-freeze bị bỏ"
    )


def test_engagement_release_keeps_publication_guards() -> None:
    source = (ROOT / "engagement_release.py").read_text(encoding="utf-8")
    for guard in ("try_acquire_dataset_version_lock", "active_prelabel_run_for_dataset", "checkpoint_cvat",
                  "capacity_transaction", "require_complete_review", "assert_checkpoint_current"):
        assert guard in source
