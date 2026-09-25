"""Nguồn ingest xa (NiFi kéo về)."""

from typing import Any
from uuid import UUID

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

# Trần số lần một item được giao lại cho NiFi trước khi coi là bỏ cuộc. Vượt
# trần nghĩa là NiFi nhận việc nhiều lần mà chưa lần nào báo kết quả — không
# đoán được vì sao (đó chính là lý do cần trần: nguyên nhân đã biết thì đã
# được báo bằng /quarantined rồi). 5 lần × ngưỡng stale bên dưới là dư cho
# mọi lần restart hợp lệ, đủ ngắn để một nguồn hỏng không kẹt 'ready' cả
# ngày.
MAX_CLAIMS_PER_ITEM = 5

# Worker chờ tối đa bao lâu cho lock khi lấy việc. Ngắn có chủ đích: hết hạn
# chỉ mất một lượt poll (thử lại sau POLL_IDLE_SECONDS), còn khoá vòng với một
# ALTER TABLE đang chạy thì có thể giết cả tiến trình khởi động.
CLAIM_LOCK_TIMEOUT_MS = 3000

# Ranh giới giữa hai đường ingest. Trên ngưỡng này, item KHÔNG được giao cho
# NiFi mà do large_file_worker trong chính process storage_api xử lý.
#
# 5 GB không phải con số tuỳ ý: đó đúng là giới hạn của một lần PUT S3, tức
# ranh giới mà "tải rồi đẩy nguyên khối" ngừng khả thi về mặt giao thức. Trên
# mức đó bắt buộc phải multipart, và một khi đã multipart thì streaming +
# tải song song là thứ đi kèm tự nhiên.
#
# Vì sao phải TÁCH đường chứ không nới NiFi: mô hình FlowFile của NiFi là
# "một processor nhận TRỌN một FlowFile rồi mới bàn giao", nên byte phải nằm
# đủ trên đĩa container trước khi bước sau chạy. Đo thật trên cụm dev: một
# file 89 GB nằm nguyên trong content_repository suốt lượt tải, chưa một byte
# nào lên S3, rồi bung archive lại cộng thêm phần giải nén lên trên.
LARGE_FILE_THRESHOLD_BYTES = 5 * 1024 * 1024 * 1024

# Sau bao lâu thì một item đã claim mà chưa báo kết quả được coi là "không
# còn ai giữ". Trích thành hằng số vì DÙNG Ở HAI CHỖ phải khớp nhau tuyệt
# đối: claim_source_items() (giao lại) và abandon_exhausted_source_items()
# (bỏ cuộc). Lệch nhau sẽ khiến một item đang được xử lý hợp lệ bị đánh dấu
# quarantine giữa chừng.
#
# Ngưỡng theo KÍCH THƯỚC, không phải theo kind. Một hằng số 5 phút giả định
# mọi item tải xong trong 5 phút — giả định đó sai hẳn với file lớn, và hậu
# quả không phải là chậm mà là hỏng: item bị giao lại TRONG LÚC lượt tải đầu
# vẫn đang chạy, mỗi 5 phút một luồng mới, tới trần MAX_CLAIMS_PER_ITEM thì
# bị đánh dấu 'abandoned_after_5_claims' dù chẳng có gì hỏng.
#
# Đã xảy ra thật trên cụm này, một file 95,6 GB từ CDN ModelScope:
#
#   01:03:12  claim 1   (tải ~2 MB/s, cần ~8 giờ)
#   01:23:13  claim 5
#   01:28:14  abandoned_after_5_claims  -> nguồn 'failed', 0 ảnh
#
# và content_repository của NiFi phình 8,6 GB -> 55 GB vì 5 luồng tải chồng
# lên nhau cùng một file.
#
# Công thức: 5 phút cơ bản + 1 phút cho mỗi 10 MB, trần 12 giờ.
# 10 MB/phút ~ 170 KB/s là một sàn RẤT thấp cho một mạng đang hoạt động, cố ý
# vậy: đoán thấp thì cùng lắm giữ item lâu hơn cần thiết (chậm phát hiện một
# lượt tải chết thật), còn đoán cao thì quay lại đúng bug ở trên. Trần 12 giờ
# để một item treo vĩnh viễn vẫn có đường thoát.
#
# size_bytes NULL (nguồn HTTP directory không báo kích thước) rơi về 5 phút
# như cũ — không biết thì không được phép đoán là lớn.
#
# 'huggingface-parquet' giữ sàn 45 phút riêng: file có thể nhỏ mà xử lý lâu
# (tách hàng nghìn ảnh khỏi một parquet), tức là kích thước không nói lên
# thời gian ở đó.
#
# Là HÀM chứ không phải hằng số vì hai chỗ dùng đặt alias khác nhau cho
# ingest_source_items ('i' và 'target'). Hằng số chuỗi sẽ chỉ chạy được ở một
# chỗ, và cách sửa dễ nhất lúc đó là chép ra thành hai bản — đúng thứ mà lời
# giải thích ở trên nói là không được phép.
def _stale_claim_interval(item_alias: str) -> str:
    return f"""
        GREATEST(
            CASE WHEN s.kind = 'huggingface-parquet'
                 THEN interval '45 minutes'
                 ELSE interval '5 minutes'
            END,
            LEAST(
                interval '12 hours',
                interval '5 minutes'
                    + (coalesce({item_alias}.size_bytes, 0) / 10485760.0)
                      * interval '1 minute'
            )
        )
    """


