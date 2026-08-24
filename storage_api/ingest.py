"""T2 + T3 của VERSIONING.md.

Với mỗi object đã nằm ở landing:

  1. đọc byte từ landing        (một lần duy nhất, đọc ở đây là bắt buộc vì
  2. tính SHA-256                bước probe cần chính những byte đó)
  3. probe nội dung
  4. khử trùng trong lô, rồi khử trùng với lake bằng một probe index
  5. CopyObject server-side sang CAS — byte không đi qua tiến trình này lần nữa
  6. một transaction: images (nội dung mới) + image_aliases (mọi lần nộp) + sổ lô

SHA-256 do server tính từ byte thật, không phải do client khai. Đây là điều
kiện để "đường dẫn chính là checksum" còn đúng.
"""

import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from psycopg import Connection

from storage_api.database import (
    AliasRow,
    BatchCounters,
    BatchState,
    DatabaseConnector,
    ImageRow,
    IngestBatchItemRow,
    QuarantineRow,
)
from storage_api.errors import (
    ConflictError,
    ImageProbeError,
    ObjectMissingError,
    ObjectTooLargeError,
)
from storage_api.iceberg import IcebergConnector
from storage_api.models import (
    CommitItem,
    FreezeVersionRequest,
    IngestBatchReport,
    IngestCommitRequest,
    IngestItemResult,
    VersionSelector,
)
from storage_api.probe import ImageProbe, probe_image
from storage_api.s3 import S3Connector
from storage_api.sources import (
    detect_split_from_path,
    list_huggingface_label_source,
    parse_huggingface_dataset_url,
)
from storage_api.versioning import freeze_version

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PreparedItem:
    item_index: int
    item: CommitItem
    content_sha256: bytes
    size_bytes: int
    probe: ImageProbe


@dataclass(frozen=True)
class RejectedItem:
    item_index: int
    item: CommitItem
    reason: str


def prepare_item(
    s3: S3Connector, item_index: int, item: CommitItem, max_bytes: int
) -> PreparedItem | RejectedItem:
    try:
        content = s3.read_landing(item.landing_key, max_bytes, "MAX_IMAGE_BYTES")
    except ObjectTooLargeError:
        return RejectedItem(item_index=item_index, item=item, reason="corrupt:too_large")
    except ObjectMissingError:
        return RejectedItem(item_index=item_index, item=item, reason="missing:landing_object")
    content_sha256 = hashlib.sha256(content).digest()
    try:
        probe = probe_image(content)
    except ImageProbeError as error:
        return RejectedItem(item_index=item_index, item=item, reason=str(error))
    return PreparedItem(
        item_index=item_index,
        item=item,
        content_sha256=content_sha256,
        size_bytes=len(content),
        probe=probe,
    )


def copy_new_content(
    s3: S3Connector, entries: list[PreparedItem], workers: int
) -> tuple[dict[bytes, str], dict[bytes, str]]:
    copied: dict[bytes, str] = {}
    failed: dict[bytes, str] = {}

    def copy(entry: PreparedItem) -> tuple[PreparedItem, str | None, str | None]:
        try:
            key = s3.copy_to_cas(
                entry.item.landing_key,
                entry.content_sha256.hex(),
                entry.probe.mime,
                kind="image",
            )
        except Exception as error:  # noqa: BLE001 — lỗi copy là dữ liệu, không phải crash
            return entry, None, f"copy_failed:{type(error).__name__}"
        return entry, key, None

    if not entries:
        return copied, failed
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="cas-copy") as executor:
        for entry, key, reason in executor.map(copy, entries):
            if key is None:
                failed[entry.content_sha256] = reason or "copy_failed:unknown"
            else:
                copied[entry.content_sha256] = key
    return copied, failed


