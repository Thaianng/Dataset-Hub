"""Asset/blob resolve — dùng chéo bởi ingest batch, annotation commit, và
coco_merge.py (qua storage_api.database.DatabaseConnector.resolve_asset_references)."""

from dataclasses import dataclass
from typing import cast
from uuid import UUID

from psycopg_pool import ConnectionPool

from storage_api.annotation_match import SHA256_PATTERN, basename, stem
from psycopg.rows import dict_row
from pydantic import TypeAdapter
from storage_api.normalization_models import NormalizationImage


def normalization_images(pool: ConnectionPool, hashes: list[bytes]) -> dict[str, NormalizationImage]:
    with pool.connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute("""
            SELECT encode(i.content_sha256,'hex') AS content_sha256,i.width,i.height,b.mime
            FROM display_images i JOIN blobs b USING(content_sha256)
            WHERE i.content_sha256=ANY(%s) AND b.kind='image'
            UNION ALL
            SELECT encode(b.content_sha256,'hex'),NULL,NULL,b.mime
            FROM audio au JOIN blobs b USING(content_sha256)
            WHERE b.content_sha256=ANY(%s) AND b.kind='audio'
        """, (hashes, hashes)).fetchall()
    images = TypeAdapter(list[NormalizationImage]).validate_python(rows)
    return {image.content_sha256:image for image in images}


def image_dimensions(pool: ConnectionPool, content_hashes: list[bytes]) -> dict[str, tuple[int, int]]:
    """content_sha256 hex -> (width, height), measured at ingest."""
    if not content_hashes:
        return {}
    with pool.connection() as connection:
        rows = connection.execute(
            "SELECT encode(content_sha256, 'hex'), width, height FROM display_images WHERE content_sha256 = ANY(%s)",
            (content_hashes,),
        ).fetchall()
    return {str(row[0]): (int(row[1]), int(row[2])) for row in rows}


@dataclass(frozen=True)
class BlobRow:
    content_sha256: bytes
    kind: str
    s3_bucket: str
    s3_key: str
    size_bytes: int


def blob_kind(pool: ConnectionPool, content_sha256: bytes) -> str | None:
    with pool.connection() as connection:
        row = connection.execute(
            "SELECT kind FROM blobs WHERE content_sha256 = %s",
            (content_sha256,),
        ).fetchone()
    return None if row is None else str(row[0])


def blob(pool: ConnectionPool, content_sha256: bytes) -> BlobRow | None:
    with pool.connection() as connection:
        row = connection.execute(
            """
            SELECT content_sha256, kind, s3_bucket, s3_key, size_bytes
            FROM blobs WHERE content_sha256 = %s
            """,
            (content_sha256,),
        ).fetchone()
    if row is None:
        return None
    return BlobRow(
        content_sha256=bytes(row[0]),
        kind=str(row[1]),
        s3_bucket=str(row[2]),
        s3_key=str(row[3]),
        size_bytes=int(row[4]),
    )


def blob_kinds(pool: ConnectionPool, hashes: list[bytes]) -> dict[bytes, str]:
    if not hashes:
        return {}
    with pool.connection() as connection:
        rows = connection.execute(
            "SELECT content_sha256, kind FROM blobs WHERE content_sha256 = ANY(%s)",
            (hashes,),
        ).fetchall()
    return {bytes(row[0]): str(row[1]) for row in rows}


def active_dataset_image_hashes(
    pool: ConnectionPool,
    dataset_id: UUID,
    content_hashes: list[bytes],
) -> set[bytes]:
    if not content_hashes:
        return set()
    found: set[bytes] = set()
    chunk_size = 10_000
    with pool.connection() as connection:
        for offset in range(0, len(content_hashes), chunk_size):
            chunk = content_hashes[offset : offset + chunk_size]
            rows = connection.execute(
                """
                SELECT b.content_sha256
                FROM blobs b
                WHERE b.kind IN ('image', 'audio') AND b.status = 'active'
                  AND b.content_sha256 = ANY(%s)
                  AND EXISTS (
                      SELECT 1 FROM image_aliases a
                      WHERE a.content_sha256 = b.content_sha256
                        AND a.dataset_id = %s
                        AND a.superseded_by IS NULL AND a.discarded_at IS NULL
                  )
                """,
                (chunk, dataset_id),
            ).fetchall()
            found.update(bytes(row[0]) for row in rows)
    return found