def create_source(
    pool: ConnectionPool,
    source_id: UUID,
    dataset_id: UUID,
    kind: str,
    uri: str,
    source_system: str,
    created_by: str,
    items: list[tuple[str, int | None]],
    archive_indexes: set[int],
    auto_start: bool,
) -> None:
    """auto_start=False dựng nguồn ở trạng thái 'pending': danh sách item đã
    ghi đủ nhưng claim_source_items() KHÔNG giao việc nào cho NiFi cho tới khi
    start_source() chạy. Đó là chỗ chèn màn duyệt file — người dùng xem danh
    sách, bỏ bớt, rồi mới bấm bắt đầu.

    Mặc định True để mọi caller cũ giữ nguyên hành vi: CLI, smoke test, và
    PHA 2 tự đăng ký nguồn nhãn Hugging Face (ingest.py::
    maybe_trigger_huggingface_label_source) đều không có ai ngồi bấm nút.
    """
    with pool.connection() as connection:
        inserted = connection.execute(
            """
            INSERT INTO ingest_sources (
                source_id, dataset_id, kind, uri, source_system,
                status, n_items, created_by, needs_review
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (source_id) DO NOTHING
            """,
            (
                source_id,
                dataset_id,
                kind,
                uri,
                source_system,
                "ready" if auto_start else "pending",
                len(items),
                created_by,
                not auto_start,
            ),
        )
        if inserted.rowcount == 0:
            return
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO ingest_source_items (
                    source_id, item_index, locator, size_bytes, is_archive
                ) VALUES (%s, %s, %s, %s, %s)
                """,
                [
                    (source_id, index, locator, size, index in archive_indexes)
                    for index, (locator, size) in enumerate(items)
                ],
            )


# ── Màn duyệt file: nguồn 'pending' -> người bỏ bớt -> 'ready' ───────────────
# Ba hàm dưới đây là toàn bộ phần sổ sách của bước duyệt. Chúng KHÔNG đụng tới
# NiFi: NiFi chỉ hỏi claim_source_items(), nên "bỏ file này" và "chưa được
# phép bắt đầu" đều chỉ là hai điều kiện trong WHERE của hàm đó.

ITEM_STATUS_SQL = """
    CASE
        WHEN i.excluded_at IS NOT NULL THEN 'excluded'
        WHEN i.quarantined_at IS NOT NULL THEN 'quarantined'
        WHEN i.landed_at IS NOT NULL THEN 'landed'
        -- 'unpacking' TRƯỚC 'fetching': với archive file lớn, hai pha nối
        -- tiếp nhau và pha bung dài hơn nhiều (đo thật: tải 2,5 giờ, bung
        -- 3 giờ cho 1 triệu ảnh). Gộp cả hai vào 'fetching' khiến UI nói
        -- "Đang tải" suốt lúc đang bung — không phân biệt được với treo.
        WHEN i.unpack_started_at IS NOT NULL THEN 'unpacking'
        WHEN i.claimed_at IS NOT NULL THEN 'fetching'
        ELSE 'waiting'
    END