def quarantine_rows(
    s3: S3Connector, batch_id: str, rejected: list[RejectedItem]
) -> list[QuarantineRow]:
    rows: list[QuarantineRow] = []
    for entry in rejected:
        quarantine_key: str | None = None
        if not entry.reason.startswith("missing:"):
            try:
                quarantine_key = s3.move_to_quarantine(entry.item.landing_key, batch_id)
            except Exception:  # noqa: BLE001 — không giữ được file thì vẫn phải ghi sổ
                logger.warning(
                    "quarantine move failed",
                    extra={"batch_id": batch_id, "landing_key": entry.item.landing_key},
                )
        rows.append(
            QuarantineRow(
                batch_id=batch_id,
                landing_key=entry.item.landing_key,
                original_name=entry.item.original_name,
                reason=entry.reason,
                quarantine_key=quarantine_key,
            )
        )
    return rows


def _alias_attrs(item: CommitItem) -> dict[str, object]:
    """attrs client khai, tự bổ sung "split" nếu suy được từ original_path
    và client CHƯA tự khai — không ghi đè giá trị client đã có (vd
    commit_parquet_source() đã tự gắn split từ tên file .parquet/cột split,
    ưu tiên cao hơn vì đáng tin hơn tên thư mục archive tình cờ trùng chữ
    "train"/"test").

    Đây là nơi phủ TRƯỜNG HỢP ẢNH TỪ ARCHIVE (.zip/.tar) NiFi bung ra: NiFi
    gán source.path = đường dẫn tương đối trong archive (xem
    scripts/bootstrap_nifi.py processor "Tag path from archive entry"),
    Storage API tự đoán split từ đó qua sources.py::detect_split_from_path
    — không cần chỉnh gì thêm ở NiFi, path đã đủ thông tin."""
    attrs = dict(item.attrs)
    if "split" not in attrs or not attrs.get("split"):
        split = detect_split_from_path(item.original_path)
        if split is not None:
            attrs["split"] = split
    return attrs


def build_batch_item(
    item_index: int,
    item: CommitItem,
    prepared_by_item: dict[int, PreparedItem],
    rejection_by_item: dict[int, str],
    aliases_by_item: dict[int, AliasRow],
    already_in_lake: set[bytes],
    first_item_by_hash: dict[bytes, int],
    replaced_alias_by_item: dict[int, UUID],
) -> IngestBatchItemRow:
    rejection = rejection_by_item.get(item_index)
    if rejection is not None:
        return IngestBatchItemRow(
            item_index=item_index,
            landing_key=item.landing_key,
            original_name=item.original_name,
            original_path=item.original_path,
            result_status="quarantined",
            content_sha256=None,
            alias_id=None,
            error=rejection,
        )
    prepared = prepared_by_item[item_index]
    if prepared.content_sha256 in already_in_lake:
        result_status = "duplicate_in_lake"
    elif first_item_by_hash[prepared.content_sha256] == item_index:
        result_status = "new"
    else:
        result_status = "duplicate_in_batch"
    return IngestBatchItemRow(
        item_index=item_index,
        landing_key=item.landing_key,
        original_name=item.original_name,
        original_path=item.original_path,
        result_status=result_status,
        content_sha256=prepared.content_sha256,
        alias_id=aliases_by_item[item_index].alias_id,
        error=None,
        replaced_alias_id=replaced_alias_by_item.get(item_index),
    )