def asset_reference_names(
    pool: ConnectionPool,
    dataset_id: UUID,
    content_hashes: list[bytes],
) -> set[str]:
    if not content_hashes:
        return set()
    references: set[str] = set()
    with pool.connection() as connection:
        for offset in range(0, len(content_hashes), 10_000):
            rows = connection.execute(
                """
                SELECT DISTINCT ON (content_sha256) original_name, original_path
                FROM image_aliases
                WHERE dataset_id = %s AND content_sha256 = ANY(%s)
                ORDER BY content_sha256, (superseded_by IS NULL AND discarded_at IS NULL) DESC, ingested_at DESC
                """,
                (dataset_id, content_hashes[offset : offset + 10_000]),
            ).fetchall()
            for original_name, original_path in rows:
                references.add(str(original_name))
                if original_path is not None:
                    references.add(str(original_path))
    return references


def active_alias_ids_by_name(
    pool: ConnectionPool, dataset_id: UUID, names: set[str]
) -> dict[str, list[UUID]]:
    """original_name -> danh sách alias_id ĐANG ACTIVE cho tên đó.

    Dùng lúc ingest để phát hiện trùng tên trước khi ghi alias mới. Trả
    LIST, không phải 1 giá trị: về lý thuyết chỉ có tối đa 1 alias active
    cho mỗi tên, nhưng caller (resolve_name_replacements) phải tự dọn
    SẠCH mọi active hiện có khi gặp tên trùng, kể cả khi có nhiều hơn 1 —
    thu hẹp về 1 giá trị ở đây sẽ âm thầm bỏ sót và không bao giờ tự
    phục hồi được bất biến "tối đa 1 active".
    """
    if not names:
        return {}
    with pool.connection() as connection:
        rows = connection.execute(
            """
            SELECT original_name, alias_id
            FROM image_aliases
            WHERE dataset_id = %s AND original_name = ANY(%s) AND superseded_by IS NULL AND discarded_at IS NULL
            """,
            (dataset_id, list(names)),
        ).fetchall()
    result: dict[str, list[UUID]] = {}
    for row in rows:
        result.setdefault(str(row[0]), []).append(cast(UUID, row[1]))
    return result


def resolve_asset_references(
    pool: ConnectionPool, dataset_id: UUID, references: set[str]
) -> tuple[dict[str, str], list[str], int]:
    """Ánh xạ tham chiếu trong file nhãn -> content_sha256 của ảnh trong bộ.

    Khớp bốn kiểu vì mỗi công cụ gán nhãn viết tên một khác: đường dẫn đầy
    đủ như đã nộp (`train/a.png` — từ `original_path`, KHÔNG PHẢI
    `original_name`, hai cột này khác nhau: original_path giữ cấu trúc
    thư mục lúc nộp, original_name chỉ là basename), tên trần (`a.png`),
    phần thân không đuôi (`a` — YOLO đặt `a.txt` cho ảnh `a.jpg`), và
    sha256 hex nếu file nhãn trỏ thẳng bằng hash.

    Hai ảnh KHÁC NỘI DUNG nhưng TRÙNG basename (vd nộp qua hai thư mục
    `train/cat.jpg` và `val/cat.jpg`) là tình huống có thật, không phải
    edge case lý thuyết — đã xác nhận bằng test. Một reference khớp được
    NHIỀU content_sha256 khác nhau ở cùng một tầng (path/name/stem) phải
    được coi là mơ hồ và trả về riêng trong `ambiguous_references`, KHÔNG
    được âm thầm chọn đại 1 cái — chọn nhầm nghĩa là ảnh kia mất nhãn mà
    không ai biết. Path không mơ hồ mà tìm thấy thì dùng luôn, không rơi
    xuống tầng name/stem (path là thông tin đáng tin hơn).
    """
    if not references:
        return {}, [], 0
    with pool.connection() as connection:
        rows = connection.execute(
            """
            SELECT DISTINCT a.original_path, a.original_name,
                   encode(a.content_sha256, 'hex')
            FROM image_aliases a
            JOIN blobs b ON b.content_sha256 = a.content_sha256
            WHERE a.dataset_id = %s AND b.status = 'active'
              AND a.superseded_by IS NULL AND a.discarded_at IS NULL
            """,
            (dataset_id,),
        ).fetchall()
        total = connection.execute(
            """
            SELECT count(DISTINCT a.content_sha256)
            FROM image_aliases a
            JOIN blobs b ON b.content_sha256 = a.content_sha256
            WHERE a.dataset_id = %s AND b.status = 'active'
              AND a.superseded_by IS NULL AND a.discarded_at IS NULL
            """,
            (dataset_id,),
        ).fetchone()

    resolved, ambiguous = resolve_reference_rows(references, rows)
    return resolved, ambiguous, int(total[0]) if total else 0


