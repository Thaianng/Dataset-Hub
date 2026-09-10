"""Bước duyệt file: nguồn dừng ở 'pending' cho tới khi người dùng bấm bắt đầu.

Ba bất biến được chốt ở đây, vì hỏng cái nào cũng im lặng chứ không nổ:

  1. `excluded_at` phải nằm trong WHERE của claim — thiếu nó thì file người
     dùng đã bỏ vẫn được kéo về, và không có triệu chứng nào ngoài việc
     dataset thừa dữ liệu.
  2. Mẫu số của "nguồn đã xong chưa" phải là số item CÒN LẠI, không phải
     `s.n_items` đọc từ dòng nguồn — so sai thì nguồn kẹt 'ready' vĩnh viễn
     và NiFi poll lại mỗi 30 giây mãi mãi.
  3. Glob của người dùng phải được escape trước khi thành LIKE — không thì
     'train_00001.jpg' biến '_' thành ký tự đại diện và bỏ nhầm file khác.

Không cần PostgreSQL: hai cái đầu đọc chính câu SQL, cái thứ ba là hàm thuần.
"""

from __future__ import annotations

import inspect
import re
from pathlib import Path
from uuid import uuid4

import pytest

from storage_api.app import (
    PUBLIC_PATH_PREFIXES,
    SERVICE_PATH_PREFIXES,
    path_matches_scope,
)
from storage_api import ingest, sources
from storage_api.db import ingest_sources
from storage_api.routers import ingest as routers_ingest
from storage_api.models import (
    IngestSourceCreateRequest,
    IngestSourceItem,
    IngestSourceItemSelectionRequest,
    IngestSourceResponse,
)

SCHEMA = (Path(__file__).resolve().parent.parent / "cvat/cvat/apps/dataset_hub/storage_api" / "schema.sql").read_text()


# ── Hạ tầng giả: ghi lại SQL + tham số, không cần database thật ──────────────
class FakeCursor:
    def __init__(self, log: list[tuple[str, object]]) -> None:
        self.log = log
        self.rowcount = 0

    def execute(self, sql: str, params: object = None) -> "FakeCursor":
        self.log.append((sql, params))
        return self

    def executemany(self, sql: str, seq: object) -> "FakeCursor":
        self.log.append((sql, list(seq)))  # type: ignore[arg-type]
        return self

    def fetchone(self) -> None:
        return None

    def fetchall(self) -> list[object]:
        return []

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


class FakeConnection:
    def __init__(self, log: list[tuple[str, object]]) -> None:
        self.log = log

    def execute(self, sql: str, params: object = None) -> FakeCursor:
        self.log.append((sql, params))
        return FakeCursor(self.log)

    def cursor(self, row_factory: object = None) -> FakeCursor:
        return FakeCursor(self.log)

    def __enter__(self) -> "FakeConnection":
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


class FakePool:
    def __init__(self) -> None:
        self.log: list[tuple[str, object]] = []

    def connection(self) -> FakeConnection:
        return FakeConnection(self.log)


# ── 1. Hàng rào thật nằm trong WHERE của claim ───────────────────────────────
def test_claim_skips_excluded_items() -> None:
    source = inspect.getsource(ingest_sources.claim_source_items)
    assert "i.excluded_at IS NULL" in source, (
        "claim_source_items không lọc item đã bị bỏ — file người dùng loại ở màn "
        "duyệt vẫn sẽ được giao cho NiFi"
    )


def test_claim_only_serves_ready_sources() -> None:
    """'pending' không được giao việc: đó là toàn bộ ý nghĩa của trạng thái chờ
    duyệt. Nếu điều kiện này biến mất, nguồn chạy ngay lúc đăng ký và màn duyệt
    trở thành trang trí."""
    assert "s.status = 'ready'" in inspect.getsource(ingest_sources.claim_source_items)


# ── 2. Mẫu số của "đã xong chưa" ─────────────────────────────────────────────
def test_progress_denominator_ignores_excluded_items() -> None:
    """Đường đếm lại phải so với tổng item CÒN LẠI, không phải n_items cũ —
    bỏ bớt file sẽ khiến nguồn không bao giờ đạt 'done'."""
    source = inspect.getsource(ingest_sources._recompute_source_progress)
    assert "WHERE source_id = %s AND excluded_at IS NULL" in source
    assert 'replace("s.n_items", "sub.total")' in source


