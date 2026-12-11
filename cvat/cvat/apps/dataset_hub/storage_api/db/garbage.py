"""Đếm lại tham chiếu tới nội dung CAS, cho scripts/collect_garbage.py.

`delete_dataset()` cố ý dừng ở ranh giới CAS: một nội dung có thể đang được
dataset khác alias tới nên xoá theo dataset là sai. Hệ quả là nội dung rơi về
0 tham chiếu nằm lại vĩnh viễn. Module này trả lời đúng một câu hỏi: *còn ai
cần byte này không?*

Ba nguồn tham chiếu trong PostgreSQL — thiếu một cái là xoá mất dữ liệu đang
dùng:

    image_aliases.content_sha256          mỗi lần nộp một ảnh
    annotation_sets.content_sha256        chính artifact nhãn
    annotation_set_assets.content_sha256  ảnh mà một bộ nhãn trỏ tới

Nguồn thứ tư nằm ngoài PostgreSQL (member của version đã đóng băng, trong bảng
Iceberg) nên không kiểm được ở đây — `pinned_snapshot_ids` chỉ đưa ra danh sách
snapshot cần hỏi, việc hỏi là của scripts/collect_garbage.py.
"""

from typing import Any

from psycopg_pool import ConnectionPool

# Điều kiện "không còn ai trỏ tới", viết một lần dùng hai chỗ: lúc quét tìm ứng
# viên và lúc kiểm lại ngay trước khi xoá. Hai bản sao lệch nhau nghĩa là quét
# một đằng xoá một nẻo — đúng loại lỗi không lộ ra cho tới khi mất dữ liệu.
_UNREFERENCED = """
    NOT EXISTS (SELECT 1 FROM image_aliases a
                WHERE a.content_sha256 = b.content_sha256)
    AND NOT EXISTS (SELECT 1 FROM annotation_sets n
                    WHERE n.content_sha256 = b.content_sha256)
    AND NOT EXISTS (SELECT 1 FROM annotation_set_assets s
                    WHERE s.content_sha256 = b.content_sha256)
"""


def pinned_snapshot_ids(pool: ConnectionPool) -> set[int]:
    """Snapshot Iceberg mà một version còn đọc được đang ghim.

    Version đọc member bằng time-travel về đúng `members_snapshot_id`, nên mọi
    nội dung trong snapshot đó vẫn đang được cần tới dù alias tương ứng có thể
    đã bị xoá cùng dataset khác.
    """
    with pool.connection() as connection:
        return {
            int(row[0])
            for row in connection.execute(
                "SELECT DISTINCT members_snapshot_id FROM dataset_versions "
                "WHERE members_snapshot_id IS NOT NULL"
            ).fetchall()
        }


def live_dataset_ids(pool: ConnectionPool) -> set[str]:
    """dataset_id còn tồn tại trong registry, dạng chuỗi để so với cột
    `dataset_id` (StringType) của bảng Iceberg.

    `delete_dataset()` đã dọn partition khỏi snapshot HIỆN TẠI (xem
    routers/datasets.py), nhưng Iceberg xoá bằng cách ghi snapshot mới chứ
    không viết lại lịch sử — mọi snapshot CŨ vẫn còn nguyên row của dataset
    đó, và GC phải quét cả snapshot cũ vì version đã đóng băng ghim vào chúng.

    Không lọc thì đúng những blob cần thu hồi nhất (nội dung của dataset đã
    xoá) lại được chính rác trong snapshot lịch sử bảo vệ vĩnh viễn — GC tự vô
    hiệu hoá chính nó. Lọc được vì `dataset_versions` bị xoá cùng dataset, nên
    không version nào đọc lại được những row đó: chúng là dữ liệu chết.
    """
    with pool.connection() as connection:
        return {
            str(row[0])
            for row in connection.execute("SELECT dataset_id FROM datasets").fetchall()
        }


