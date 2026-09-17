"""Vô hiệu hoá tài khoản chạm 2 hệ thống không chung transaction được.

Hub commit TRƯỚC rồi mới PATCH sang CVAT, nên khi CVAT hỏng, tài khoản phải ở
trạng thái "mất sạch quyền ở Hub, còn chờ khoá ở CVAT" — KHÔNG phải chiều ngược
lại. Test bám vào thứ tự đó: một pool giả ghi lại từng câu SQL cùng thời điểm
commit, và CVAT giả ghi lại lúc nó được gọi.

Test không cần Postgres: các bất biến ở đây (tự xoá, admin cuối, chạy lại phần
CVAT còn thiếu) nằm trong luồng điều khiển Python chứ không nằm trong engine.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest

from storage_api.cvat_client import CVATError
from storage_api.db import auth
from storage_api.errors import ConflictError, NotFoundError

ADMIN = UUID("11111111-1111-1111-1111-111111111111")
TARGET = UUID("22222222-2222-2222-2222-222222222222")


class FakeCursor:
    """Trả kết quả theo thứ tự SELECT mà disable_user phát ra."""

    def __init__(self, events: list[str], rows: list[Any]) -> None:
        self.events = events
        self.rows = rows
        self._last: Any = None

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> FakeCursor:
        statement = " ".join(sql.split())
        if statement.upper().startswith("SELECT"):
            self._last = self.rows.pop(0)
        else:
            self._last = None
            if "UPDATE datasets" in statement:
                self.events.append("transfer-datasets")
            elif "UPDATE workforce_team_drafts" in statement:
                self.events.append("remove-team-annotator")
            elif "DELETE FROM dataset_members" in statement:
                self.events.append("drop-memberships")
            elif "api_key_hash = NULL" in statement:
                # Câu khoá Hub cũng chạm cvat_disabled_at (CASE WHEN cho user
                # chưa link CVAT), nên phân biệt bằng api_key_hash chứ không
                # bằng tên cột — nếu không hai câu UPDATE sẽ khớp lẫn nhau.
                self.events.append("disable-hub")
            elif "cvat_disabled_at = clock_timestamp()" in statement:
                self.events.append("mark-cvat-done")
        return self

    def fetchone(self) -> Any:
        return self._last

    def fetchall(self) -> Any:
        return self._last

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


class FakeConnection:
    def __init__(self, events: list[str], rows: list[Any]) -> None:
        self.events = events
        self.rows = rows

    def cursor(self, row_factory: object = None) -> FakeCursor:
        return FakeCursor(self.events, self.rows)

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> FakeCursor:
        return FakeCursor(self.events, self.rows).execute(sql, params)

    def __enter__(self) -> FakeConnection:
        return self

    def __exit__(self, exc_type: object, *rest: object) -> None:
        # Rời khối `with pool.connection()` là commit — mốc quan trọng nhất của
        # luồng này, nên ghi lại để test khẳng định nó xảy ra TRƯỚC lời gọi CVAT.
        # Thoát vì exception là rollback, không phải commit.
        if exc_type is None:
            self.events.append("commit")


class FakePool:
    def __init__(self, events: list[str], rows: list[Any]) -> None:
        self.events = events
        self.rows = rows

    def connection(self) -> FakeConnection:
        return FakeConnection(self.events, self.rows)


def recipient_row(cvat_user_id: int | None = 900) -> dict[str, Any]:
    return {"cvat_user_id": cvat_user_id}


def target_row(
    *,
    is_admin: bool = False,
    is_annotator: bool = False,
    disabled_at: object = None,
    cvat_disabled_at: object = None,
    cvat_user_id: int | None = 500,
) -> dict[str, Any]:
    return {
        "is_admin": is_admin,
        "is_annotator": is_annotator,
        "disabled_at": disabled_at,
        "cvat_disabled_at": cvat_disabled_at,
        "cvat_user_id": cvat_user_id,
    }


def run(rows: list[Any], cvat: object) -> list[str]:
    events: list[str] = []
    with patch.object(auth, "configured_cvat", return_value=cvat):
        auth.disable_user(FakePool(events, rows), TARGET, ADMIN)
    return events


class RecordingCVAT:
    def __init__(self, events: list[str]) -> None:
        self.events = events
        self.calls: list[tuple[str, str, Any]] = []

    def request(self, method: str, path: str, payload: Any) -> SimpleNamespace:
        self.events.append("cvat")
        self.calls.append((method, path, payload))
        return SimpleNamespace(content=b"{}")


def test_hub_is_committed_before_cvat_is_called() -> None:
    """Nếu CVAT được gọi trong transaction, một lần commit hỏng sẽ để lại CVAT
    đã dọn task trong khi Hub vẫn coi tài khoản hợp lệ."""
    events: list[str] = []
    cvat = RecordingCVAT(events)
    rows = [recipient_row(), target_row()]
    with patch.object(auth, "configured_cvat", return_value=cvat):
        auth.disable_user(FakePool(events, rows), TARGET, ADMIN)

    assert events.index("commit") < events.index("cvat")
    assert events[:5] == [
        "transfer-datasets",
        "drop-memberships",
        "disable-hub",
        "commit",
        "cvat",
    ]
    assert cvat.calls == [
        ("PATCH", "dataset-hub/accounts/500", {"is_active": False, "transfer_to": 900}),
    ]


def test_cvat_failure_leaves_hub_disabled_and_retryable() -> None:
    events: list[str] = []

    class FailingCVAT:
        def request(self, method: str, path: str, payload: Any) -> None:
            events.append("cvat")
            raise CVATError("CVAT unreachable")

    rows = [recipient_row(), target_row()]
    with patch.object(auth, "configured_cvat", return_value=FailingCVAT()):
        with pytest.raises(CVATError):
            auth.disable_user(FakePool(events, rows), TARGET, ADMIN)

    # Hub đã khoá và đã commit trước khi CVAT hỏng: quyền truy cập bị cắt ngay.
    assert "disable-hub" in events
    assert events.index("commit") < events.index("cvat")
    # Chưa đánh dấu xong bên CVAT, nên lần bấm sau còn chạy tiếp được.
    assert "mark-cvat-done" not in events


def test_retry_runs_only_the_missing_cvat_half() -> None:
    """Bấm Xoá lại trên tài khoản dở dang: không đụng lại dataset/thành viên,
    chỉ khoá nốt CVAT."""
    events: list[str] = []
    cvat = RecordingCVAT(events)
    rows = [recipient_row(), target_row(disabled_at="2026-09-11", cvat_disabled_at=None)]
    with patch.object(auth, "configured_cvat", return_value=cvat):
        auth.disable_user(FakePool(events, rows), TARGET, ADMIN)

    assert "transfer-datasets" not in events
    assert "drop-memberships" not in events
    assert "disable-hub" not in events
    assert events.count("cvat") == 1
    assert "mark-cvat-done" in events


def test_fully_disabled_user_is_rejected() -> None:
    rows = [recipient_row(), target_row(disabled_at="2026-09-11", cvat_disabled_at="2026-09-11")]
    with pytest.raises(ConflictError, match="already disabled"):
        run(rows, RecordingCVAT([]))


def test_unlinked_user_needs_no_cvat_call_and_cannot_be_disabled_twice() -> None:
    """Tài khoản chưa link CVAT không có phần việc bên kia. Không đánh dấu xong
    ngay thì lần bấm thứ hai sẽ lọt qua guard và trả 204 im lặng."""
    events: list[str] = []
    cvat = RecordingCVAT(events)
    rows = [recipient_row(), target_row(cvat_user_id=None)]
    with patch.object(auth, "configured_cvat", return_value=cvat):
        auth.disable_user(FakePool(events, rows), TARGET, ADMIN)
    assert "cvat" not in events
    assert "disable-hub" in events

    # Lần hai: cột cvat_disabled_at đã được set cùng lúc disable-hub (CASE
    # WHEN cvat_user_id IS NULL), nên user đếm là đã xong hẳn.
    rows = [
        recipient_row(),
        target_row(cvat_user_id=None, disabled_at="2026-09-11", cvat_disabled_at="2026-09-11"),
    ]
    with pytest.raises(ConflictError, match="already disabled"):
        run(rows, RecordingCVAT([]))


def test_self_transfer_is_rejected() -> None:
    events: list[str] = []
    with patch.object(auth, "configured_cvat", return_value=RecordingCVAT(events)):
        with pytest.raises(ConflictError, match="itself"):
            auth.disable_user(FakePool(events, []), ADMIN, ADMIN)
    assert events == []


def test_recipient_must_be_active_admin_linked_to_cvat() -> None:
    with pytest.raises(ConflictError, match="receiving admin"):
        run([None], RecordingCVAT([]))
    with pytest.raises(ConflictError, match="receiving admin"):
        run([recipient_row(cvat_user_id=None)], RecordingCVAT([]))


def test_missing_user_is_not_found() -> None:
    with pytest.raises(NotFoundError):
        run([recipient_row(), None], RecordingCVAT([]))


def test_last_active_admin_cannot_be_disabled() -> None:
    rows = [recipient_row(), target_row(is_admin=True), {"count": 1}]
    with pytest.raises(ConflictError, match="last active admin"):
        run(rows, RecordingCVAT([]))


def test_sole_annotator_must_be_replaced_before_disabling() -> None:
    events: list[str] = []
    rows = [recipient_row(), target_row(is_annotator=True), [{"slug": "documents"}]]
    with pytest.raises(ConflictError, match="documents.*Nhân sự"):
        run(rows, RecordingCVAT(events))
    assert "disable-hub" not in events
    assert "remove-team-annotator" not in events
    assert "cvat" not in events


def test_annotator_with_replacement_can_be_disabled() -> None:
    events: list[str] = []
    rows = [recipient_row(), target_row(is_annotator=True), []]
    with patch.object(auth, "configured_cvat", return_value=RecordingCVAT(events)):
        auth.disable_user(FakePool(events, rows), TARGET, ADMIN)
    assert "disable-hub" in events
    assert "remove-team-annotator" in events
    assert "cvat" in events


def test_pending_cvat_lockout_skips_sole_annotator_guard() -> None:
    events: list[str] = []
    rows = [recipient_row(), target_row(is_annotator=True, disabled_at="2026-09-11")]
    with patch.object(auth, "configured_cvat", return_value=RecordingCVAT(events)):
        auth.disable_user(FakePool(events, rows), TARGET, ADMIN)
    assert "disable-hub" not in events
    assert "cvat" in events


def test_admin_can_be_disabled_when_another_remains() -> None:
    events: list[str] = []
    cvat = RecordingCVAT(events)
    rows = [recipient_row(), target_row(is_admin=True), {"count": 2}]
    with patch.object(auth, "configured_cvat", return_value=cvat):
        auth.disable_user(FakePool(events, rows), TARGET, ADMIN)
    assert events.index("commit") < events.index("cvat")