def test_both_progress_paths_share_one_status_rule() -> None:
    """Cộng dồn và đếm lại phải dùng CHUNG một mệnh đề CASE. Hai bản sao sẽ
    lệch nhau lúc sửa, và khi đó nghĩa của "nguồn đã xong" phụ thuộc vào việc
    tình cờ đường nào chạy — hỏng im lặng và gần như không debug được."""
    for function in (
        ingest_sources._bump_source_progress,
        ingest_sources._recompute_source_progress,
    ):
        source = inspect.getsource(function)
        assert "_STATUS_CASE.format(" in source, f"{function.__name__} tự viết CASE riêng"
        assert "WHEN" not in source.replace("_STATUS_CASE", ""), (
            f"{function.__name__} còn nhánh CASE viết tay ngoài _STATUS_CASE"
        )


def test_status_rule_pins_pending_and_cancelled_only() -> None:
    """Chỉ HAI trường hợp được giữ nguyên status, và 'failed' KHÔNG nằm trong
    đó. Giữ nguyên mọi 'failed' sẽ làm kẹt một đường phục hồi thật: một .zip
    mà NiFi báo quarantine (file rác trong archive) trước rồi báo landed (ảnh
    thật) sau — cùng item_index vì NiFi giữ nguyên index gốc cho mọi thứ tách
    ra — phải quay lại được 'done'. Đã tái tạo được cả hai chiều."""
    rule = ingest_sources._STATUS_CASE
    assert "WHEN s.status = 'pending' OR s.cancelled_at IS NOT NULL THEN s.status" in rule
    assert "s.status IN ('pending', 'failed')" not in rule


# ── 3. Glob -> LIKE ─────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("glob", "like"),
    [
        ("*.txt", "%.txt"),
        ("train/*", "train/%"),
        ("?.png", "_.png"),
        # Ký tự đại diện của LIKE nằm trong tên file thật phải được escape.
        ("a_b*.jpg", "a\\_b%.jpg"),
        ("100%*", "100\\%%"),
    ],
)
def test_glob_to_like(glob: str, like: str) -> None:
    assert ingest_sources._glob_to_like(glob) == like


def test_glob_matching_uses_escape_clause() -> None:
    """Escape ký tự mà không khai ESCAPE trong SQL thì Postgres coi dấu '\\'
    là ký tự thường và pattern không khớp gì cả."""
    source = inspect.getsource(ingest_sources.set_source_item_selection)
    assert "ESCAPE" in source


# ── Trạng thái lúc tạo nguồn ─────────────────────────────────────────────────
@pytest.mark.parametrize(("auto_start", "expected"), [(True, "ready"), (False, "pending")])
def test_create_source_status_follows_auto_start(auto_start: bool, expected: str) -> None:
    pool = FakePool()
    ingest_sources.create_source(
        pool,  # type: ignore[arg-type]
        uuid4(),
        uuid4(),
        "huggingface",
        "https://huggingface.co/datasets/x/y",
        "link-huggingface",
        "annt",
        [("a.jpg", 10), ("b.jpg", 20)],
        set(),
        auto_start,
    )
    insert = next(params for sql, params in pool.log if "INSERT INTO ingest_sources" in sql)
    assert expected in insert  # type: ignore[operator]


def test_api_create_source_defaults_to_running_immediately() -> None:
    """Public API remains backward-compatible when clients omit auto_start."""
    assert inspect.signature(ingest_sources.create_source).parameters["auto_start"].default is inspect.Parameter.empty
    assert IngestSourceCreateRequest.model_fields["auto_start"].default is True


# ── Sửa lựa chọn chỉ khi nguồn chưa bắt đầu ─────────────────────────────────
def test_selection_update_is_gated_on_pending_inside_the_statement() -> None:
    """Kiểm ở router là 'kiểm rồi mới chạy'; điều kiện phải nằm trong chính câu
    UPDATE để một request bấm 'bắt đầu' song song không lọt qua khe hở đó."""
    source = inspect.getsource(ingest_sources.set_source_item_selection)
    assert "s.status = 'pending'" in source
    assert "UPDATE ingest_source_items" in source


def test_selection_update_recomputes_n_items() -> None:
    """n_items là mẫu số của thanh tiến độ VÀ của điều kiện 'done'. Bỏ file mà
    không cập nhật nó là đúng cái bẫy mà cột excluded_at mở ra."""
    source = inspect.getsource(ingest_sources.set_source_item_selection)
    assert "SET\n                    n_items = (" in source or "n_items = (" in source