"""

# Lọc server-side, không phải lọc trên trang đang hiển thị: một nguồn có thể
# tới 100k item (MAX_ITEMS_PER_SOURCE) nên client không bao giờ giữ đủ danh
# sách để tự lọc.
ITEM_FILTERS: dict[str, str] = {
    "all": "TRUE",
    "selected": "i.excluded_at IS NULL",
    "excluded": "i.excluded_at IS NOT NULL",
    "quarantined": "i.quarantined_at IS NOT NULL",
}


def _glob_to_like(pattern: str) -> str:
    """Glob của người dùng ('*.txt', 'train/*') -> pattern LIKE của Postgres.

    Escape '%'/'_'/'\\' trong phần chữ TRƯỚC khi đổi '*'/'?', nếu không một
    locator chứa dấu '_' (rất phổ biến: 'train_00001.jpg') sẽ biến thành ký
    tự đại diện và bỏ nhầm file khác. Dùng LIKE ... ESCAPE '\\' ở nơi gọi.

    So khớp trên `locator` — với kind='s3' đó là key trong bucket, với
    http/huggingface là URL đầy đủ. Nên '*.txt' chạy đúng ở cả hai (khớp
    đuôi), còn 'train/*' chỉ có nghĩa với dạng có đường dẫn.
    """
    out: list[str] = []
    for char in pattern:
        if char == "*":
            out.append("%")
        elif char == "?":
            out.append("_")
        elif char in ("%", "_", "\\"):
            out.append("\\" + char)
        else:
            out.append(char)
    return "".join(out)


def source_items(
    pool: ConnectionPool,
    source_id: UUID,
    limit: int,
    offset: int,
    only: str = "all",
) -> dict[str, Any]:
    """Một trang item của nguồn + tổng số theo từng trạng thái.

    Dữ liệu này đã nằm sẵn trong DB từ lúc đăng ký nguồn (expand_source()
    liệt kê đồng bộ ngay tại đó), nên màn duyệt không phải quét lại nguồn
    ngoài lần nào — đó là lý do bước duyệt rẻ.
    """
    condition = ITEM_FILTERS[only]
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            counts = cursor.execute(
                """
                SELECT
                    count(*) AS n_total,
                    count(*) FILTER (WHERE excluded_at IS NULL) AS n_selected,
                    count(*) FILTER (
                        WHERE excluded_at IS NULL AND is_archive
                    ) AS n_selected_archives,
                    count(*) FILTER (WHERE excluded_at IS NOT NULL) AS n_excluded,
                    count(*) FILTER (WHERE landed_at IS NOT NULL) AS n_landed,
                    count(*) FILTER (WHERE quarantined_at IS NOT NULL) AS n_quarantined,
                    coalesce(sum(size_bytes) FILTER (WHERE excluded_at IS NULL), 0)
                        AS selected_bytes
                FROM ingest_source_items WHERE source_id = %s
                """,
                (source_id,),
            ).fetchone()
            rows = cursor.execute(
                f"""
                SELECT i.item_index, i.locator, i.size_bytes, i.is_archive,
                       i.quarantine_reason,
                       i.bytes_downloaded, i.images_unpacked,
                       {ITEM_STATUS_SQL} AS status
                FROM ingest_source_items i
                WHERE i.source_id = %s AND {condition}
                ORDER BY i.item_index
                LIMIT %s OFFSET %s
                """,
                (source_id, limit, offset),
            ).fetchall()
    return {**(counts or {}), "items": rows}


def set_source_item_selection(
    pool: ConnectionPool,
    source_id: UUID,
    excluded: bool,
    item_indexes: list[int] | None = None,
    match_glob: str | None = None,
) -> int:
    """Bỏ (excluded=True) hoặc chọn lại (False) item, theo danh sách index
    hoặc theo glob. Trả về số dòng thực sự đổi trạng thái.

    `s.status = 'pending'` nằm TRONG câu UPDATE chứ không chỉ được kiểm ở
    router: hai request song song (hoặc một người bấm "bắt đầu" trong lúc
    người khác còn đang bỏ chọn) không được phép bỏ một item mà NiFi có thể
    đã claim rồi — kiểm ở tầng trên là kiểm rồi mới chạy, còn đây là kiểm
    và chạy trong cùng một câu lệnh. `SELECT ... FOR UPDATE` ngay trước đó
    biến "cùng một câu lệnh" thành thật: nếu không, hai giao dịch đọc cùng
    một snapshot và cả hai đều thấy 'pending'.

    `excluded_at IS NULL <> %s` chặn đếm nhầm: bỏ lại một file đã bỏ rồi
    không phải là một thay đổi, và UI dựa vào con số này để báo lại cho
    người dùng.
    """
    if (item_indexes is None) == (match_glob is None):
        raise ValueError("cần đúng một trong hai: item_indexes hoặc match_glob")
    if item_indexes is not None:
        selector, parameter = "i.item_index = ANY(%s)", item_indexes
    else:
        selector, parameter = "i.locator LIKE %s ESCAPE '\\'", _glob_to_like(match_glob or "")
    with pool.connection() as connection:
        with connection.cursor() as cursor:
            # Khoá dòng nguồn TRƯỚC khi đọc trạng thái của nó: start_source()
            # cũng UPDATE đúng dòng này, và không có khoá thì hai giao dịch
            # chạy trên cùng một snapshot READ COMMITTED — cả hai cùng thấy
            # 'pending', một bên bỏ file trong khi bên kia đã cho chạy. Có
            # khoá thì thứ tự là thật: bên chạy sau đọc lại trạng thái bên
            # trước vừa ghi, và mệnh đề s.status = 'pending' bên dưới tự loại
            # nó (n_changed = 0) thay vì sửa một nguồn đã khởi động.
            cursor.execute(
                "SELECT 1 FROM ingest_sources WHERE source_id = %s FOR UPDATE",
                (source_id,),
            )
            cursor.execute(
                f"""
                UPDATE ingest_source_items i
                SET excluded_at = CASE WHEN %s THEN clock_timestamp() ELSE NULL END
                FROM ingest_sources s
                WHERE s.source_id = i.source_id
                  AND s.status = 'pending'
                  AND i.source_id = %s
                  AND (i.excluded_at IS NULL) <> %s
                  AND {selector}
                """,
                (excluded, source_id, not excluded, parameter),
            )
            changed = cursor.rowcount
            # n_items = số file SẼ kéo, không phải số file nguồn có. Thanh
            # tiến độ và điều kiện "xong" của _recompute_source_progress đều
            # đọc con số này.
            cursor.execute(
                """
                UPDATE ingest_sources SET
                    n_items = (
                        SELECT count(*) FROM ingest_source_items
                        WHERE source_id = %s AND excluded_at IS NULL
                    ),
                    updated_at = clock_timestamp()
                WHERE source_id = %s
                """,
                (source_id, source_id),
            )
    return changed


def discard_source(pool: ConnectionPool, source_id: UUID) -> bool:
    """Xoá HẲN một nguồn chưa từng chạy. True nếu xoá được.

    Khác cancel_source() ở chỗ nó xoá cả dòng `ingest_sources`, không để lại
    một dòng 'failed'. Được phép làm vậy vì `status='pending'` bảo đảm nguồn
    này chưa kéo về một byte nào: không có alias, không có object trên S3,
    không có flowfile nào đang bay — nên không có gì để ghi sổ. Một nguồn ĐÃ
    chạy thì ngược lại: nó đã đụng vào dữ liệu thật, và /cancel giữ lại dòng
    'failed' làm dấu vết.

    Vì sao cần: người dùng quay lại bước trước trong wizard rồi dán link
    khác sẽ để lại nguồn cũ nằm 'pending' vĩnh viễn — không ai kéo, không ai
    dọn, và nó đếm vào huy hiệu "đang chờ duyệt" mãi mãi.

    `status = 'pending'` nằm trong chính câu DELETE (không chỉ kiểm ở router)
    vì lý do y hệt set_source_item_selection: giữa lúc kiểm và lúc xoá, một
    request khác có thể đã cho nguồn chạy.
    """
    with pool.connection() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT 1 FROM ingest_sources WHERE source_id = %s FOR UPDATE",
                (source_id,),
            )
            # ingest_source_items có ON DELETE CASCADE nên xoá dòng cha là đủ.
            cursor.execute(
                "DELETE FROM ingest_sources WHERE source_id = %s AND status = 'pending'",
                (source_id,),
            )
            return cursor.rowcount > 0


def start_source(pool: ConnectionPool, source_id: UUID) -> dict[str, Any] | None:
    """'pending' -> 'ready': từ lượt poll kế tiếp (≤30 giây) NiFi bắt đầu
    nhận việc. Trả None nếu nguồn không ở 'pending' hoặc không còn item nào
    được chọn — cả hai đều là "không có gì để bắt đầu", router phân biệt
    bằng cách đọc lại dòng nguồn.

    Một chiều, không có đường về 'pending': item đã giao cho NiFi thì không
    rút lại được (flowfile đang bay không nghe ai), nên "dừng" là việc của
    cancel_source().

    `SELECT ... FOR UPDATE` TRƯỚC câu UPDATE, không gộp làm một: dưới READ
    COMMITTED, một UPDATE bị chặn ở khoá dòng chỉ đánh giá LẠI mệnh đề WHERE
    trên phiên bản dòng mới — phần còn lại của câu lệnh, KỂ CẢ subquery trong
    SET, vẫn dùng snapshot lấy lúc câu lệnh bắt đầu. Gộp làm một câu thì
    `n_items` và `EXISTS(... excluded_at IS NULL)` đọc dữ liệu CŨ, trước lượt
    bỏ file vừa commit xong ở giao dịch kia. Hậu quả tệ nhất: bỏ hết file rồi
    có người bấm bắt đầu cùng lúc -> EXISTS thấy dữ liệu cũ nên cho chạy một
    nguồn rỗng, NiFi không claim được gì, không item nào hoàn tất nên
    _recompute_source_progress() không bao giờ chạy và nguồn kẹt 'ready' vĩnh
    viễn. Tách đôi thì câu UPDATE bắt đầu SAU khi đã cầm khoá, nên nó lấy
    snapshot mới và nhìn thấy đúng hiện tại. Có test tái tạo: 25 lượt chạy
    song song bỏ-file/bấm-bắt-đầu.
    """
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                "SELECT 1 FROM ingest_sources WHERE source_id = %s FOR UPDATE",
                (source_id,),
            )
            return cursor.execute(
                """
                UPDATE ingest_sources SET
                    status = 'ready',
                    n_items = (
                        SELECT count(*) FROM ingest_source_items
                        WHERE source_id = %s AND excluded_at IS NULL
                    ),
                    updated_at = clock_timestamp()
                WHERE source_id = %s
                  AND status = 'pending'
                  AND EXISTS (
                      SELECT 1 FROM ingest_source_items
                      WHERE source_id = %s AND excluded_at IS NULL
                  )
                  AND NOT EXISTS (
                      SELECT 1
                      FROM ingest_source_items selected
                      WHERE selected.source_id = %s
                        AND selected.excluded_at IS NULL
                        AND selected.is_archive
                      GROUP BY selected.source_id
                      HAVING count(*) <> 1 OR count(*) < (
                          SELECT count(*)
                          FROM ingest_source_items all_selected
                          WHERE all_selected.source_id = %s
                            AND all_selected.excluded_at IS NULL
                      )
                  )
                RETURNING source_id, dataset_id, kind, uri, source_system, status, created_by
                """,
                (source_id, source_id, source_id, source_id, source_id),
            ).fetchone()


def claim_source_items(pool: ConnectionPool, limit: int) -> list[dict[str, Any]]:
    """Lấy việc cho NiFi. `claimed_at IS NULL` + FOR UPDATE SKIP LOCKED nên
    hai node NiFi cùng poll không bao giờ kéo trùng một object.

    Item claimed quá lâu mà chưa landed/quarantined cũng được coi là "chưa
    có ai giữ" và cho claim lại — bắt trường hợp flowfile bị mất giữa chừng
    trong NiFi (vd storage-api restart đúng lúc InvokeHTTP đang gọi
    commit-parquet, xác nhận bằng test thật: 3/13 item của một nguồn
    huggingface-parquet bị "biến mất" khỏi mọi processor sau một lần restart
    container, kẹt vĩnh viễn ở claimed_at not null vì trước đây không có
    đường quay lại).

    Ngưỡng khác nhau theo kind: 'huggingface-parquet' land NGUYÊN một file
    có thể hàng trăm MB, tách hàng nghìn ảnh — một lần xử lý hợp lệ có thể
    mất nhiều phút, ngưỡng ngắn sẽ khiến nó bị coi là "mất" và claim lại
    trong khi vẫn đang chạy thật (gây double-processing: tốn công chứ không
    hỏng dữ liệu nhờ run_batch() idempotent theo batch_id, NHƯNG
    commit_parquet_source() tự sinh annotation_set_id ngẫu nhiên mỗi lần
    nên hai lần chạy song song có thể tạo hai annotation set trùng nội dung
    — không an toàn để timeout ngắn). Các kind còn lại là 1 file nhỏ/lần,
    vài phút là đủ dư.

    JOIN datasets (không LEFT JOIN): dataset bị xoá giữa chừng ingest để lại
    item còn "chưa resolve" trong ingest_source_items (delete_dataset xoá
    hẳn dòng ingest_sources, nhưng flowfile NiFi đang bay không biết điều
    đó và sẽ không bao giờ gọi landed/quarantined cho item đó). Không có
    JOIN này, những item mồ côi ấy đủ điều kiện "quá 5 phút chưa resolve"
    và bị claim lại MỖI 5 PHÚT vĩnh viễn — xác nhận bằng sự cố thật: dataset
    khác bị xoá giữa lúc NiFi đang tải, quarantine-detection (processor
    "Check dataset still exists") chạy nhưng chậm vì mọi processor
    concurrency=1, nên các lượt claim lại chồng lên nhau chiếm hết slot xử
    lý và làm nghẽn dataset khác đang chạy song song. Vì JOIN này đã lọc
    theo dataset_id thật, không cần sửa gì thêm ở delete_dataset.

    `claim_count < MAX_CLAIMS_PER_ITEM` là trần của chính cơ chế claim lại ở
    trên: giao lại là đúng, giao lại VÔ HẠN thì không. Item chạm trần không
    còn được chọn ở đây nữa — abandon_exhausted_source_items() dọn nó sang
    quarantine để nguồn thoát khỏi 'ready'.

    `size_bytes < LARGE_FILE_THRESHOLD_BYTES` tách item lớn ra khỏi NiFi hoàn
    toàn — chúng do large_file_worker xử lý. `coalesce(…, 0)` để item không
    biết kích thước (nguồn HTTP directory) vẫn về NiFi: không biết thì không
    được phép đoán là lớn, vì đường file lớn cần biết kích thước mới lập được
    kế hoạch multipart.

    `excluded_at IS NULL` là toàn bộ phần thực thi của màn duyệt file: người
    dùng bỏ file nào thì file đó không bao giờ được giao cho NiFi. Đặt hàng
    rào ở ĐÂY chứ không ở NiFi vì NiFi chỉ biết hỏi "có việc gì không" —
    mọi chính sách chọn file nằm trong đúng mệnh đề WHERE này."""
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                f"""
                WITH claimed AS (
                    SELECT i.source_id, i.item_index
                    FROM ingest_source_items i
                    JOIN ingest_sources s ON s.source_id = i.source_id
                    JOIN datasets d ON d.dataset_id = s.dataset_id
                    WHERE s.status = 'ready'
                      AND i.excluded_at IS NULL
                      AND i.landed_at IS NULL AND i.quarantined_at IS NULL
                      AND NOT i.is_archive
                      AND coalesce(i.size_bytes, 0) < %s
                      AND i.claim_count < %s
                      AND (
                          i.claimed_at IS NULL
                          OR i.claimed_at < clock_timestamp() - ({_stale_claim_interval('i')})
                      )
                    ORDER BY i.source_id, i.item_index
                    LIMIT %s
                    FOR UPDATE OF i SKIP LOCKED
                )
                UPDATE ingest_source_items target
                SET claimed_at = clock_timestamp(),
                    claim_count = target.claim_count + 1,
                    -- XOÁ dấu pha bung khi giao lại. Không xoá thì một item
                    -- bung dở rồi lỗi sẽ hiện "Đang bung" suốt lúc thực tế
                    -- đang TẢI LẠI từ nguồn — sai hẳn về pha, và đúng kiểu
                    -- nhầm lẫn mà việc tách hai pha sinh ra để chữa.
                    unpack_started_at = NULL
                FROM claimed, ingest_sources s
                WHERE target.source_id = claimed.source_id
                  AND target.item_index = claimed.item_index
                  AND s.source_id = target.source_id
                RETURNING target.source_id, target.item_index, target.locator,
                          s.kind,
                          CASE WHEN s.kind = 's3'
                               THEN split_part(substring(s.uri from 6), '/', 1)
                               END AS bucket,
                          s.dataset_id, s.source_system, s.created_by
                """,
                (LARGE_FILE_THRESHOLD_BYTES, MAX_CLAIMS_PER_ITEM, limit),
            ).fetchall()


# Cột trả về cho mọi đường cập nhật tiến độ. `needs_review` có mặt vì
# ingest.py::maybe_trigger_huggingface_label_source đọc nó để nguồn NHÃN pha 2
# thừa hưởng chính sách duyệt của nguồn ảnh cha; `error_msg` để biết đã điền
# lý do chưa mà không phải đọc lại dòng lần nữa.
_PROGRESS_COLUMNS = """source_id, dataset_id, kind, uri, source_system, status,
                        created_by, needs_review, error_msg"""
_PROGRESS_RETURNING = f"RETURNING {_PROGRESS_COLUMNS}"

# Nguồn đã xong chưa, và xong theo kiểu nào. Dùng chung cho cả đường cộng dồn
# lẫn đường đếm lại để hai bên không bao giờ bất đồng về nghĩa của "xong".
#
#   'pending'          — chưa bắt đầu, mọi con số đều 0; để 'landed = 0' quyết
#                        định sẽ đọc nhầm thành 'failed'.
#   cancelled_at       — người đã huỷ; nguồn bị huỷ chỉ còn dòng đã resolved
#                        nên phép so luôn đúng và sẽ lật ngược nó thành 'done'.
#   còn lại            — so tổng đã resolved với n_items. Chú ý KHÔNG giữ
#                        nguyên 'failed' ngoài hai trường hợp trên: một .zip
#                        báo quarantine trước rồi landed sau (cùng item_index)
#                        phải quay lại được 'done'.
_STATUS_CASE = """
    CASE
        WHEN s.status = 'pending' OR s.cancelled_at IS NOT NULL THEN s.status
        WHEN {landed} + {quarantined} < s.n_items THEN s.status
        WHEN {landed} = 0 THEN 'failed'
        ELSE 'done'
    END
