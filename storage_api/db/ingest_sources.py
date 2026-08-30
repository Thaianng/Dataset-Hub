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

# Sau bao lâu thì một item đã claim mà chưa báo kết quả được coi là "không
# còn ai giữ". Trích thành hằng số vì DÙNG Ở HAI CHỖ phải khớp nhau tuyệt
# đối: claim_source_items() (giao lại) và abandon_exhausted_source_items()
# (bỏ cuộc). Lệch nhau sẽ khiến một item đang được xử lý hợp lệ bị đánh dấu
# quarantine giữa chừng.
_STALE_CLAIM_INTERVAL = """
    CASE WHEN s.kind = 'huggingface-parquet'
         THEN interval '45 minutes'
         ELSE interval '5 minutes'
    END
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
) -> None:
    with pool.connection() as connection:
        connection.execute(
            """
            INSERT INTO ingest_sources (
                source_id, dataset_id, kind, uri, source_system,
                status, n_items, created_by
            ) VALUES (%s, %s, %s, %s, %s, 'ready', %s, %s)
            """,
            (source_id, dataset_id, kind, uri, source_system, len(items), created_by),
        )
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO ingest_source_items (source_id, item_index, locator, size_bytes)
                VALUES (%s, %s, %s, %s)
                """,
                [
                    (source_id, index, locator, size)
                    for index, (locator, size) in enumerate(items)
                ],
            )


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
    quarantine để nguồn thoát khỏi 'ready'."""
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
                      AND i.landed_at IS NULL AND i.quarantined_at IS NULL
                      AND i.claim_count < %s
                      AND (
                          i.claimed_at IS NULL
                          OR i.claimed_at < clock_timestamp() - ({_STALE_CLAIM_INTERVAL})
                      )
                    ORDER BY i.source_id, i.item_index
                    LIMIT %s
                    FOR UPDATE OF i SKIP LOCKED
                )
                UPDATE ingest_source_items target
                SET claimed_at = clock_timestamp(),
                    claim_count = target.claim_count + 1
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
                (MAX_CLAIMS_PER_ITEM, limit),
            ).fetchall()


def _recompute_source_progress(cursor, source_id: UUID) -> dict[str, Any] | None:
    """Cập nhật n_fetched/n_quarantined/status từ trạng thái thật của item.

    status:
      'done'   — mọi item đã resolved (landed hoặc quarantined) và CÓ ít
                 nhất 1 item landed thành công.
      'failed' — mọi item đã resolved nhưng KHÔNG item nào landed (100%
                 quarantine) — vd link trỏ archive không chứa ảnh nào, hoặc
                 toàn bộ link chết. Không dùng 'done' cho case này vì
                 "done" ngụ ý có dữ liệu để xem, dễ khiến UI im lặng bỏ qua
                 một nguồn thực chất không mang lại gì.
      'ready'  — còn item chưa resolved, giữ nguyên như cũ.

    Trả về row MỚI của ingest_sources sau update (None nếu source đã bị xoá
    giữa chừng) — tầng gọi dùng để biết một nguồn "huggingface" vừa chuyển
    sang 'done' và cần tự đăng ký PHA 2 (nguồn nhãn), việc không thể làm
    trong SQL vì cần gọi HTTP ra ngoài. Xem
    ingest.py::maybe_trigger_huggingface_label_source.
    """
    return cursor.execute(
        """
        UPDATE ingest_sources s
        SET n_fetched = sub.landed,
            n_quarantined = sub.quarantined,
            status = CASE
                WHEN sub.landed + sub.quarantined < s.n_items THEN s.status
                WHEN sub.landed = 0 THEN 'failed'
                ELSE 'done'
            END,
            -- Chỉ điền error_msg khi toàn bộ item quarantine (status='failed') — để
            -- người dùng thấy ngay lý do trên UI mà không phải mở từng item.
            -- reason phổ biến nhất đại diện đủ tốt cho phần lớn trường hợp
            -- (vd cả archive đều "corrupt:UnidentifiedImageError").
            error_msg = CASE
                WHEN sub.landed + sub.quarantined < s.n_items THEN s.error_msg
                WHEN sub.landed = 0 THEN sub.top_reason
                ELSE NULL
            END,
            updated_at = clock_timestamp()
        FROM (
            SELECT
                count(*) FILTER (WHERE landed_at IS NOT NULL) AS landed,
                count(*) FILTER (WHERE quarantined_at IS NOT NULL) AS quarantined,
                (
                    SELECT quarantine_reason
                    FROM ingest_source_items
                    WHERE source_id = %s AND quarantine_reason IS NOT NULL
                    GROUP BY quarantine_reason
                    ORDER BY count(*) DESC
                    LIMIT 1
                ) AS top_reason
            FROM ingest_source_items WHERE source_id = %s
        ) sub
        WHERE s.source_id = %s
        RETURNING source_id, dataset_id, kind, uri, source_system, status, created_by
        """,
        (source_id, source_id, source_id),
    ).fetchone()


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
            return cursor.execute(
                """
                UPDATE ingest_sources
                SET status = 'failed', error_msg = 'cancelled by user',
                    updated_at = clock_timestamp()
                WHERE source_id = %s
                RETURNING source_id, dataset_id, kind, uri, source_system, status, created_by
                """,
                (source_id,),
            ).fetchone()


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
    dùng đúng _STALE_CLAIM_INTERVAL như claim_source_items để hai bên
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
                  AND target.claimed_at < clock_timestamp() - ({_STALE_CLAIM_INTERVAL})
                RETURNING target.source_id
                """,
                (MAX_CLAIMS_PER_ITEM,),
            ).fetchall()
            dataset_ids: dict[UUID, None] = {}
            for source_id in {row["source_id"] for row in abandoned}:
                updated = _recompute_source_progress(cursor, source_id)
                if updated is not None:
                    dataset_ids[updated["dataset_id"]] = None
            return list(dataset_ids)


def mark_source_item_landed(pool: ConnectionPool, source_id: UUID, item_index: int) -> dict[str, Any] | None:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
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
            return _recompute_source_progress(cursor, source_id)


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
            return _recompute_source_progress(cursor, source_id)


def sources(pool: ConnectionPool, dataset_id: UUID) -> list[dict[str, Any]]:
    with pool.connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                """
                SELECT source_id, dataset_id, kind, uri, source_system, status,
                       n_items, n_fetched, n_quarantined, error_msg, created_by,
                       created_at, updated_at
                FROM ingest_sources WHERE dataset_id = %s ORDER BY created_at DESC
                """,
                (dataset_id,),
            ).fetchall()