def test_selection_requires_exactly_one_selector() -> None:
    pool = FakePool()
    with pytest.raises(ValueError):
        ingest_sources.set_source_item_selection(pool, uuid4(), True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ingest_sources.set_source_item_selection(
            pool,  # type: ignore[arg-type]
            uuid4(),
            True,
            item_indexes=[1],
            match_glob="*.txt",
        )


@pytest.mark.parametrize(
    "payload",
    [
        {"excluded": True},
        {"excluded": True, "item_indexes": [1], "match_glob": "*.txt"},
        {"excluded": True, "item_indexes": []},
    ],
)
def test_selection_request_model_rejects_bad_selectors(payload: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        IngestSourceItemSelectionRequest(**payload)


def test_start_source_refuses_a_fully_excluded_source() -> None:
    """Bỏ hết file rồi bấm bắt đầu phải hỏng ngay, không phải chạy một nguồn
    rỗng để nó kết thúc 'failed' với lý do khó hiểu."""
    source = inspect.getsource(ingest_sources.start_source)
    assert "EXISTS (" in source and "excluded_at IS NULL" in source
    assert "status = 'pending'" in source


# ── Đồng thời: khoá dòng nguồn trước, rồi mới đọc ────────────────────────────
# Đây là một lỗi THẬT đã tái tạo được, không phải phòng xa: 28/30 lượt chạy
# song song "bỏ hết file" × "bấm bắt đầu" để lại một nguồn 'ready' mà
# claim_source_items() không trả về việc nào — tức là không item nào hoàn
# tất, _recompute_source_progress() không bao giờ chạy, và nguồn kẹt 'ready'
# vĩnh viễn trong khi NiFi poll lại mỗi 30 giây.
#
# Nguyên nhân là hành vi READ COMMITTED của PostgreSQL: một UPDATE bị chặn ở
# khoá dòng chỉ đánh giá LẠI mệnh đề WHERE trên phiên bản dòng mới — phần còn
# lại của câu lệnh, kể cả subquery trong SET, vẫn dùng snapshot lấy lúc câu
# lệnh bắt đầu. Tách `SELECT ... FOR UPDATE` ra thành câu riêng khiến câu
# UPDATE bắt đầu SAU khi đã cầm khoá, nên nó lấy snapshot mới.
@pytest.mark.parametrize(
    "function", [ingest_sources.start_source, ingest_sources.set_source_item_selection]
)
def test_source_row_is_locked_before_it_is_read(function: object) -> None:
    source = inspect.getsource(function)  # type: ignore[arg-type]
    assert "FOR UPDATE" in source, (
        f"{function.__name__} đọc/ghi ingest_sources mà không khoá dòng trước — "  # type: ignore[attr-defined]
        "hai giao dịch song song sẽ cùng thấy 'pending'"
    )
    lock_at = source.index("FOR UPDATE")
    statement_at = source.index("UPDATE ingest_source")
    assert lock_at < statement_at, (
        "khoá phải nằm ở câu lệnh RIÊNG trước câu UPDATE, không gộp vào nó: "
        "UPDATE bị chặn chỉ đánh giá lại WHERE, subquery trong SET vẫn đọc "
        "snapshot cũ"
    )


# ── Nguồn nhãn thừa hưởng chính sách duyệt của nguồn ảnh cha ─────────────────
def test_label_source_inherits_the_parent_review_policy() -> None:
    """Người đã duyệt từng file ảnh mà nhãn lại tự chui vào bộ sau lưng họ là
    mâu thuẫn — `commit-label` đoán task/format từ TÊN FILE rồi commit thẳng,
    đoán sai là bộ nhãn sai đã nằm trong dataset. Ngược lại, nguồn ảnh chạy
    không người (CLI, smoke) thì nhãn phải tự về như cũ, vì ở đó không có ai
    để mà chờ."""
    source = inspect.getsource(ingest.maybe_trigger_huggingface_label_source)
    assert "auto_start=not bool(updated_source.get(\"needs_review\"))" in source, (
        "nguồn nhãn pha 2 không đọc needs_review của nguồn cha — nhãn sẽ tự "
        "commit kể cả với bộ mà người dùng đang duyệt từng file"
    )


def test_every_progress_path_returns_needs_review() -> None:
    """maybe_trigger_huggingface_label_source() chỉ nhận đúng dict mà đường
    cập nhật tiến độ RETURNING trả về, và nó tới từ mark_source_item_landed()
    tức là đường CỘNG DỒN. Thiếu cột thì .get() trả None, `not None` là True,
    và MỌI nguồn nhãn lại tự chạy — hỏng hoàn toàn im lặng."""
    assert "needs_review" in ingest_sources._PROGRESS_RETURNING
    # Danh sách cột khai MỘT lần: đường "đã landed từ trước" cũng đọc lại dòng
    # nguồn, và chép tay cột ở đó là cách chắc chắn để hai bên lệch nhau.
    assert ingest_sources._PROGRESS_COLUMNS in ingest_sources._PROGRESS_RETURNING
    assert "_PROGRESS_COLUMNS" in inspect.getsource(ingest_sources.mark_source_item_landed)
    for function in (
        ingest_sources._bump_source_progress,
        ingest_sources._recompute_source_progress,
    ):
        assert "_PROGRESS_RETURNING" in inspect.getsource(function), (
            f"{function.__name__} tự viết RETURNING riêng — cột sẽ lệch nhau"
        )


def test_sources_listing_exposes_needs_review() -> None:
    assert "needs_review" in inspect.getsource(ingest_sources.sources)
    assert "needs_review" in IngestSourceResponse.model_fields


# ── Bỏ hẳn nguồn chưa chạy ───────────────────────────────────────────────────
def test_discard_only_touches_pending_sources() -> None:
    """Xoá HẲN dòng nguồn chỉ an toàn khi nó chưa kéo byte nào: không alias,
    không object S3, không flowfile đang bay. Nguồn đã chạy phải đi qua
    /cancel, vốn giữ lại dòng 'failed' làm dấu vết."""
    source = inspect.getsource(ingest_sources.discard_source)
    assert "status = 'pending'" in source
    assert "DELETE FROM ingest_sources" in source
    assert "FOR UPDATE" in source


def test_discard_relies_on_cascade_for_items() -> None:
    """ingest_source_items có ON DELETE CASCADE — xoá tay thêm lần nữa là thừa,
    và quên hẳn thì để lại item mồ côi."""
    assert "ON DELETE CASCADE" in SCHEMA.split("CREATE TABLE IF NOT EXISTS ingest_source_items")[1][:600]
    assert "DELETE FROM ingest_source_items" not in inspect.getsource(
        ingest_sources.discard_source
    )


def test_schema_declares_needs_review() -> None:
    assert "ADD COLUMN IF NOT EXISTS needs_review BOOLEAN NOT NULL DEFAULT FALSE" in SCHEMA


# ── Bộ đếm cộng dồn: đường nóng không được quét lại cả nguồn ─────────────────
# Đếm lại toàn bộ item sau MỖI item hoàn tất là O(n²) trên một nguồn n item.
# Đo thật trên PostgreSQL: giá mỗi item ở đường cũ tăng theo n (1,6ms ở n=500
# lên 4,0ms ở n=8000) trong khi đường cộng dồn giữ nguyên ~1ms; tổng thời gian
# ghi sổ cho 8000 item là 31,8s so với 9,0s.
@pytest.mark.parametrize(
    "function",
    [
        ingest_sources.mark_source_item_landed,
        ingest_sources.mark_source_item_quarantined,
        ingest_sources.abandon_exhausted_source_items,
    ],
)
def test_hot_path_never_recounts_the_whole_source(function: object) -> None:
    source = inspect.getsource(function)  # type: ignore[arg-type]
    assert "_recompute_source_progress" not in source, (
        f"{function.__name__} đếm lại toàn bộ item của nguồn — đường này chạy "
        "một lần cho MỖI item, nên nó là O(n²) trên cả nguồn"
    )
    assert "_bump_source_progress" in source


def test_only_cancel_still_recounts() -> None:
    """Đường đếm lại chậm chỉ còn đúng một chỗ dùng: cancel_source() xoá thẳng
    dòng nên bộ đếm cộng dồn không còn tin được. Chạy một lần cho mỗi lần huỷ,
    không phải một lần cho mỗi item."""
    assert "_recompute_source_progress" in inspect.getsource(ingest_sources.cancel_source)


def test_landed_delta_accounts_for_clearing_a_quarantine() -> None:
    """mark_source_item_landed() XOÁ dấu quarantine cũ (archive chứa cả file
    rác lẫn ảnh thật dùng chung một item_index), nên delta là (+1, −1) chứ
    không phải (+1, 0). Cộng nhầm thì n_quarantined đếm mãi một item không còn
    bị loại nữa, và bộ đếm trôi khỏi thực tế mà không gì phát hiện được."""
    source = inspect.getsource(ingest_sources.mark_source_item_landed)
    assert "was_quarantined" in source
    assert "-1 if was_quarantined else 0" in source
    # Giá trị CŨ phải đọc trước khi UPDATE ghi đè: RETURNING trả về giá trị mới.
    assert source.index("SELECT quarantined_at IS NOT NULL") < source.index(
        "UPDATE ingest_source_items"
    )


def test_quarantine_delta_comes_from_rowcount() -> None:
    """Hai guard (`quarantined_at IS NULL AND landed_at IS NULL`) có thể chặn
    câu lệnh, nên +1 cứng sẽ đếm cả những lần không ghi được gì. NiFi gọi lại
    là chuyện bình thường, không phải ngoại lệ."""
    source = inspect.getsource(ingest_sources.mark_source_item_quarantined)
    assert "cursor.rowcount" in source


def test_top_reason_is_filled_once_not_per_item() -> None:
    """GROUP BY trên mọi item của nguồn là phần đắt nhất của việc ghi sổ. Nó
    chỉ có nghĩa khi nguồn vừa rơi vào 'failed', tức là đúng một lần trong đời
    một nguồn — trước đây chạy lại sau mỗi item."""
    filler = inspect.getsource(ingest_sources._finish_progress_update)
    assert "status\"] == \"failed\"" in filler and "error_msg\"] is None" in filler
    assert "GROUP BY quarantine_reason" in ingest_sources._FILL_TOP_REASON
    assert "error_msg IS NULL" in ingest_sources._FILL_TOP_REASON


def test_cancel_marks_cancelled_at() -> None:
    """status='failed' một mình KHÔNG phân biệt được "người huỷ" với "chạy
    xong mà không item nào thành công" — và hai chuyện đó cần hai hành vi
    khác nhau ở _STATUS_CASE."""
    source = inspect.getsource(ingest_sources.cancel_source)
    assert "cancelled_at = clock_timestamp()" in source


def test_schema_declares_cancelled_at() -> None:
    assert "ADD COLUMN IF NOT EXISTS cancelled_at TIMESTAMPTZ" in SCHEMA


# ── Suy tên file: thứ quyết định archive có được bung hay không ──────────────
@pytest.mark.parametrize(
    ("locator", "expected"),
    [
        # Đuôi nằm trong PATH, query string là rác cần bỏ (presigned S3).
        ("https://vt.vn/b/raw/a.tar.gz?X-Amz-Algorithm=AWS4", "a.tar.gz"),
        ("https://huggingface.co/datasets/o/r/resolve/main/train/imgs.zip", "imgs.zip"),
        # Đuôi nằm trong QUERY, path là hash trần (CDN kiểu ModelScope).
        (
            "https://cdn-lfs-cn-1.modelscope.cn/prod/lfs-objects/c8/d1/5504a41121411996"
            "?filename=vi.tar.zst&namespace=zenosai&auth_key=1788137871-x",
            "vi.tar.zst",
        ),
        (
            "https://modelscope.cn/api/v1/datasets/z/M/repo"
            "?Revision=master&FilePath=synth40m/table/ar.tar.zst",
            "ar.tar.zst",
        ),
        ("https://ex.org/dl?response-content-disposition=attachment%3B%20filename%3D%22s.zip%22",
         "s.zip"),
        # Không đoán quá tay: query không có đuôi có nghĩa thì giữ basename thật.
        ("https://ex.org/photos/cat.jpg?name=khongphaiten", "cat.jpg"),
        ("https://ex.org/download", "download"),
    ],
)
def test_derive_filename(locator: str, expected: str) -> None:
    assert sources.derive_filename(locator) == expected


def test_nifi_no_longer_derives_the_filename_itself() -> None:
    """Biểu thức cũ `substringBefore('?'):substringAfterLast('/')` xử lý đúng
    "đuôi trong path + query rác" nhưng SAI hẳn chiều ngược lại: CDN để đuôi
    trong query thì cắt query là vứt luôn đuôi. Đã gặp thật với một file
    95,6 GB .tar.zst. Sửa ở Python vì EL không có parser URL, và landing.py
    trong repo này đã ghi rằng ifElse lồng nhau viết sai HAI LẦN mà NiFi im
    lặng in phần sai ra làm literal."""
    flow = Path(__file__).resolve().parent.parent / "cvat/cvat/apps/dataset_hub/dataset_hub_tools" / "nifi_bootstrap" / "pull_sources.py"
    # Bỏ dòng comment trước khi tìm: chính lời giải thích vì sao biểu thức cũ
    # bị bỏ có nhắc lại nó, và đó là thứ đáng giữ chứ không phải thứ đáng bắt.
    code = "\n".join(
        line for line in flow.read_text().splitlines() if not line.lstrip().startswith("#")
    )
    assert "substringBefore('?'):substringAfterLast('/')" not in code
    assert '"filename": "${source.filename}"' in code
    assert '"source.filename": "$.filename"' in code


def test_archive_suffixes_match_nifi_routes() -> None:
    """ARCHIVE_SUFFIXES quyết định derive_filename() có coi một tên là "đã đủ
    dùng" hay không; các nhánh endsWith trong landing.py quyết định archive có
    được bung. Lệch nhau nghĩa là một archive hợp lệ bị commit như 1 ảnh."""
    landing = Path(__file__).resolve().parent.parent / "cvat/cvat/apps/dataset_hub/dataset_hub_tools" / "nifi_bootstrap" / "landing.py"
    routed = set(re.findall(r"endsWith\('(\.[a-z.]+)'\)", landing.read_text()))
    missing = routed - set(sources.ARCHIVE_SUFFIXES)
    assert not missing, f"landing.py bung {missing} nhưng sources.py không biết"


# ── Ngưỡng claim theo kích thước ─────────────────────────────────────────────
def test_stale_claim_interval_scales_with_size() -> None:
    """Ngưỡng cố định 5 phút giả định mọi item tải xong trong 5 phút. Sai với
    file lớn, và hậu quả không phải chậm mà là HỎNG: item bị giao lại trong
    lúc lượt tải đầu vẫn chạy, mỗi 5 phút một luồng mới, tới trần thì bị
    'abandoned_after_5_claims' dù chẳng có gì hỏng. Đã xảy ra thật trên cụm
    dev với một file 95,6 GB: chết sau 25 phút, content_repository của NiFi
    phình 8,6 GB -> 55 GB vì 5 luồng chồng lên nhau."""
    sql = ingest_sources._stale_claim_interval("i")
    assert "i.size_bytes" in sql
    assert "interval '12 hours'" in sql, "thiếu trần -> một item treo giữ chỗ vĩnh viễn"
    assert "coalesce(i.size_bytes, 0)" in sql, (
        "size_bytes NULL (nguồn HTTP directory) phải rơi về ngưỡng cơ bản, "
        "không được đoán là lớn"
    )


def test_both_claim_paths_use_the_same_interval() -> None:
    """claim_source_items() (giao lại) và abandon_exhausted_source_items()
    (bỏ cuộc) phải khớp tuyệt đối — lệch nhau sẽ đánh dấu quarantine một item
    đang được xử lý hợp lệ. Hai chỗ đặt alias khác nhau cho cùng một bảng,
    nên hàm nhận alias thay vì là hằng số chuỗi."""
    assert "_stale_claim_interval('i')" in inspect.getsource(ingest_sources.claim_source_items)
    assert "_stale_claim_interval('target')" in inspect.getsource(
        ingest_sources.abandon_exhausted_source_items
    )


# ── Nguồn ModelScope ─────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        ("https://modelscope.cn/datasets/zenosai/MonkeyDocv2",
         ("zenosai/MonkeyDocv2", "master", "")),
        ("https://modelscope.cn/datasets/zenosai/MonkeyDocv2/tree/master/synth40m/table",
         ("zenosai/MonkeyDocv2", "master", "synth40m/table")),
    ],
)
def test_parse_modelscope_url(uri: str, expected: tuple[str, str, str]) -> None:
    assert sources.parse_modelscope_dataset_url(uri) == expected


