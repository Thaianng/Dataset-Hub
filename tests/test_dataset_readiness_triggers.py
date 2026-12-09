"""`dataset_readiness` là BẢNG cập nhật bằng trigger, không còn là view.

Đổi từ view sang bảng mua được tốc độ (trang chủ: 7,5 giây và thường xuyên
500 -> 0,2 ms) nhưng bán đi một bảo đảm: view thì KHÔNG THỂ nói dối, còn bảng
chỉ đúng chừng nào mọi đường ghi chạm tới đầu vào của nó đều có trigger bắn
theo. Cái mất đó không tự phát hiện được — readiness sai không làm test nào đỏ,
không làm request nào lỗi, nó chỉ âm thầm hiển thị sai trên trang chủ.

Test này canh đúng chỗ đó: MỌI bảng làm readiness đổi phải có trigger, và mọi
cột readiness đọc phải nằm trong danh sách đã biết. Ai thêm một bảng nguồn mới
(hoặc đổi tên cột) mà quên trigger sẽ thấy test này đỏ ngay, thay vì phát hiện
qua một con số sai trên UI vài tuần sau.

Suite này không có Postgres thật (xem conftest.py — toàn bộ là unit test), nên
đây là kiểm tra TĨNH trên schema.sql: nó không chạy được trigger, nhưng bắt
được đúng kiểu lỗi mà con người hay mắc — quên khai báo.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SCHEMA = (Path(__file__).resolve().parent.parent / "cvat/cvat/apps/dataset_hub/storage_api" / "schema.sql").read_text(
    encoding="utf-8"
)

# Bảng nào làm readiness đổi, và vì sao. Thêm dòng vào đây khi có nguồn mới —
# đó chính là lúc phải nhớ viết trigger.
READINESS_SOURCES = {
    "image_aliases": "n_assets, modalities (alias active của bộ)",
    "annotation_sets": "n_annotation_sets, formats, tập set 'active'",
    "annotation_set_assets": "n_labeled_assets (ảnh được set phủ)",
    "dataset_versions": "n_frozen_versions",
    "blobs": "blobs.status='active' quyết định alias có được tính không",
    "datasets": "dataset mới phải có ngay một dòng readiness rỗng",
}


def trigger_statements() -> list[str]:
    """Gồm CẢ TÊN trigger, không chỉ phần thân.

    Bản đầu của hàm này bắt đầu capture SAU tên (`CREATE TRIGGER \\w+\\s+(...)`),
    nên test statement-level lọc theo "readiness" không thấy trigger nào —
    tên là chỗ DUY NHẤT chứa chữ đó. Kiểm bằng mutation: đổi một trigger sang
    FOR EACH ROW mà test vẫn xanh. Giữ tên trong chuỗi trả về để bộ lọc đó
    thật sự lọc được cái gì.
    """
    return re.findall(
        r"CREATE TRIGGER\s+(\w+\s+.*?)EXECUTE FUNCTION",
        SCHEMA,
        flags=re.DOTALL | re.IGNORECASE,
    )


@pytest.mark.parametrize("table", sorted(READINESS_SOURCES))
def test_every_readiness_source_table_has_a_trigger(table: str) -> None:
    """Không có trigger = readiness đóng băng ở giá trị cũ khi bảng này đổi."""
    assert any(
        re.search(rf"\bON\s+{table}\b", statement, flags=re.IGNORECASE)
        for statement in trigger_statements()
    ), (
        f"{table} làm dataset_readiness đổi ({READINESS_SOURCES[table]}) "
        "nhưng không có CREATE TRIGGER nào trên nó — readiness sẽ lệch âm thầm"
    )


def test_readiness_triggers_are_statement_level() -> None:
    """FOR EACH ROW trên đường ingest = một triệu lần recompute cho một lần nạp.

    db/ingest_batches.py::_write_batch_rows ghi image_aliases bằng executemany
    theo lô, và một lần bung archive lớn nạp cả triệu alias. Trigger row-level
    biến việc đó thành nhiều giờ. Statement-level chạy một lần cho mỗi câu.
    """
    checked = 0
    for statement in trigger_statements():
        if "readiness" not in statement.lower():
            continue
        if statement.startswith("dataset_readiness_pending_flush"):
            # One row per (transaction, dataset), written by the statement-level triggers below: row-level here
            # means one recompute per touched dataset at COMMIT, never one per label row.
            continue
        checked += 1
        assert re.search(r"FOR EACH STATEMENT", statement, flags=re.IGNORECASE), (
            f"trigger readiness phải là FOR EACH STATEMENT, gặp: {statement.strip()[:120]!r}"
        )
    # Không có dòng này thì một bộ lọc hỏng biến test thành vòng lặp rỗng
    # luôn xanh — đúng cái bẫy đã sập một lần ở bản đầu.
    assert checked >= len(READINESS_SOURCES), (
        f"chỉ soi được {checked} trigger readiness — bộ lọc hỏng, test không kiểm gì"
    )


def test_derived_readiness_columns_are_generated() -> None:
    """readiness/size_bucket/n_unlabeled là HÀM của bốn con số đếm được.

    Để chúng là cột thường nghĩa là trigger phải nhớ ghi đúng cả bảy cột mỗi
    lần; GENERATED ALWAYS khiến việc ghi sai trở thành bất khả thi thay vì chỉ
    là "đừng quên".
    """
    table = SCHEMA[SCHEMA.index("CREATE TABLE IF NOT EXISTS dataset_readiness") :]
    table = table[: table.index("\n);")]
    for column in ("n_unlabeled_assets", "size_bucket", "readiness"):
        pattern = rf"{column}\s+\w+(\[\])?\s+GENERATED ALWAYS AS"
        assert re.search(pattern, table), (
            f"{column} phải là GENERATED ALWAYS AS — nếu là cột thường, "
            "trigger có thể ghi lệch với các con số đếm mà không ai biết"
        )


def test_recompute_runs_without_parallel_workers() -> None:
    """Parallel worker dùng /dev/shm, container postgres mặc định chỉ có 64 MB.

    Chính hàm recompute trên dataset 1 triệu ảnh làm tràn nó ("could not resize
    shared memory segment ... No space left on device"), và vì schema.sql chạy
    trong MỘT transaction, backfill chết vì lỗi đó rollback toàn bộ migration —
    triệu chứng y hệt như chưa từng sửa gì. Đã xảy ra thật một lần.
    """
    body = SCHEMA[SCHEMA.index("FUNCTION dataset_readiness_recompute") :]
    body = body[: body.index("$$;")]
    assert "SET max_parallel_workers_per_gather = 0" in body, (
        "dataset_readiness_recompute phải tự ghim tuần tự, không phụ thuộc "
        "vào việc caller có nhớ SET hay không"
    )


def test_readiness_table_creation_is_idempotent() -> None:
    """schema.sql chạy lại mỗi lần container khởi động.

    `DROP VIEW IF EXISTS` KHÔNG đủ: "IF EXISTS" bỏ qua object không tồn tại,
    nhưng object tồn tại với KIỂU KHÁC vẫn nổ WrongObjectType — schema chạy
    được đúng một lần rồi chết ở mọi lần khởi động sau. Đã xảy ra thật.
    """
    assert "DROP VIEW IF EXISTS dataset_readiness" not in SCHEMA, (
        "DROP VIEW IF EXISTS nổ WrongObjectType khi dataset_readiness đã là "
        "bảng — phải kiểm relkind='v' trước khi DROP"
    )
    assert re.search(r"relname = 'dataset_readiness' AND relkind = 'v'", SCHEMA), (
        "phải DROP VIEW có điều kiện theo relkind để schema.sql chạy lại được"
    )


def test_label_triggers_defer_recompute_to_commit() -> None:
    """A label commit wrote four statements, each recomputing a 30k-image dataset (3-7 s) in the same transaction.

    The label tables must only mark the dataset, and the mark must be flushed by a deferred constraint trigger, so
    readiness is still exact when the transaction commits.
    """
    for kind in ("insert", "update", "delete"):
        statement = next(item for item in trigger_statements() if item.startswith(f"annotation_sets_readiness_{kind}"))
        assert "defer" in SCHEMA[SCHEMA.index(statement):].split("EXECUTE FUNCTION", 1)[1].split("(", 1)[0], statement
    body = SCHEMA[SCHEMA.index("FUNCTION annotation_set_assets_readiness_touch") :]
    assert "dataset_readiness_defer(" in body[: body.index("$$;")]
    flush = SCHEMA[SCHEMA.index("CREATE CONSTRAINT TRIGGER dataset_readiness_pending_flush") :]
    assert re.match(r"CREATE CONSTRAINT TRIGGER dataset_readiness_pending_flush\s+AFTER INSERT ON dataset_readiness_pending"
                    r"\s+DEFERRABLE INITIALLY DEFERRED", flush), flush[:200]