def resolve_name_replacements(
    database: DatabaseConnector,
    dataset_id: UUID,
    accepted: list[PreparedItem],
    alias_by_item: dict[int, AliasRow],
) -> tuple[dict[int, UUID], list[tuple[UUID, UUID]]]:
    """Giữ bất biến: tối đa 1 alias ACTIVE cho mỗi (dataset_id, original_name).

    Ảnh mới cùng tên — bất kể content_sha256 trùng hay khác — THAY THẾ MỌI
    alias active hiện có cho tên đó (cả trong DB lẫn trong CHÍNH batch này,
    thứ tự item_index tăng dần, cái sau luôn thắng). "Trùng hay khác nội
    dung" không quyết định CÓ supersede hay không — trùng tên luôn supersede,
    khác chỉ đổi content_sha256 hiển thị. Không được dùng dict 1-tên-1-alias
    ở đây: nếu (do dữ liệu cũ hoặc race) một tên có SẴN nhiều hơn 1 alias
    active, mọi alias đó đều phải bị supersede, không chỉ 1 cái ngẫu nhiên —
    nếu không, bất biến "tối đa 1 active" sẽ vĩnh viễn không tự phục hồi.
    Trả về:
      - replaced_alias_by_item: item_index -> MỘT alias_id cũ bị item đó thay
        thế trực tiếp (để hiển thị trong response — nếu có nhiều alias active
        cùng tên bị dọn cùng lúc, chỉ 1 cái được chọn để hiển thị, các cái
        còn lại vẫn nằm trong supersede_pairs để ghi DB đầy đủ)
      - supersede_pairs: (alias_id cũ, alias_id mới) cho commit_batch(), có
        thể nhiều hơn 1 cặp trỏ cùng 1 alias mới nếu đang dọn nhiều active cũ
    """
    names = {entry.item.original_name for entry in accepted}
    active_by_name = database.active_alias_ids_by_name(dataset_id, names)

    # current_holders: mọi alias ĐANG ACTIVE cho tên đó ngay lúc này — khởi
    # tạo từ DB (có thể >1 phần tử nếu dữ liệu cũ chưa giữ đúng bất biến),
    # cập nhật khi quét batch để bắt cả trường hợp trùng tên NGAY TRONG batch.
    # Copy nông đủ dùng: các list bị GHI ĐÈ (không mutate in-place) ở dưới.
    current_holders: dict[str, list[UUID]] = dict(active_by_name)

    replaced_alias_by_item: dict[int, UUID] = {}
    supersede_pairs: list[tuple[UUID, UUID]] = []

    for entry in sorted(accepted, key=lambda e: e.item_index):
        name = entry.item.original_name
        new_alias_id = alias_by_item[entry.item_index].alias_id
        holders = current_holders.get(name, [])
        if holders:
            replaced_alias_by_item[entry.item_index] = holders[0]
            supersede_pairs.extend((old_alias_id, new_alias_id) for old_alias_id in holders)
        current_holders[name] = [new_alias_id]

    return replaced_alias_by_item, supersede_pairs


def report_source_outcomes(
    database: DatabaseConnector,
    requested_items: list[CommitItem],
    batch_items: list[IngestBatchItemRow],
) -> None:
    """Báo ngược cho ingest_sources kết quả THẬT của từng item, nếu nó tới từ
    một nguồn xa (NiFi nhúng source_id/item_index vào attrs — xem
    scripts/bootstrap_nifi.py, "Replace byte content with commit item").

    Item "new"/"duplicate_in_batch"/"duplicate_in_lake" đều nghĩa là ảnh hợp
    lệ đã nằm trong registry — tính là landed. Chỉ "quarantined" là thất
    bại thật. Không báo gì cho item KHÔNG có source_id/item_index — đó là
    browser-upload, không phải nguồn NiFi.

    Đây là lý do 'n_fetched' của một nguồn giờ phản ánh đúng "có ảnh vào
    registry", không phải "NiFi tải byte về máy chủ" — hai việc khác nhau
    (một file .zip toàn CSV vẫn HTTP 200 tải về được, nhưng 0 ảnh hợp lệ).
    """
    for item_index, batch_item in enumerate(batch_items):
        attrs = requested_items[item_index].attrs
        source_id_raw = attrs.get("source_id")
        item_index_raw = attrs.get("item_index")
        if not source_id_raw or item_index_raw in (None, ""):
            continue
        try:
            source_id = UUID(str(source_id_raw))
            source_item_index = int(str(item_index_raw))
        except (ValueError, TypeError):
            continue
        if batch_item.result_status == "quarantined":
            database.mark_source_item_quarantined(
                source_id, source_item_index, batch_item.error or "corrupt"
            )
        else:
            updated_source = database.mark_source_item_landed(source_id, source_item_index)
            maybe_trigger_huggingface_label_source(database, updated_source)