def test_modelscope_locator_carries_no_expiring_credential() -> None:
    """Lưu đường dẫn LOGIC rồi sinh URL tải lúc claim — đúng cách kind='s3'
    đang làm bằng presign_get(). Lưu thẳng link CDN (mang auth_key hết hạn)
    thì locator chết dần trong khi nó được dùng lại ở mọi lượt claim."""
    url = sources.modelscope_download_url("zenosai/MonkeyDocv2", "master", "a/b.tar.zst")
    assert "auth_key" not in url
    assert sources.locator_is_signed(url) is False
    assert sources.derive_filename(url) == "b.tar.zst"


# ── Link hết hạn ─────────────────────────────────────────────────────────────
def test_expiry_is_read_from_modelscope_auth_key() -> None:
    when = sources.locator_expiry("https://cdn.x/blob?auth_key=1788137871-abc-0-def")
    assert when is not None and when.year == 2026


def test_signed_url_detected_even_without_a_readable_deadline() -> None:
    """X-Amz-Expires là SỐ GIÂY kể từ lúc ký, không phải mốc — cảnh báo chung
    chung còn hơn nói sai một thời điểm cụ thể."""
    url = "https://vt.vn/b/a.zip?X-Amz-Expires=3600&X-Amz-Signature=abc"
    assert sources.locator_is_signed(url) is True
    assert sources.locator_expiry(url) is None