def unreferenced_blobs(pool: ConnectionPool, grace_hours: int) -> list[dict[str, Any]]:
    """Blob không còn dòng PostgreSQL nào trỏ tới và đã qua thời gian grace.

    Lọc ở SQL chứ không kéo mọi hash về Python: các bảng tham chiếu lớn hơn
    hẳn tập rác, và `NOT EXISTS` chạy thẳng trên index sẵn có
    (`image_aliases_content_idx`, `annotation_set_assets_content_idx`,
    `annotation_sets_content_idx`).
    """
    with pool.connection() as connection:
        rows = connection.execute(
            f"""
            SELECT b.content_sha256, b.s3_key, b.size_bytes
            FROM blobs b
            WHERE b.first_seen_at < clock_timestamp() - %s * interval '1 hour'
              AND {_UNREFERENCED}
            ORDER BY b.content_sha256
            """,
            (grace_hours,),
        ).fetchall()
    return [
        {"content_sha256": bytes(row[0]), "s3_key": str(row[1]), "size_bytes": int(row[2])}
        for row in rows
    ]


def unreferenced_blobs_among(pool: ConnectionPool, hashes: list[bytes]) -> list[dict[str, Any]]:
    """Như `unreferenced_blobs()` nhưng giới hạn trong một tập hash cho trước,
    KHÔNG quét toàn bảng `blobs` và KHÔNG áp grace period theo tuổi.

    Dùng cho routers/datasets.py::delete_dataset: caller đã biết chính xác
    content_sha256 nào vừa mất alias vì lần xoá dataset này, nên chỉ cần hỏi
    "trong đúng tập này, cái nào giờ hết mọi tham chiếu khác" — không có rủi
    ro "byte vừa land nhưng chưa kịp commit alias" mà grace theo tuổi
    (`unreferenced_blobs`) vốn để phòng, vì tập hash truyền vào đây đã CHẮC
    CHẮN từng có alias (mới bị chính request này xoá), không phải blob vừa
    land chưa ai kịp alias tới.
    """
    if not hashes:
        return []
    with pool.connection() as connection:
        rows = connection.execute(
            f"""
            SELECT b.content_sha256, b.s3_key, b.size_bytes
            FROM blobs b
            WHERE b.content_sha256 = ANY(%s) AND {_UNREFERENCED}
            ORDER BY b.content_sha256
            """,
            (hashes,),
        ).fetchall()
    return [
        {"content_sha256": bytes(row[0]), "s3_key": str(row[1]), "size_bytes": int(row[2])}
        for row in rows
    ]


def delete_unreferenced_blobs(pool: ConnectionPool, hashes: list[bytes]) -> list[str]:
    """Xoá dòng `images` + `blobs` của những hash CÒN mồ côi, trả về s3_key đã xoá.

    Kiểm lại `_UNREFERENCED` ngay trong transaction thay vì tin kết quả quét
    trước đó: giữa hai thời điểm có thể đã có alias mới (ai đó nộp lại đúng tấm
    ảnh ấy). `FOR UPDATE` giữ hàng tới hết transaction để kết quả kiểm không cũ
    đi giữa chừng.

    Không cần khoá thủ công để chặn commit đang bay: `image_aliases` và
    `annotation_set_assets` có FK trỏ về `images`, nên INSERT alias phải lấy
    khoá chia sẻ trên đúng hàng `images` mà DELETE ở đây cần khoá độc quyền.
    PostgreSQL tự xếp hàng hai bên — hoặc alias vào trước và `_UNREFERENCED`
    lọc blob đó ra, hoặc DELETE vào trước và INSERT kia gãy bằng lỗi FK rõ
    ràng (batch fail, chạy lại được). Không có kịch bản nào cả hai cùng thắng.

    Trả về s3_key để caller xoá object SAU KHI transaction đã commit — thứ tự
    đó là điều kiện để một lần đứt giữa chừng chỉ tốn chỗ chứ không để lại dòng
    `blobs` trỏ vào object không tồn tại.
    """
    if not hashes:
        return []
    with pool.connection() as connection:
        with connection.transaction():
            still_doomed = [
                bytes(row[0])
                for row in connection.execute(
                    f"""
                    SELECT b.content_sha256
                    FROM blobs b
                    WHERE b.content_sha256 = ANY(%s) AND {_UNREFERENCED}
                    FOR UPDATE
                    """,
                    (hashes,),
                ).fetchall()
            ]
            if not still_doomed:
                return []
            # `images` trước `blobs`: images.content_sha256 có FK trỏ về blobs,
            # xoá ngược thứ tự sẽ bị chặn.
            connection.execute(
                "DELETE FROM images WHERE content_sha256 = ANY(%s)", (still_doomed,)
            )
            # Audio blobs carry their media facts in `audio` the same way.
            connection.execute(
                "DELETE FROM audio WHERE content_sha256 = ANY(%s)", (still_doomed,)
            )
            removed = connection.execute(
                "DELETE FROM blobs WHERE content_sha256 = ANY(%s) RETURNING s3_key",
                (still_doomed,),
            ).fetchall()
    return [str(row[0]) for row in removed]