def maybe_trigger_huggingface_label_source(
    database: DatabaseConnector, updated_source: dict[str, object] | None
) -> None:
    """PHA 2: khi nguồn ẢNH huggingface vừa kéo xong (status='done'), tự
    đăng ký một nguồn NHÃN cùng repo — commit_annotation() đòi ảnh đã active
    trong dataset trước khi chấp nhận annotation set tham chiếu tới chúng,
    nên không thể liệt kê/kéo nhãn cùng lúc với ảnh (xem
    storage_api/sources.py::list_huggingface_label_source).

    Idempotent tự nhiên: nếu nguồn nhãn cho (dataset_id, uri) đã tồn tại từ
    lần gọi trước (item cuối của batch trước cũng có thể đã trigger), lần
    gọi lại chỉ tạo thêm một source_id khác trỏ cùng nội dung — vô hại
    nhưng không lý tưởng. Chấp nhận trade-off này vì item cuối cùng landed
    trong một nguồn ảnh chỉ xảy ra đúng một lần theo thiết kế (mỗi item chỉ
    landed_at một lần, WHERE landed_at IS NULL chặn double-mark).
    """
    if updated_source is None or updated_source.get("kind") != "huggingface":
        return
    if updated_source.get("status") != "done":
        return
    uri = str(updated_source["uri"])
    try:
        repo = parse_huggingface_dataset_url(uri)
        label_items = list_huggingface_label_source(repo)
    except Exception:  # noqa: BLE001 — không có nhãn phát hiện được không phải lỗi fatal
        logging.getLogger(__name__).info(
            "no auto-detected label files for Hugging Face source",
            extra={"uri": uri},
        )
        return
    if not label_items:
        return
    database.create_source(
        uuid4(),
        updated_source["dataset_id"],
        "huggingface-labels",
        uri,
        f"{updated_source['source_system']}-labels",
        str(updated_source["created_by"]),
        label_items,
    )


def maybe_auto_freeze(
    s3: S3Connector,
    database: DatabaseConnector,
    iceberg: IcebergConnector,
    dataset_id: UUID,
) -> None:
    """Tự động freeze v1 khi MỌI nguồn NiFi của dataset đã resolve (không
    còn nguồn nào 'ready') — người dùng dán link rồi rời trang, không cần
    quay lại bấm Freeze thủ công.

    Gọi lại nhiều lần vô hại: freeze_version() tự raise ConflictError nếu
    'v1' đã tồn tại, ta nuốt lỗi đó im lặng — đây chính là cơ chế idempotent
    (KHÔNG dùng cờ riêng để đánh dấu "đã tự freeze", để một v1 tạo thủ công
    trước khi nguồn cuối cùng resolve cũng chặn được lần tự động sau).

    Selector CỐ Ý giới hạn dataset_id=dataset_id (không để trống): đây là
    điều kiện để original_split trong db/db_versioning.py::_member_statement
    có giá trị — freeze rộng hơn 1 dataset thì mất khả năng giữ split gốc.

    Yêu cầu "không nhãn/không split thì vẫn freeze v1, KHÔNG tự split" —
    gọi freeze_version() với apply_random_fallback=False: ảnh không mang
    original_split hợp lệ (không tới từ huggingface-parquet, hoặc parquet
    không đoán được split từ tên file/cột) thì cột split để NULL, không
    random-hash 80/10/10 giả như freeze thủ công qua API. Xem
    manifest.py::resolve_split.
    """
    sources = database.sources(dataset_id)
    if not sources or any(source["status"] == "ready" for source in sources):
        return
    dataset = database.dataset(dataset_id)
    if dataset is None:
        return
    created_by = str(sources[0]["created_by"]) if sources else "nifi"
    request = FreezeVersionRequest(
        dataset_name=str(dataset["slug"]),
        dataset_version="v1",
        dataset_id=dataset_id,
        created_by=created_by,
        selector=VersionSelector(dataset_id=dataset_id),
    )
    try:
        freeze_version(s3, database, iceberg, request, apply_random_fallback=False)
    except ConflictError:
        return
    except ValueError:
        # build_manifest() raise ValueError khi selector khớp 0 ảnh active —
        # xảy ra khi mọi item của mọi nguồn đều bị quarantine (0 ảnh hợp lệ
        # nào lọt vào registry). Không có gì để freeze, không phải lỗi cần
        # báo ồn ào ở tầng này.
        return