def test_plain_links_are_not_flagged() -> None:
    assert sources.locator_is_signed(
        "https://huggingface.co/datasets/o/r/resolve/main/a.zip"
    ) is False


def test_review_screen_receives_the_expiry_fields() -> None:
    """Bước duyệt cộng thêm một khoảng chờ NGƯỜI bấm giữa "dán link" và "bắt
    đầu kéo" — với link ký sẵn, khoảng chờ đó ăn thẳng vào tuổi thọ link."""
    assert "is_signed_url" in IngestSourceItem.model_fields
    assert "expires_at" in IngestSourceItem.model_fields
    router_source = inspect.getsource(routers_ingest.list_source_items)
    assert "locator_is_signed" in router_source and "locator_expiry" in router_source


# ── Schema ───────────────────────────────────────────────────────────────────
def test_schema_declares_excluded_at() -> None:
    assert "ADD COLUMN IF NOT EXISTS excluded_at TIMESTAMPTZ" in SCHEMA


def test_pending_is_an_allowed_source_status() -> None:
    assert "CHECK (status IN ('pending', 'listing', 'ready', 'failed', 'done'))" in SCHEMA


# ── Uỷ quyền ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "path",
    [
        "/v1/datasets/{dataset_id}/sources/{source_id}/items",
        "/v1/datasets/{dataset_id}/sources/{source_id}/start",
    ],
)
def test_review_routes_are_not_service_scoped(path: str) -> None:
    """Màn duyệt là hành động của NGƯỜI trên bộ của họ. Lọt vào
    SERVICE_PATH_PREFIXES thì bất kỳ ai cầm service key cũng bỏ/kéo file của
    dataset bất kỳ, và require_owner ở route bị bỏ qua vô điều kiện."""
    assert not path_matches_scope(path, SERVICE_PATH_PREFIXES)
    assert not path_matches_scope(path, PUBLIC_PATH_PREFIXES)