# Dòng sổ quarantine mà object đã hết hạn trên S3. Trích ra hằng số vì dùng ở
# hai chỗ (đếm cho dry-run, và UPDATE khi --apply) — hai bản sao lệch nhau sẽ
# khiến bản xem trước nói một đằng, bản thực thi làm một nẻo.
_DANGLING_QUARANTINE = """
    quarantine_key IS NOT NULL
    AND created_at < clock_timestamp() - %s * interval '1 hour'
    AND NOT (quarantine_key = ANY(%s))
"""


def count_dangling_quarantine_keys(
    pool: ConnectionPool, existing_keys: set[str], min_age_hours: int
) -> int:
    """Đếm dòng sẽ bị đưa về NULL, cho chế độ xem trước."""
    with pool.connection() as connection:
        row = connection.execute(
            f"SELECT count(*) FROM ingest_quarantine WHERE {_DANGLING_QUARANTINE}",
            (min_age_hours, list(existing_keys)),
        ).fetchone()
    return 0 if row is None else int(row[0])


def clear_dangling_quarantine_keys(
    pool: ConnectionPool, existing_keys: set[str], min_age_hours: int
) -> int:
    """Đưa `quarantine_key` về NULL cho dòng mà object đã hết hạn trên S3.

    `raw/quarantine/` có lifecycle rule xoá sau 7 ngày (xem
    infra/viettel/apply_lifecycle.py) nhưng dòng `ingest_quarantine` thì sống
    mãi — từ ngày thứ 8 trở đi cột này trỏ vào một key không còn tồn tại. Đó
    là CÙNG loại lỗi với dòng `blobs` trỏ vào object đã xoá, chỉ khác cách sửa:
    ở đây KHÔNG xoá dòng, vì `reason`/`original_name`/`batch_id` vẫn là vết
    điều tra có giá trị sau khi byte đã hết hạn.

    NULL đã sẵn mang đúng nghĩa "không giữ được byte" — `quarantine_rows()`
    trong ingest.py ghi NULL khi `move_to_quarantine()` thất bại. Nên đây
    không phải quy ước mới, chỉ là làm cho cột nói đúng sự thật.

    `min_age_hours` chặn trường hợp đua với một batch vừa ghi quarantine xong
    nhưng chưa kịp xuất hiện trong listing.
    """
    with pool.connection() as connection:
        return connection.execute(
            f"UPDATE ingest_quarantine SET quarantine_key = NULL "
            f"WHERE {_DANGLING_QUARANTINE}",
            (min_age_hours, list(existing_keys)),
        ).rowcount


def known_blob_keys(pool: ConnectionPool) -> set[str]:
    """Mọi s3_key đang có dòng `blobs`. Rỗng nghĩa là KHÔNG có gì hợp lệ trên
    `blobs/` — caller phải coi đó là tín hiệu trỏ nhầm database chứ không phải
    giấy phép xoá sạch lake."""
    with pool.connection() as connection:
        return {
            str(row[0]) for row in connection.execute("SELECT s3_key FROM blobs").fetchall()
        }