def run_batch(
    s3: S3Connector,
    database: DatabaseConnector,
    iceberg: IcebergConnector,
    request: IngestCommitRequest,
    workers: int,
    max_bytes: int,
) -> IngestBatchReport:
    database.require_dataset(request.dataset_id)

    # Fast path KHÔNG khoá: batch đã xong từ trước là trường hợp phổ biến
    # nhất (mọi lần gọi lại idempotent của NiFi/client sau khi đã thành
    # công) — không cần trả giá advisory lock cho việc chỉ đọc.
    state = database.batch_state(request.batch_id)
    replay = _replay_if_successful(database, request, state)
    if replay is not None:
        return replay

    # Từ đây trở đi, MỘT connection duy nhất giữ suốt vòng đời request, khoá
    # bằng pg_advisory_lock(batch_id) session-level — request khác cùng
    # batch_id phải đợi tới khi connection này unlock (finally trong
    # acquire_batch_lock) mới được đọc/ghi tiếp. Đây là
    # fix cho race condition đã xác nhận bằng test tái tạo thật: trước đây
    # begin_batch()/commit_batch()/fail_batch() mỗi lệnh tự mở connection
    # riêng, hai request cùng batch_id chạy song song có thể cùng thấy
    # "chưa tồn tại", cùng tự sinh alias_id khác nhau để supersede cùng một
    # alias cũ — request chạy sau bị ForeignKeyViolation. Xem
    # db/ingest_batches.py::acquire_batch_lock.
    with database.acquire_batch_lock(request.batch_id) as connection:
        # Đọc lại TRONG lock: request khác có thể đã hoàn tất batch này
        # trong lúc ta chờ lock (đây chính là race trước đây bị bỏ sót).
        state = database.batch_state_on_connection(connection, request.batch_id)
        replay = _replay_if_successful(database, request, state)
        if replay is not None:
            return replay
        return _run_batch_locked(
            s3, database, iceberg, connection, request, workers, max_bytes
        )


def _replay_if_successful(
    database: DatabaseConnector, request: IngestCommitRequest, state: BatchState | None
) -> IngestBatchReport | None:
    """None nếu batch chưa tồn tại hoặc chưa thành công (caller phải chạy
    tiếp). Trả report nếu đã xong — phát lại nguyên số liệu cũ, idempotent."""
    if state is None:
        return None
    if state.dataset_id != request.dataset_id or state.source_system != request.source_system:
        raise ConflictError(
            "batch_id is already used by another dataset or source: "
            f"batch_id={request.batch_id!r}, dataset_id={state.dataset_id}, "
            f"source_system={state.source_system!r}"
        )
    if state.status != "success":
        return None
    stored_items = database.batch_items(request.batch_id)
    requested_identity = [
        (index, item.landing_key, item.original_name, item.original_path)
        for index, item in enumerate(request.items)
    ]
    stored_identity = [
        (item.item_index, item.landing_key, item.original_name, item.original_path)
        for item in stored_items
    ]
    if stored_identity != requested_identity:
        raise ConflictError(
            "batch_id is already committed with different items or predates item results: "
            f"batch_id={request.batch_id!r}"
        )
    return IngestBatchReport(
        batch_id=request.batch_id,
        status="success",
        n_scanned=state.counters.n_scanned,
        n_new=state.counters.n_new,
        n_dup_in_batch=state.counters.n_dup_in_batch,
        n_dup_in_lake=state.counters.n_dup_in_lake,
        n_corrupt=state.counters.n_corrupt,
        items=[
            IngestItemResult(
                item_index=item.item_index,
                landing_key=item.landing_key,
                original_name=item.original_name,
                original_path=item.original_path,
                status=item.result_status,
                content_sha256=(
                    None if item.content_sha256 is None else item.content_sha256.hex()
                ),
                alias_id=item.alias_id,
                error=item.error,
                replaced_alias_id=item.replaced_alias_id,
            )
            for item in stored_items
        ],
        replayed=True,
    )