# ── Thử lại lỗi tạm thời của đường file lớn ──────────────────────────────────


def test_worker_catches_transient_before_permanent() -> None:
    """TransientLargeFileError là LỚP CON của LargeFileError, nên `except`
    của nó BẮT BUỘC phải đứng trước. Đảo thứ tự thì nhánh transient không bao
    giờ chạy — Python khớp except đầu tiên đúng kiểu — và mọi lỗi tạm quay lại
    bị quarantine vĩnh viễn, đúng cái bug đang sửa. Không có cảnh báo nào cho
    lỗi này lúc chạy, nên phải chốt bằng test.
    """
    import ast
    import inspect

    from storage_api import large_file_worker

    tree = ast.parse(inspect.getsource(large_file_worker._process))
    order = [
        handler.type.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Try)
        for handler in node.handlers
        if isinstance(handler.type, ast.Name)
    ]
    assert "TransientLargeFileError" in order, "nhánh thử lại đã biến mất"
    assert order.index("TransientLargeFileError") < order.index("LargeFileError")


def test_release_claim_does_not_reset_claim_count() -> None:
    """Trả item về hàng đợi mà reset claim_count sẽ biến việc thử lại thành
    vòng lặp vô hạn: một nguồn hỏng thật quay vòng mãi mà không bao giờ chạm
    trần MAX_CLAIMS_PER_ITEM."""
    import inspect

    from storage_api.db import ingest_sources

    source = inspect.getsource(ingest_sources.release_source_item_claim)
    assert "claim_count" not in source.split('"""')[2], (
        "release_source_item_claim() không được đụng claim_count"
    )