"""

# Lý do phổ biến nhất, hiện lên UI để người dùng khỏi phải mở từng item (vd cả
# archive đều "corrupt:UnidentifiedImageError").
#
# Chạy ĐÚNG MỘT LẦN trong đời một nguồn — lúc nó vừa chuyển sang 'failed' và
# error_msg còn trống. Đây là phần đắt nhất của toàn bộ việc ghi sổ (GROUP BY
# trên mọi item của nguồn), và trước đây nó chạy lại sau MỖI item hoàn tất.
_FILL_TOP_REASON = """
    UPDATE ingest_sources SET error_msg = (
        SELECT quarantine_reason
        FROM ingest_source_items
        WHERE source_id = %s AND quarantine_reason IS NOT NULL AND excluded_at IS NULL
        GROUP BY quarantine_reason
        ORDER BY count(*) DESC
        LIMIT 1
    )
    WHERE source_id = %s AND status = 'failed' AND error_msg IS NULL
"""


def _finish_progress_update(cursor, source_id: UUID, row: dict[str, Any] | None):
    """Điền error_msg nếu nguồn vừa rơi vào 'failed' mà chưa có lý do."""
    if row is not None and row["status"] == "failed" and row["error_msg"] is None:
        cursor.execute(_FILL_TOP_REASON, (source_id, source_id))
    return row


def _bump_source_progress(
    cursor, source_id: UUID, landed_delta: int, quarantined_delta: int
) -> dict[str, Any] | None:
    """Cộng dồn tiến độ của nguồn theo đúng số item VỪA đổi trạng thái.

    Thay cho việc đếm lại toàn bộ item sau mỗi item hoàn tất. Đường cũ là
    O(n²) trên một nguồn n item — mỗi lần báo kết quả quét lại cả n dòng, và
    một nguồn 100k file phải trả giá đó 100k lần. Đường này là một UPDATE
    một dòng, không phụ thuộc n.

    `landed_delta`/`quarantined_delta` PHẢI tới từ kết quả thật của câu UPDATE
    trên ingest_source_items, không phải giả định +1: mọi đường ghi đều có
    guard (`landed_at IS NULL`...) nên gọi lại lần hai không đổi gì, và
    mark_source_item_landed() còn XOÁ một quarantine cũ — trường hợp đó là
    (+1 landed, −1 quarantined) chứ không phải (+1, 0). Cộng nhầm thì bộ đếm
    trôi khỏi thực tế mà không có gì phát hiện được.

    Bộ đếm chỉ trôi được nếu có ai đó sửa ingest_source_items ngoài các đường
    này; đường DUY NHẤT như vậy là cancel_source() (xoá thẳng dòng), và nó
    gọi _recompute_source_progress() để đếm lại đầy đủ.
    """
    row = cursor.execute(
        f"""
        UPDATE ingest_sources s
        SET n_fetched = s.n_fetched + %s,
            n_quarantined = s.n_quarantined + %s,
            status = {_STATUS_CASE.format(
                landed="(s.n_fetched + %s)", quarantined="(s.n_quarantined + %s)"
            )},
            updated_at = clock_timestamp()
        WHERE s.source_id = %s
        {_PROGRESS_RETURNING}
        """,
        (landed_delta, quarantined_delta, landed_delta, quarantined_delta,
         landed_delta, source_id),
    ).fetchone()
    return _finish_progress_update(cursor, source_id, row)


# Chỉ MỘT process được chạy vòng lặp file lớn. Nhiều uvicorn worker cùng poll
# thì cùng một item vẫn chỉ về tay một bên nhờ FOR UPDATE SKIP LOCKED, nhưng
# mỗi process lại mở thêm `workers` kết nối tới nguồn ngoài — và đo thật cho
# thấy CDN bóp băng thông theo từng kết nối, nên nhân đôi kết nối là tự làm
# chậm chính mình. Cùng khuôn với pii_scan/prelabel worker.
LARGE_FILE_WORKER_LOCK_KEY = "dataset-hub:large-file-worker"


def try_acquire_large_file_worker_lock(pool: ConnectionPool) -> Any | None:
    connection = pool.getconn()
    row = connection.execute(
        "SELECT pg_try_advisory_lock(hashtext(%s))", (LARGE_FILE_WORKER_LOCK_KEY,)
    ).fetchone()
    connection.commit()
    if row and row[0]:
        return connection
    pool.putconn(connection)
    return None


def release_large_file_worker_lock(pool: ConnectionPool, connection: Any) -> None:
    connection.execute(
        "SELECT pg_advisory_unlock(hashtext(%s))", (LARGE_FILE_WORKER_LOCK_KEY,)
    )
    connection.commit()
    pool.putconn(connection)


def claim_large_file_items(pool: ConnectionPool, limit: int) -> list[dict[str, Any]]:
    """Lấy việc cho large_file_worker — GƯƠNG của claim_source_items(), chỉ
    đảo đúng một điều kiện: `size_bytes >= LARGE_FILE_THRESHOLD_BYTES`.

    Hai vế của phép đảo đó phải phủ kín nhau, không chồng và không hở: chồng
    nghĩa là NiFi và worker cùng tải một file, hở nghĩa là item nằm im mãi mà
    không ai nhận. Có test chốt điều này.

    Dùng lại y nguyên FOR UPDATE SKIP LOCKED, claim_count và ngưỡng stale —
    một item lớn chết giữa chừng vẫn phải được giao lại và vẫn phải có trần,
    y hệt item nhỏ.

    KHÔNG reset bytes_downloaded về 0 khi giao lại. Trước đây có reset, vì giả
    định "giao lại = tải lại từ đầu". Giả định đó đã SAI kể từ khi
    download_to_s3() biết nối lại: các phần đã upload vẫn nằm phía S3 và lượt
    sau dùng tiếp chúng. Reset khiến UI tụt về 0% trong khi thực tế đã xong
    một phần đáng kể — đã thấy thật: 5,2 GB (81/1088 phần) được giữ nguyên
    nhưng thanh tiến độ báo 0%.

    Con số này tự đúng lại ngay sau phần đầu tiên của lượt mới, vì
    download_to_s3() tính done_bytes gồm cả phần cũ.
    """
    with pool.connection() as connection:
        # NHƯỜNG cho ALTER TABLE. Truy vấn này JOIN ingest_sources + datasets
        # và giữ lock trên cả hai; một schema.sql chạy song song (deploy có
        # đổi schema, hoặc process uvicorn thứ hai vào open()) cần
        # AccessExclusiveLock trên ingest_sources -> khoá vòng, và Postgres
        # giết MỘT trong hai bên tuỳ lúc.
        #
        # Đã đo bằng script tái tạo đúng vòng đời thật: không có dòng này thì
        # open() chết 1/5 lần. Rào wait_for_schema() ở đầu worker KHÔNG cứu
        # được, vì nó chỉ chặn lúc khởi động còn worker thì poll mãi mãi — một
        # ALTER TABLE đến sau vẫn đụng.
        #
        # lock_timeout ở ĐÂY hiệu quả trong khi ở open() thì không, vì bên này
        # là bên NHƯỜNG: nó bỏ cuộc trước khi kịp thành khoá vòng. Worker mất
        # một lượt poll (10 giây sau thử lại, đã có except Exception + backoff
        # bọc sẵn), còn migration đi tiếp — đúng thứ tự ưu tiên, vì một lượt
        # poll trễ là vô hại còn startup chết là mất cả service.
        connection.execute(f"SET LOCAL lock_timeout = '{CLAIM_LOCK_TIMEOUT_MS}ms'")
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                f"""
                WITH claimed AS (
                    SELECT i.source_id, i.item_index
                    FROM ingest_source_items i
                    JOIN ingest_sources s ON s.source_id = i.source_id
                    JOIN datasets d ON d.dataset_id = s.dataset_id
                    WHERE s.status = 'ready'
                      AND i.excluded_at IS NULL
                      AND i.landed_at IS NULL AND i.quarantined_at IS NULL
                      AND (i.is_archive OR coalesce(i.size_bytes, 0) >= %s)
                      AND i.claim_count < %s
                      AND (
                          i.claimed_at IS NULL
                          OR i.claimed_at < clock_timestamp() - ({_stale_claim_interval('i')})
                      )
                    ORDER BY i.source_id, i.item_index
                    LIMIT %s
                    FOR UPDATE OF i SKIP LOCKED
                )
                UPDATE ingest_source_items target
                SET claimed_at = clock_timestamp(),
                    claim_count = target.claim_count + 1,
                    -- XOÁ dấu pha bung khi giao lại. Không xoá thì một item
                    -- bung dở rồi lỗi sẽ hiện "Đang bung" suốt lúc thực tế
                    -- đang TẢI LẠI từ nguồn — sai hẳn về pha, và đúng kiểu
                    -- nhầm lẫn mà việc tách hai pha sinh ra để chữa.
                    unpack_started_at = NULL
                FROM claimed, ingest_sources s
                WHERE target.source_id = claimed.source_id
                  AND target.item_index = claimed.item_index
                  AND s.source_id = target.source_id
                RETURNING target.source_id, target.item_index, target.locator,
                          target.size_bytes, target.created_at, target.is_archive,
                          s.kind,
                          CASE WHEN s.kind = 's3'
                               THEN split_part(substring(s.uri from 6), '/', 1)
                               END AS bucket,
                          s.dataset_id,
                          s.source_system, s.created_by
                """,
                (LARGE_FILE_THRESHOLD_BYTES, MAX_CLAIMS_PER_ITEM, limit),
            ).fetchall()


def record_large_file_progress(
    pool: ConnectionPool, source_id: UUID, item_index: int, bytes_done: int
) -> None:
    """Ghi tiến độ VÀ làm mới claimed_at trong cùng một câu lệnh.

    Làm mới claimed_at là phần quan trọng hơn: ngưỡng stale tính theo kích
    thước có trần 12 giờ, nhưng một file rất lớn trên đường mạng chậm vẫn có
    thể vượt trần đó và bị giao lại trong lúc đang chạy — đúng bug đã gặp
    thật với ngưỡng 5 phút. Nhịp tim mỗi phần multipart khiến "đã quá hạn"
    có nghĩa là "thật sự không còn tiến triển", chứ không phải "chưa xong".

    KẸP TRẦN theo size_bytes: cột này đi thẳng ra thanh tiến độ trên UI, và
    một con số > 100% ở đó là nói dối người dùng theo cách rất dễ thấy.

    Đã xảy ra thật: 118 GB trên một file 68 GB (173%). Nguyên nhân là hai
    luồng tải cùng ghi vào một dòng — item được giao lại trong khi luồng cũ
    CHƯA chết hẳn, mỗi luồng giữ done_bytes riêng của nó. Ở đây không thể
    biết luồng nào đúng, nhưng biết chắc tổng không bao giờ vượt kích thước
    file, nên kẹp trần là điều đúng đắn duy nhất làm được tại chỗ này.

    GREATEST(...) giữ số LỚN HƠN: hai luồng ghi xen kẽ thì luồng chậm hơn
    không được kéo lùi thanh tiến độ về sau.
    """
    with pool.connection() as connection:
        connection.execute(
            """
            UPDATE ingest_source_items
            SET bytes_downloaded = LEAST(
                    GREATEST(bytes_downloaded, %s),
                    coalesce(size_bytes, %s)
                ),
                claimed_at = clock_timestamp()
            WHERE source_id = %s AND item_index = %s
            """,
            (bytes_done, bytes_done, source_id, item_index),
        )


def mark_unpack_started(pool: ConnectionPool, source_id: UUID, item_index: int) -> None:
    """Đánh dấu item chuyển từ pha TẢI sang pha BUNG.

    Đây là thứ đổi nhãn hiển thị: không có nó, item nằm ở 'fetching' suốt cả
    hai pha và UI nói "Đang tải" trong nhiều giờ sau khi tải đã xong — không
    phân biệt được với treo.
    """
    with pool.connection() as connection:
        connection.execute(
            """
            UPDATE ingest_source_items
            SET unpack_started_at = clock_timestamp(), claimed_at = clock_timestamp()
            WHERE source_id = %s AND item_index = %s
            """,
            (source_id, item_index),
        )


def record_unpack_progress(
    pool: ConnectionPool, source_id: UUID, item_index: int, images: int
) -> None:
    """Số ảnh đã bung, VÀ nhịp tim.

    Cùng lý lẽ với record_large_file_progress(): bung một archive lớn mất
    hàng giờ, không có nhịp tim thì item bị coi là chết giữa chừng và được
    giao lại — tức là làm lại từ đầu.

    GREATEST để hai luồng ghi xen kẽ không kéo lùi con số; không kẹp trần vì
    số ảnh trong archive không biết trước.
    """
    with pool.connection() as connection:
        connection.execute(
            """
            UPDATE ingest_source_items
            SET images_unpacked = GREATEST(images_unpacked, %s),
                claimed_at = clock_timestamp()
            WHERE source_id = %s AND item_index = %s
            """,
            (images, source_id, item_index),
        )


def release_source_item_claim(pool: ConnectionPool, source_id: UUID, item_index: int) -> None:
    """Trả item về hàng đợi NGAY sau một lỗi có thể chỉ là tạm thời.

    Không có hàm này thì một lỗi tạm (CDN 502 giữa chừng, mạng đứt) chỉ có hai
    kết cục: quarantine — tức là VĨNH VIỄN không thử lại, sai với bản chất lỗi
    tạm; hoặc để nguyên 'claimed' và đợi hết ngưỡng stale, mà với file lớn
    ngưỡng đó tính theo kích thước và lên tới 12 giờ. Với một file 68 GB, đợi
    12 giờ để thử lại một lỗi mạng thoáng qua là vô lý.

    KHÔNG đụng claim_count: nó đã tăng lúc claim, và chính nó là trần
    (MAX_CLAIMS_PER_ITEM) chặn một nguồn hỏng thật quay vòng mãi mãi. Reset nó
    ở đây sẽ biến vòng lặp thử lại thành vô hạn.

    KHÔNG xoá bytes_downloaded: lượt sau đọc nó để báo cáo, và việc tải lại sẽ
    tự ghi đè.
    """
    with pool.connection() as connection:
        connection.execute(
            """
            UPDATE ingest_source_items
            SET claimed_at = NULL
            WHERE source_id = %s AND item_index = %s
              AND landed_at IS NULL AND quarantined_at IS NULL
            """,
            (source_id, item_index),
        )


def _recompute_source_progress(cursor, source_id: UUID) -> dict[str, Any] | None:
    """Đếm LẠI đầy đủ từ trạng thái thật của item — đường chậm, dùng khi bộ
    đếm cộng dồn không còn tin được.

    Chỉ có một chỗ như vậy: cancel_source() xoá thẳng những dòng chưa resolved,
    nên n_items lẫn hai bộ đếm đều lệch sau đó. Chạy một lần cho mỗi lần huỷ,
    không phải một lần cho mỗi item, nên giá của nó không thành vấn đề.

    Mẫu số là số item CHƯA BỊ BỎ, không phải `s.n_items` cũ: bỏ 300/1000 file
    ở màn duyệt mà vẫn so với 1000 thì nguồn không bao giờ đạt 'done'.
    """
    row = cursor.execute(
        f"""
        UPDATE ingest_sources s
        SET n_fetched = sub.landed,
            n_quarantined = sub.quarantined,
            n_items = sub.total,
            status = {_STATUS_CASE.format(
                landed="sub.landed", quarantined="sub.quarantined"
            ).replace("s.n_items", "sub.total")},
            updated_at = clock_timestamp()
        FROM (
            SELECT
                count(*) FILTER (WHERE landed_at IS NOT NULL) AS landed,
                count(*) FILTER (WHERE quarantined_at IS NOT NULL) AS quarantined,
                count(*) AS total
            FROM ingest_source_items
            WHERE source_id = %s AND excluded_at IS NULL
        ) sub
        WHERE s.source_id = %s
        {_PROGRESS_RETURNING}
        """,
        (source_id, source_id),
    ).fetchone()
    return _finish_progress_update(cursor, source_id, row)


def cancel_source(pool: ConnectionPool, source_id: UUID) -> dict[str, Any] | None:
    """Dừng một nguồn đang kéo dở — vd đăng ký nhầm nguồn quá nặng.

    Xoá THẲNG mọi item chưa resolved (chưa landed, chưa quarantined) thay vì
    chỉ đổi status: claim_source_items() chỉ lấy việc theo dòng còn tồn tại
    trong ingest_source_items, nên xoá dòng là cách duy nhất chặn CHẮC CHẮN
    NiFi nhận thêm việc — chỉ đổi status='failed' không đủ, vì
    _recompute_source_progress() có thể ghi status khác đè lên ngay lần
    landed/quarantined tiếp theo của một item đang bay dở trên NiFi.

    Item NiFi đang giữ (đã claim, chưa báo kết quả) không bị huỷ theo nghĩa
    dừng network call giữa chừng — flowfile đó vẫn bay tiếp và ảnh vẫn có
    thể lên S3, nhưng khi NiFi gọi /landed hay /quarantined cho item_index đã
    bị xoá, UPDATE ... WHERE source_id = %s AND item_index = %s không khớp
    dòng nào, là no-op im lặng (xem mark_source_item_landed/_quarantined).
    Ảnh đã tải về coi như phí công, nhưng không gây lỗi hay dữ liệu rác vì
    ảnh đó không có alias nào trỏ tới (mark_source_item_landed đã là no-op).
    """
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                "DELETE FROM ingest_source_items "
                "WHERE source_id = %s AND landed_at IS NULL AND quarantined_at IS NULL",
                (source_id,),
            )
            # cancelled_at, không chỉ status='failed': đó là thứ duy nhất
            # phân biệt "người huỷ" với "chạy xong mà không item nào thành
            # công", và _STATUS_CASE dựa vào nó để không lật ngược một nguồn
            # bị huỷ thành 'done' ở lần báo kết quả muộn tiếp theo.
            cursor.execute(
                """
                UPDATE ingest_sources
                SET status = 'failed', error_msg = 'cancelled by user',
                    cancelled_at = clock_timestamp(), updated_at = clock_timestamp()
                WHERE source_id = %s
                """,
                (source_id,),
            )
            if cursor.rowcount == 0:
                return None
            # Đếm LẠI đầy đủ: DELETE ở trên vừa lấy đi những dòng chưa
            # resolved, nên n_items và cả hai bộ đếm cộng dồn đều lệch. Đây là
            # chỗ DUY NHẤT còn cần đường đếm chậm, và nó chạy một lần cho mỗi
            # lần huỷ chứ không phải một lần cho mỗi item.
            return _recompute_source_progress(cursor, source_id)


def abandon_exhausted_source_items(pool: ConnectionPool) -> list[UUID]:
    """Quarantine item đã được giao đủ MAX_CLAIMS_PER_ITEM lần mà chưa lần
    nào báo kết quả, rồi tính lại tiến độ nguồn. Trả về dataset_id của các
    nguồn bị ảnh hưởng (đã khử trùng lặp). Giá trị trả về từng để tầng gọi
    quyết định auto-freeze; đường đó đã bỏ, caller hiện chỉ cần tác dụng phụ.

    Vì sao cần: mọi đường báo kết quả đều đi qua NiFi, nên bất kỳ chỗ nào
    NiFi đánh rơi flowfile mà không gọi /landed hay /quarantined đều để lại
    một item "chưa resolve" vĩnh viễn — và cơ chế claim lại theo thời gian
    sẽ giao lại nó mỗi 5 phút mãi mãi. Đã gặp thật với relationship auto-
    terminate của "Fetch source object" (nay đã nối vào quarantine, xem
    scripts/bootstrap_nifi.py), nhưng bản chất vấn đề KHÔNG nằm ở một
    processor cụ thể: đây là lưới an toàn cho cả những đường rơi chưa biết
    (commit 5xx kéo dài, container bị kill giữa lúc InvokeHTTP đang chạy...).

    `claimed_at` cũng phải quá hạn stale, không chỉ đủ số lần: item ở lần
    giao thứ 5 mà VẪN đang được xử lý hợp lệ thì chưa được đụng vào —
    dùng đúng _stale_claim_interval() như claim_source_items để hai bên
    không bao giờ bất đồng về nghĩa "không còn ai giữ".
    """
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            abandoned = cursor.execute(
                f"""
                UPDATE ingest_source_items target
                SET quarantined_at = clock_timestamp(),
                    quarantine_reason = 'abandoned_after_'
                                        || target.claim_count || '_claims'
                FROM ingest_sources s
                WHERE s.source_id = target.source_id
                  AND target.landed_at IS NULL
                  AND target.quarantined_at IS NULL
                  AND target.claim_count >= %s
                  AND target.claimed_at < clock_timestamp() - ({_stale_claim_interval('target')})
                RETURNING target.source_id
                """,
                (MAX_CLAIMS_PER_ITEM,),
            ).fetchall()
            # Đếm theo nguồn thay vì đếm lại toàn bộ: mỗi dòng trả về là
            # một item VỪA chuyển sang quarantine (hai guard landed_at/
            # quarantined_at IS NULL ở trên bảo đảm không đếm trùng).
            per_source: dict[UUID, int] = {}
            for row in abandoned:
                per_source[row["source_id"]] = per_source.get(row["source_id"], 0) + 1
            dataset_ids: dict[UUID, None] = {}
            for source_id, quarantined in per_source.items():
                updated = _bump_source_progress(cursor, source_id, 0, quarantined)
                if updated is not None:
                    dataset_ids[updated["dataset_id"]] = None
            return list(dataset_ids)


def mark_source_item_landed(pool: ConnectionPool, source_id: UUID, item_index: int) -> dict[str, Any] | None:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            # Đọc trạng thái CŨ trước khi ghi đè: RETURNING của UPDATE trả về
            # giá trị MỚI, mà cái cần biết là item này có đang bị quarantine
            # hay không TRƯỚC khi câu lệnh dưới xoá dấu đó. FOR UPDATE để hai
            # lần báo kết quả song song cho cùng item không cùng cộng một lần.
            previous = cursor.execute(
                """
                SELECT quarantined_at IS NOT NULL AS was_quarantined
                FROM ingest_source_items
                WHERE source_id = %s AND item_index = %s AND landed_at IS NULL
                FOR UPDATE
                """,
                (source_id, item_index),
            ).fetchone()
            was_quarantined = bool(previous and previous["was_quarantined"])
            cursor.execute(
                """
                UPDATE ingest_source_items
                SET landed_at = clock_timestamp(),
                    -- Xoá quarantine cũ nếu có: đối xứng với guard "landed
                    -- chặn quarantine ghi đè" trong mark_source_item_quarantined
                    -- — trường hợp NGƯỢC LẠI (quarantine tới trước, landed
                    -- tới sau, cùng item_index vì cùng archive gốc, xem
                    -- giải thích ở đó) không được để lại vết quarantine cũ
                    -- một khi item đã có ảnh hợp lệ landed thật.
                    quarantined_at = NULL,
                    quarantine_reason = NULL
                WHERE source_id = %s AND item_index = %s AND landed_at IS NULL
                """,
                (source_id, item_index),
            )
            if cursor.rowcount == 0:
                # Đã landed từ trước — không cộng gì thêm, nhưng vẫn phải trả
                # dòng nguồn vì caller (routers/ingest.py) đọc nó.
                return cursor.execute(
                    f"SELECT {_PROGRESS_COLUMNS} FROM ingest_sources WHERE source_id = %s",
                    (source_id,),
                ).fetchone()
            # −1 quarantined khi item này TỪNG bị quarantine: câu UPDATE ở trên
            # vừa xoá dấu đó (archive chứa cả file rác lẫn ảnh thật dùng chung
            # một item_index). Cộng (+1, 0) ở đây sẽ để n_quarantined đếm một
            # item không còn bị loại nữa.
            return _bump_source_progress(cursor, source_id, 1, -1 if was_quarantined else 0)


def mark_source_item_quarantined(
    pool: ConnectionPool, source_id: UUID, item_index: int, reason: str
) -> dict[str, Any] | None:
    # Trả row ingest_sources mới — ban đầu không cần (PHA 2 chỉ trigger khi
    # ẢNH landed thành công, không phải quarantine), rồi auto-freeze cần
    # dataset_id + status để tự chốt v1 khi TOÀN BỘ item của nguồn resolve
    # xong bằng quarantine. Auto-freeze đã bỏ; giữ giá trị trả về vì
    # routers/ingest.py::commit_auto_label_item vẫn đọc row này.
    #
    # AND landed_at IS NULL — CHẶN quarantine ghi đè một item ĐÃ landed:
    # khi nguồn là một archive (.zip/.tar), NiFi giữ NGUYÊN source.id/
    # item.index của flowfile GỐC cho MỌI ảnh con tách ra từ nó (xem
    # scripts/bootstrap_nifi.py, "Replace byte content with commit item"
    # dùng ${source.id}/${item.index} không đổi qua suốt chuỗi unpack) —
    # nên một archive chứa cả ảnh hợp lệ lẫn file khác (html/tex/ps...) sẽ
    # gọi CẢ mark_source_item_landed() (ảnh đầu thành công) LẪN hàm này
    # (file không phải ảnh) cho CÙNG một item_index. Không chặn sẽ khiến
    # n_fetched + n_quarantined vượt n_items (xác nhận bằng test thật: 1
    # item báo landed_at VÀ quarantined_at cách nhau 11ms). Coi "đã có ít
    # nhất 1 ảnh hợp lệ landed" là kết quả CHUNG CUỘC của nguồn đó — đúng
    # với điều người dùng quan tâm ("link này có ảnh không"), không phải
    # "mọi byte trong archive có phải ảnh không".
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                UPDATE ingest_source_items
                SET quarantined_at = clock_timestamp(), quarantine_reason = %s
                WHERE source_id = %s AND item_index = %s
                  AND quarantined_at IS NULL AND landed_at IS NULL
                """,
                (reason[:500], source_id, item_index),
            )
            # rowcount là nguồn sự thật duy nhất: hai guard ở trên có thể chặn
            # câu lệnh (đã quarantine rồi, hoặc đã landed) và khi đó không có
            # gì để cộng.
            return _bump_source_progress(cursor, source_id, 0, cursor.rowcount)


def sources(pool: ConnectionPool, dataset_id: UUID) -> list[dict[str, Any]]:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT source_id, dataset_id, kind, uri, source_system, status,
                       n_items, n_fetched, n_quarantined, error_msg, created_by,
                       needs_review, created_at, updated_at
                FROM ingest_sources WHERE dataset_id = %s ORDER BY created_at DESC
                """,
                (dataset_id,),
            ).fetchall()