def _run_batch_locked(
    s3: S3Connector,
    database: DatabaseConnector,
    iceberg: IcebergConnector,
    connection: Connection,
    request: IngestCommitRequest,
    workers: int,
    max_bytes: int,
) -> IngestBatchReport:
    database.begin_batch_on_connection(
        connection, request.batch_id, request.dataset_id, request.source_system
    )
    # commit RIÊNG ngay tại đây, kết thúc transaction của begin_batch: nếu
    # phần xử lý bên dưới fail và cần connection.rollback() (transaction bị
    # PostgreSQL đưa vào trạng thái aborted), rollback đó chỉ xoá phần việc
    # CHƯA commit — không xoá mất row 'running' vừa ghi, nếu không
    # fail_batch_on_connection() phía dưới sẽ UPDATE một row không tồn tại
    # (0 row ảnh hưởng, im lặng) và batch biến mất khỏi ingest_batches hoàn
    # toàn thay vì mang status='failed'. Xác nhận bằng test thật: batch
    # 'biến mất' đúng như vậy trước khi có dòng commit() này.
    connection.commit()
    try:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="probe") as executor:
            outcomes = list(
                executor.map(
                    lambda pair: prepare_item(s3, pair[0], pair[1], max_bytes),
                    enumerate(request.items),
                )
            )
        prepared = [entry for entry in outcomes if isinstance(entry, PreparedItem)]
        rejected = [entry for entry in outcomes if isinstance(entry, RejectedItem)]

        seen: set[bytes] = set()
        unique: list[PreparedItem] = []
        n_dup_in_batch = 0
        for entry in prepared:
            if entry.content_sha256 in seen:
                n_dup_in_batch += 1
                continue
            seen.add(entry.content_sha256)
            unique.append(entry)

        existing_kinds = database.blob_kinds([entry.content_sha256 for entry in unique])
        kind_conflicts = {
            content_hash
            for content_hash, kind in existing_kinds.items()
            if kind != "image"
        }
        if kind_conflicts:
            rejected.extend(
                RejectedItem(
                    item_index=entry.item_index,
                    item=entry.item,
                    reason="conflict:blob_kind_annotation",
                )
                for entry in prepared
                if entry.content_sha256 in kind_conflicts
            )
        eligible_unique = [
            entry for entry in unique if entry.content_sha256 not in kind_conflicts
        ]
        already_in_lake = {
            content_hash
            for content_hash, kind in existing_kinds.items()
            if kind == "image"
        }
        new_entries = [
            entry for entry in eligible_unique if entry.content_sha256 not in already_in_lake
        ]
        copied, copy_failures = copy_new_content(s3, new_entries, workers)

        if copy_failures:
            rejected.extend(
                RejectedItem(
                    item_index=entry.item_index,
                    item=entry.item,
                    reason=copy_failures[entry.content_sha256],
                )
                for entry in prepared
                if entry.content_sha256 in copy_failures
            )

        ingest_date = datetime.now(UTC).date()
        images = [
            ImageRow(
                content_sha256=entry.content_sha256,
                s3_bucket=s3.bucket,
                s3_key=copied[entry.content_sha256],
                size_bytes=entry.size_bytes,
                mime=entry.probe.mime,
                width=entry.probe.width,
                height=entry.probe.height,
                channels=entry.probe.channels,
                phash64=entry.probe.phash64,
                exif=entry.probe.exif,
                capture_ts=entry.probe.capture_ts,
                ingest_date=ingest_date,
            )
            for entry in new_entries
            if entry.content_sha256 in copied
        ]
        accepted = [
            entry
            for entry in prepared
            if entry.content_sha256 not in copy_failures
            and entry.content_sha256 not in kind_conflicts
        ]
        aliases = [
            AliasRow(
                alias_id=uuid4(),
                content_sha256=entry.content_sha256,
                dataset_id=request.dataset_id,
                source_system=request.source_system,
                original_name=entry.item.original_name,
                original_path=entry.item.original_path,
                landing_key=entry.item.landing_key,
                batch_id=request.batch_id,
                attrs=_alias_attrs(entry.item),
                ingest_date=ingest_date,
            )
            for entry in accepted
        ]
        aliases_by_item = {
            entry.item_index: alias for entry, alias in zip(accepted, aliases, strict=True)
        }
        replaced_alias_by_item, supersede_pairs = resolve_name_replacements(
            database, request.dataset_id, accepted, aliases_by_item
        )
        first_item_by_hash = {entry.content_sha256: entry.item_index for entry in unique}
        rejection_by_item = {entry.item_index: entry.reason for entry in rejected}
        prepared_by_item = {entry.item_index: entry for entry in prepared}
        batch_items = [
            build_batch_item(
                item_index,
                item,
                prepared_by_item,
                rejection_by_item,
                aliases_by_item,
                already_in_lake,
                first_item_by_hash,
                replaced_alias_by_item,
            )
            for item_index, item in enumerate(request.items)
        ]
        counters = BatchCounters(
            n_scanned=len(request.items),
            n_new=len(images),
            n_dup_in_batch=n_dup_in_batch,
            n_dup_in_lake=len(already_in_lake),
            n_corrupt=len(rejected),
        )
        database.commit_batch_on_connection(
            connection,
            request.batch_id,
            images,
            aliases,
            quarantine_rows(s3, request.batch_id, rejected),
            batch_items,
            counters,
            supersede_pairs,
        )
    except Exception as error:
        # rollback THỦ CÔNG bắt buộc trước khi ghi 'failed': nếu lỗi xảy ra
        # giữa commit_batch_on_connection (vd ForeignKeyViolation ở giữa
        # executemany), PostgreSQL đưa transaction vào trạng thái aborted —
        # MỌI lệnh tiếp theo trên CÙNG connection/transaction đó bị từ chối
        # (InFailedSqlTransaction) cho tới khi rollback, kể cả UPDATE status
        # đơn giản của fail_batch_on_connection. Không rollback ở đây sẽ che
        # mất lỗi gốc bằng một lỗi khác khó hiểu hơn.
        connection.rollback()
        database.fail_batch_on_connection(connection, request.batch_id, f"{type(error).__name__}: {error}")
        connection.commit()
        raise

    report_source_outcomes(database, request.items, batch_items)
    maybe_auto_freeze(s3, database, iceberg, request.dataset_id)

    return IngestBatchReport(
        batch_id=request.batch_id,
        status="success",
        n_scanned=counters.n_scanned,
        n_new=counters.n_new,
        n_dup_in_batch=counters.n_dup_in_batch,
        n_dup_in_lake=counters.n_dup_in_lake,
        n_corrupt=counters.n_corrupt,
        items=[
            IngestItemResult(
                item_index=item.item_index,
                landing_key=item.landing_key,
                original_name=item.original_name,
                original_path=item.original_path,
                status=item.result_status,
                content_sha256=(None if item.content_sha256 is None else item.content_sha256.hex()),
                alias_id=item.alias_id,
                error=item.error,
                replaced_alias_id=item.replaced_alias_id,
            )
            for item in batch_items
        ],
    )