def test_release_claim_only_touches_unresolved_items() -> None:
    """Không được hồi sinh một item đã landed hoặc đã quarantined: làm vậy sẽ
    tải lại một file đã xong, và với file lớn đó là hàng giờ cộng tiền lưu
    trữ."""
    import inspect

    from storage_api.db import ingest_sources

    source = inspect.getsource(ingest_sources.release_source_item_claim)
    assert "landed_at IS NULL" in source
    assert "quarantined_at IS NULL" in source


# ── Pha BUNG tách khỏi pha TẢI ───────────────────────────────────────────────


def test_unpacking_is_a_distinct_item_status() -> None:
    """Bung và tải là HAI pha, và pha bung dài hơn (đo thật: tải 2,5 giờ,
    bung 3 giờ cho 1 triệu ảnh). Gộp chung vào 'fetching' khiến UI nói
    "Đang tải" hàng giờ sau khi tải đã xong — không phân biệt được với treo.
    """
    from storage_api.db import ingest_sources

    sql = ingest_sources.ITEM_STATUS_SQL
    assert "'unpacking'" in sql
    # Phải xét TRƯỚC 'fetching': claimed_at vẫn khác NULL suốt pha bung (nhịp
    # tim ghi vào đó), nên nếu 'fetching' đứng trước thì 'unpacking' không bao
    # giờ tới lượt.
    assert sql.index("'unpacking'") < sql.index("'fetching'")