def annotation_reference_rows(pool: ConnectionPool, dataset_id: UUID, annotation_set_id: UUID) -> list[tuple[str | None, str, str]]:
    """Resolve saved labels through historical names, pinned to their committed image hashes."""
    with pool.connection() as connection:
        return connection.execute("""
            SELECT r.original_path,r.original_name,encode(r.content_sha256,'hex')
            FROM annotation_reference_aliases r JOIN annotation_sets s USING(annotation_set_id)
            WHERE s.dataset_id=%s AND r.annotation_set_id=%s
            UNION
            SELECT DISTINCT a.original_path, a.original_name, encode(a.content_sha256, 'hex')
            FROM annotation_sets s JOIN annotation_set_assets link USING(annotation_set_id)
            JOIN image_aliases a ON a.dataset_id = s.dataset_id AND a.content_sha256 = link.content_sha256
            WHERE s.dataset_id = %s AND s.annotation_set_id = %s AND a.ingested_at <= s.created_at
                AND NOT EXISTS (SELECT 1 FROM annotation_reference_aliases r WHERE r.annotation_set_id=s.annotation_set_id)
        """, (dataset_id, annotation_set_id, dataset_id, annotation_set_id)).fetchall()


def resolve_reference_rows(references: set[str], rows: list[tuple[str | None, str, str]]) -> tuple[dict[str, str], list[str]]:
    """Use the same unambiguous reference matching for live aliases and frozen names."""
    hex_refs = {value for value in references if SHA256_PATTERN.match(value)}
    name_refs = references - hex_refs
    resolved: dict[str, str] = {}
    ambiguous: list[str] = []
    from storage_api.canonical_paths import canonical_image_hash
    known_hashes = {digest for _,_,digest in rows}

    def build_index(pairs: list[tuple[str, str]]) -> dict[str, str | None]:
        # None = mơ hồ (≥2 content_sha256 khác nhau cùng khớp key này).
        index: dict[str, str | None] = {}
        for key, digest in pairs:
            if key in index and index[key] is not None and index[key] != digest:
                index[key] = None
            elif key not in index:
                index[key] = digest
        return index

    path_pairs: list[tuple[str, str]] = []
    name_pairs: list[tuple[str, str]] = []
    stem_pairs: list[tuple[str, str]] = []
    for original_path, original_name, content_hex in rows:
        name, digest = str(original_name), str(content_hex)
        path_key = str(original_path) if original_path is not None else name
        path_pairs.append((path_key, digest))
        name_pairs.append((basename(name), digest))
        stem_pairs.append((stem(name), digest))

    by_path = build_index(path_pairs)
    by_name = build_index(name_pairs)
    by_stem = build_index(stem_pairs)

    for reference in name_refs:
        canonical = canonical_image_hash(reference)
        if canonical is not None:
            if canonical in known_hashes:
                resolved[reference] = canonical
            continue
        # Path trước — nếu key tồn tại ở tầng này (kể cả mơ hồ), KHÔNG rơi
        # xuống tầng thấp hơn: path là thông tin đáng tin nhất nên phải
        # tự quyết định ở đây, không lấy may ở tầng kém tin cậy hơn.
        if reference in by_path:
            digest = by_path[reference]
            if digest is None:
                ambiguous.append(reference)
            else:
                resolved[reference] = digest
            continue
        name_key = basename(reference)
        if name_key in by_name:
            digest = by_name[name_key]
            if digest is None:
                ambiguous.append(reference)
            else:
                resolved[reference] = digest
            continue
        stem_key = stem(reference)
        if stem_key in by_stem:
            digest = by_stem[stem_key]
            if digest is None:
                ambiguous.append(reference)
            else:
                resolved[reference] = digest

    if hex_refs:
        # Content hashes in COCO file_name must refer to active images in this dataset.
        # `rows` ở trên đã là danh sách alias active của dataset này, digest
        # ở vị trí thứ 3 của mỗi hàng — dùng lại, không round-trip DB thêm.
        known_in_dataset = {str(content_hex) for _, _, content_hex in rows}
        resolved.update({value: value for value in hex_refs if value in known_in_dataset})

    return resolved, ambiguous


def archive_image_paths(pool: ConnectionPool, dataset_id: UUID) -> set[str]:
    """Mọi original_path ĐANG ACTIVE của một dataset.

    Dùng để cắt tiền tố tham chiếu trong file nhãn: nhãn ghi
    `MonkeyDocv2/synth40m/table/ar/…` còn ảnh land theo `ar/…`, nên phải biết
    tập đường dẫn thật mới cắt đúng (archive_labels.py::_strip_prefix).

    Chỉ lấy alias còn active: alias đã bị supersede là ảnh cũ, nối nhãn vào đó
    là nối vào thứ không còn ai dùng.
    """
    with pool.connection() as connection:
        rows = connection.execute(
            """
            SELECT original_path FROM image_aliases
            WHERE dataset_id = %s AND superseded_by IS NULL AND discarded_at IS NULL
              AND original_path IS NOT NULL
            """,
            (dataset_id,),
        ).fetchall()
    return {str(row[0]) for row in rows}