def test_unpack_progress_counts_images_not_bytes() -> None:
    """Ở pha bung, bytes_downloaded đã đứng im ở 100% — dùng nó sẽ hiện
    "100%" suốt nhiều giờ. Số ảnh là tín hiệu tiến triển duy nhất."""
    import inspect

    from storage_api.db import ingest_sources

    source = inspect.getsource(ingest_sources.record_unpack_progress)
    assert "images_unpacked" in source
    assert "GREATEST" in source, "hai luồng ghi xen kẽ không được kéo lùi con số"
    assert "claimed_at = clock_timestamp()" in source, "thiếu nhịp tim -> item bị coi là chết"


def test_worker_marks_unpack_phase_before_unpacking() -> None:
    """Phải đổi pha TRƯỚC khi bung, không phải sau — nếu sau thì suốt lúc bung
    UI vẫn hiện 'Đang tải'."""
    import ast
    import inspect
    import textwrap

    from storage_api import large_file_worker

    # Xét MÃ THẬT qua AST, không dò chuỗi: chú thích trong hàm cũng nhắc tới
    # unpack_archive_to_dataset(), nên so vị trí text sẽ khớp phải chú thích
    # đứng trước lời gọi thật. Đây là lần thứ tư kiểu test dò-chuỗi gãy vì
    # chú thích trong repo này.
    tree = ast.parse(textwrap.dedent(inspect.getsource(large_file_worker._process)))
    order: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Attribute):
            order.append((node.lineno, node.func.attr))
        elif isinstance(node.func, ast.Name):
            order.append((node.lineno, node.func.id))
    by_name = {name: line for line, name in sorted(order)}
    assert "mark_unpack_started" in by_name, "worker không đổi pha hiển thị"
    assert by_name["mark_unpack_started"] < by_name["unpack_archive_to_dataset"], (
        "đổi pha SAU khi bung -> suốt lúc bung UI vẫn hiện 'Đang tải'"
    )


def test_reclaim_clears_the_unpack_marker() -> None:
    """Giao lại phải XOÁ unpack_started_at.

    Không xoá thì một item bung dở rồi lỗi sẽ hiện "Đang bung" suốt lúc thực
    tế đang TẢI LẠI từ nguồn — sai hẳn về pha, và đúng kiểu nhầm lẫn mà việc
    tách hai pha sinh ra để chữa.

    Áp cho CẢ HAI đường claim: item nhỏ qua NiFi cũng có thể mang dấu này nếu
    trước đó đi đường file lớn.
    """
    import inspect

    from storage_api.db import ingest_sources

    for fn in (ingest_sources.claim_source_items, ingest_sources.claim_large_file_items):
        source = inspect.getsource(fn)
        assert "unpack_started_at = NULL" in source, (
            f"{fn.__name__} không xoá dấu pha bung khi giao lại"
        )
