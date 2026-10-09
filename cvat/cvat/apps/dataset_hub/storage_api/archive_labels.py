"""Rút file NHÃN khỏi archive đã land, đưa vào annotation set.

Vế còn thiếu của archive_stream.py. File đó rút ẢNH và bỏ qua mọi thứ khác —
đúng cho phần việc của nó, nhưng với một bộ dữ liệu OCR thì phần bị bỏ qua
chính là phần giá trị nhất.

Đo trên MonkeyDoc v2 (`ar.tar.zst`, 68 GB):

    ar/html.json   1,46 GiB   nhãn bảng dạng HTML
    ar/otsl.json   1,16 GiB   nhãn bảng dạng OTSL
    … rồi mới tới ~1 triệu ảnh .png

2,6 GiB nhãn nằm TRƯỚC byte ảnh đầu tiên. Không có file này thì kéo về 68 GB
để lấy 1 triệu ảnh OCR không có một ground truth nào.

Ba ràng buộc định hình thiết kế:

1. **Không nạp cả file vào RAM.** commit_annotation() gọi
   read_annotation_landing() đọc trọn file, và MAX_ANNOTATION_BYTES là 256 MiB
   — nhỏ hơn 1,46 GiB tới 6 lần. Nên ở đây phải đọc theo DÒNG và ghi ra
   landing theo dòng, không bao giờ giữ quá một buffer.

2. **Định dạng gốc là JSON array, đích là JSONL.** Nguồn xuống dòng sau mỗi
   phần tử nên đọc theo dòng được, nhưng mỗi dòng còn dấu phẩy đuôi và có
   `[`/`]` bọc ngoài. Chuyển sang JSONL thật (một object mỗi dòng, không dấu
   phẩy) vừa hợp từ vựng `image-text-to-text` + `jsonl`, vừa khiến
   annotation_match.py đọc được.

3. **Đường dẫn trong nhãn có TIỀN TỐ mà ảnh không có.** Nhãn ghi
   `MonkeyDocv2/synth40m/table/ar/semantic/000/x.png`, còn ảnh land theo đường
   dẫn trong archive là `ar/semantic/000/x.png`. Đã đo bằng
   resolve_asset_references() trên dữ liệu thật: dạng đầy đủ TRƯỢT, dạng
   trong-archive KHỚP, tên trần thì MƠ HỒ (ba nhánh semantic/
   semantic_complex/nonsemantic dùng chung dãy số). Nên phải cắt tiền tố, và
   cắt theo hậu tố chung chứ không hardcode chuỗi.
"""

from __future__ import annotations

import hashlib
import json
import logging
import zipfile
from collections.abc import Iterator
from typing import Any

logger = logging.getLogger(__name__)

# Đuôi của entry được coi là file nhãn. Hẹp có chủ đích: một archive chứa đủ
# thứ (README, LICENSE, .txt lặt vặt), và mỗi entry đọc nhầm là một lần ghi
# thừa lên S3.
LABEL_SUFFIXES = (".json", ".jsonl")

# Trần cho MỘT file nhãn. 4 GiB đủ cho html.json 1,46 GiB và otsl.json
# 1,16 GiB, đồng thời chặn một tar hỏng khai size khổng lồ ở header.
# KHÔNG dùng MAX_ANNOTATION_BYTES (256 MiB) vì đường này streaming — trần đó
# sinh ra cho commit_annotation(), nơi cả file phải nằm trong RAM.
MAX_LABEL_BYTES = 4 * 1024 * 1024 * 1024

# Đọc/ghi theo khối. Cùng bậc với READ_CHUNK_BYTES của archive_stream.
CHUNK_BYTES = 8 * 1024 * 1024

# Quét thêm bao nhiêu entry sau file nhãn CUỐI CÙNG rồi mới dừng.
#
# Không có ngưỡng này thì phải quét trọn archive để chắc không bỏ sót — với
# 68 GB là ~23 phút mỗi lượt, gần hết trong đó chỉ để đi qua ảnh. Dừng ngay
# sau file nhãn ĐẦU TIÊN thì sai: bộ đang chạy có HAI file nhãn liền nhau
# (html.json rồi otsl.json), dừng sớm sẽ mất nửa số nhãn.
#
# 2.000 entry × 75 kB (cỡ ảnh trung bình đo thật) ≈ 150 MB — rẻ so với 68 GB,
# mà đủ rộng để bắt một file nhãn nằm xen giữa vài trăm ảnh.
#
# Đặt 0 để tắt hẳn: quét trọn archive như cũ. Dùng khi archive có bố cục lạ,
# ví dụ nhãn rải đều cuối file.
LABEL_LOOKAHEAD_ENTRIES = 2000

# Khoá chứa danh sách ảnh của một record. `images` (số nhiều) là dạng của bộ
# đa phương thức instruction-tuning; `image`/`file_name` là dạng một-ảnh.
# Giữ khớp với IMAGE_KEYS của annotation_match.py.
IMAGE_KEYS = ("images", "image", "file_name", "filename", "image_path")


class ArchiveLabelError(RuntimeError):
    """File nhãn không đọc được; caller quyết định bỏ qua hay báo lỗi."""


def is_label_entry(path: str) -> bool:
    return path.lower().endswith(LABEL_SUFFIXES)


def _strip_prefix(reference: str, archive_paths: set[str]) -> str | None:
    """Cắt tiền tố của một tham chiếu để khớp đường dẫn trong archive.

    Nhãn ghi `MonkeyDocv2/synth40m/table/ar/semantic/000/x.png`; ảnh land theo
    `ar/semantic/000/x.png`. So chuỗi tuyệt đối cho khớp 0 — đã đo thật.

    Cắt theo HẬU TỐ CHUNG chứ không hardcode tiền tố: mỗi bộ dữ liệu có tiền
    tố riêng, và hardcode nghĩa là bộ sau lại phải sửa code. Thử từng vị trí
    '/' từ trái sang, lấy hậu tố đầu tiên có mặt thật trong archive.
    """
    if reference in archive_paths:
        return reference
    parts = reference.split("/")
    for index in range(1, len(parts)):
        candidate = "/".join(parts[index:])
        if candidate in archive_paths:
            return candidate
    return None


def _record_references(record: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for key in IMAGE_KEYS:
        value = record.get(key)
        if isinstance(value, str):
            out.append(value)
        elif isinstance(value, list):
            out.extend(item for item in value if isinstance(item, str))
    return out


def iter_json_array_records(stream: Any) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield (dòng JSONL đã chuẩn hoá, record đã parse) cho từng phần tử.

    Nguồn là một JSON array xuống dòng sau mỗi phần tử:

        [
        {"messages": […], "images": ["…"]},
        {"messages": […], "images": ["…"]}
        ]

    Đọc theo DÒNG, không dùng json.load() trên cả file: cả file là 1,46 GiB.
    Dòng hỏng được BỎ QUA chứ không làm chết cả lượt — một record lỗi trong
    một triệu record không đáng để mất toàn bộ nhãn.
    """
    for raw in stream:
        line = raw.strip() if isinstance(raw, str) else raw.decode("utf-8", "replace").strip()
        if not line or line in ("[", "]"):
            continue
        if line.endswith(","):
            line = line[:-1]
        if not line.startswith("{"):
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            yield line, record


def rewrite_references(
    record: dict[str, Any], archive_paths: set[str]
) -> tuple[dict[str, Any], int, int]:
    """Đổi mọi tham chiếu ảnh sang đường dẫn trong archive.

    Trả về (record đã sửa, số khớp, số trượt). Tham chiếu không khớp được giữ
    NGUYÊN chứ không xoá: mất nó là mất dấu vết để điều tra, còn giữ lại thì
    resolve_asset_references() chỉ đơn giản không phân giải được nó.
    """
    matched = missed = 0
    updated = dict(record)
    for key in IMAGE_KEYS:
        value = record.get(key)
        if isinstance(value, str):
            fixed = _strip_prefix(value, archive_paths)
            if fixed is None:
                missed += 1
            else:
                matched += 1
                updated[key] = fixed
        elif isinstance(value, list):
            new_list: list[Any] = []
            for item in value:
                if not isinstance(item, str):
                    new_list.append(item)
                    continue
                fixed = _strip_prefix(item, archive_paths)
                if fixed is None:
                    missed += 1
                    new_list.append(item)
                else:
                    matched += 1
                    new_list.append(fixed)
            updated[key] = new_list
    return updated, matched, missed


def extract_labels_to_landing(
    s3: Any,
    database: Any,
    dataset_id: Any,
    source_system: str,
    archive_key: str,
    open_stream: Any,
    lookahead_entries: int = LABEL_LOOKAHEAD_ENTRIES,
) -> list[dict[str, Any]]:
    """Rút mọi file nhãn khỏi archive, ghi ra landing dưới dạng JSONL.

    Trả về danh sách mô tả từng file đã ghi: {name, landing_key, records,
    matched, missed, assets}.

    Chạy ở LƯỢT RIÊNG sau khi ảnh đã bung xong, không gộp vào
    unpack_archive_to_dataset(). Lý do là thứ tự trong tar: nhãn nằm TRƯỚC
    ảnh, nhưng muốn cắt tiền tố đường dẫn thì phải biết ảnh land theo đường
    dẫn nào — mà lúc đọc nhãn thì chưa có ảnh nào. Đọc `original_path` từ DB
    sau khi bung xong là cách duy nhất có đủ thông tin.

    Giá phải trả: đọc archive thêm một lượt. Chấp nhận được vì đọc từ S3 nội
    bộ rẻ hơn nhiều bậc so với tải lại từ nguồn, và chỉ chạy một lần cho mỗi
    archive.
    """
    # Nạp TOÀN BỘ đường dẫn ảnh vào một set. Đo thật trên bộ đang chạy:
    # 690.623 đường dẫn (trung bình 39 ký tự) tốn 154 MiB, tức ~223 MiB cho
    # một triệu. Cùng bậc với large_file_workers × part_bytes (256 MiB) mà hệ
    # vốn đã dùng, nên chấp nhận được.
    #
    # Đổi lại là _strip_prefix() tra O(1) cho mỗi tham chiếu. Cách còn lại —
    # hỏi DB từng tham chiếu — là một triệu round-trip cho một file nhãn.
    known = database.archive_image_paths(dataset_id)
    if not known:
        raise ArchiveLabelError(
            f"dataset chưa có ảnh nào để nối nhãn: dataset_id={dataset_id}"
        )

    written: list[dict[str, Any]] = []
    tar = open_stream()
    since_last_label = 0
    while True:
        # Dừng sớm khi đã có nhãn và đi qua đủ xa mà không thấy thêm. Xem
        # LABEL_LOOKAHEAD_ENTRIES. Kiểm TRƯỚC next() để không đọc thừa một
        # entry nữa sau khi đã quyết định dừng.
        if (
            written
            and lookahead_entries > 0
            and since_last_label >= lookahead_entries
        ):
            logger.info(
                "dừng quét sớm: không thấy file nhãn nào nữa",
                extra={
                    "entries_since_last_label": since_last_label,
                    "labels_found": len(written),
                },
            )
            break
        member = tar.next()
        if member is None:
            break
        since_last_label += 1
        # GIẢI PHÓNG TarInfo đã duyệt. tarfile giữ MỌI entry đã đọc
        # trong tar.members — kể cả chế độ stream, kể cả entry đã bỏ qua.
        # Với archive 1 triệu entry đó là ~1 GB rò rỉ, tăng đều suốt lượt
        # chạy (đo thật: +152 MB mỗi 3 phút).
        #
        # Chỉ an toàn vì cả hai vòng lặp ở đây đọc TUẦN TỰ MỘT LƯỢT và
        # không bao giờ tra lại entry cũ — getmember()/extractfile(tên)
        # sẽ hỏng nếu dùng sau khi xoá.
        tar.members.clear()
        if not member.isfile() or not is_label_entry(member.name):
            continue
        if member.size > MAX_LABEL_BYTES:
            logger.warning(
                "bỏ qua file nhãn quá lớn",
                extra={"entry_name": member.name, "entry_size": member.size},
            )
            continue
        handle = tar.extractfile(member)
        if handle is None:
            continue
        written.append(
            _stream_one_label(s3, source_system, archive_key, member.name, handle, known)
        )
        since_last_label = 0
    return written


def _stream_one_label(
    s3: Any,
    source_system: str,
    archive_key: str,
    name: str,
    handle: Any,
    known: set[str],
) -> dict[str, Any]:
    """Đọc một file nhãn theo dòng, ghi JSONL ra landing bằng multipart.

    Multipart chứ không put_object(): put_object cần cả nội dung trong RAM,
    mà html.json là 1,46 GiB. Multipart cho phép đẩy từng phần rồi giải phóng,
    nên bộ nhớ đỉnh là một phần (~8 MiB) chứ không phải cả file.
    """
    import hashlib

    from storage_api.s3 import landing_key

    token = hashlib.sha256(f"{archive_key}\x00{name}".encode()).hexdigest()[:32]
    key = landing_key(
        s3.raw_root, source_system, name.rsplit("/", 1)[-1] + "l",
        _label_moment(archive_key), token,
    )

    upload_id = s3.create_multipart(s3.bucket, key, "application/x-ndjson")
    etags: list[tuple[int, str]] = []
    buffer = bytearray()
    part = 1
    records = matched = missed = 0
    assets: set[str] = set()
    try:
        for _line, record in iter_json_array_records(handle):
            fixed, hit, miss = rewrite_references(record, known)
            records += 1
            matched += hit
            missed += miss
            assets.update(_record_references(fixed))
            buffer += json.dumps(fixed, ensure_ascii=False).encode() + b"\n"
            if len(buffer) >= CHUNK_BYTES:
                etags.append((part, s3.upload_part(s3.bucket, key, upload_id, part, bytes(buffer))))
                part += 1
                buffer = bytearray()
        if buffer or part == 1:
            etags.append((part, s3.upload_part(s3.bucket, key, upload_id, part, bytes(buffer))))
        s3.complete_multipart(s3.bucket, key, upload_id, etags)
    except BaseException:
        s3.abort_multipart(s3.bucket, key, upload_id)
        raise

    logger.info(
        "đã rút nhãn ra landing",
        extra={"entry_name": name, "records": records, "matched": matched, "missed": missed},
    )
    return {
        "name": name,
        "landing_key": key,
        "records": records,
        "matched": matched,
        "missed": missed,
        "assets": sorted(assets),
    }


def _label_moment(archive_key: str):
    """Ngày cho landing key, suy từ archive key — cùng lý lẽ tất định như
    _archive_moment() trong archive_stream.py."""
    from datetime import UTC, datetime

    for segment in archive_key.split("/"):
        if segment.startswith("dt="):
            try:
                return datetime.fromisoformat(segment[3:]).replace(tzinfo=UTC)
            except ValueError:
                break
    return datetime.now(UTC)


def extract_labels_from_archive(
    s3: Any,
    database: Any,
    dataset_id: Any,
    source_system: str,
    archive_key: str,
    max_annotation_bytes: int,
    created_by: str,
) -> list[dict[str, Any]]:
    """Rút nhãn khỏi archive rồi đăng ký thành annotation set.

    Đây là hàm mà large_file_worker gọi. Nó nối ba việc: mở lại archive, ghi
    JSONL ra landing (streaming), rồi tạo annotation set trỏ tới file đó.

    KHÔNG dùng commit_annotation(): hàm đó gọi read_annotation_landing() đọc
    TRỌN file vào RAM và chặn ở MAX_ANNOTATION_BYTES (256 MiB). html.json thật
    là 1,46 GiB — gấp 6 lần trần đó. Ở đây nội dung không bao giờ nằm trọn
    trong bộ nhớ, nên phải đi thẳng xuống commit_annotation_set() với
    content_sha256 và s3_key đã tính trong lúc ghi.
    """
    if archive_key.lower().endswith(".zip"):
        return _extract_labels_from_zip(
            s3,
            database,
            dataset_id,
            source_system,
            archive_key,
            max_annotation_bytes,
            created_by,
        )

    from storage_api.archive_stream import _open_tar_stream, _S3SequentialReader
    from storage_api.models import AnnotationCommitRequest

    size = s3.object_size(s3.bucket, archive_key)

    def open_stream():
        return _open_tar_stream(
            _S3SequentialReader(s3, s3.bucket, archive_key, size), archive_key
        )

    written = extract_labels_to_landing(
        s3, database, dataset_id, source_system, archive_key, open_stream
    )

    out: list[dict[str, Any]] = []
    for entry in written:
        resolved, ambiguous, _total = database.resolve_asset_references(
            dataset_id, set(entry["assets"])
        )
        if ambiguous or set(entry["assets"])-resolved.keys():
            raise ArchiveLabelError(f"Archive label references must resolve uniquely: entry={entry['name']}, ambiguous={ambiguous[:20]}, missing={sorted(set(entry['assets'])-resolved.keys())[:20]}")
        asset_hashes = [bytes.fromhex(value) for value in set(resolved.values())]

        # annotation_set_id TẤT ĐỊNH theo (archive, tên file nhãn): chạy lại
        # cùng archive cho ra cùng id, nên lần hai không nhân đôi set. Cùng lý
        # lẽ với _entry_token() của archive_stream.py.
        set_id = _deterministic_set_id(archive_key, entry["name"])
        request = AnnotationCommitRequest(
            annotation_set_id=set_id,
            dataset_id=dataset_id,
            task="image-text-to-text",
            annotation_format="jsonl",
            media_type="application/x-ndjson",
            source_system=source_system,
            original_name=entry["name"].rsplit("/", 1)[-1] + "l",
            original_path=entry["name"],
            landing_key=entry["landing_key"],
            created_by=created_by,
            # RỖNG có chủ đích. AnnotationCommitRequest.assets chặn ở 10.000
            # phần tử — đúng cho client gửi JSON qua HTTP, nhưng đường này là
            # worker nội bộ và một file nhãn ở đây có tới 1.000.000 tham
            # chiếu. Đã nổ thật ở lượt chạy đầu:
            #   "List should have at most 10000 items, not 1000000"
            #
            # Danh sách hash THẬT đi thẳng qua tham số `assets` của
            # commit_annotation_set() bên dưới, nơi không có trần nào — DB chỉ
            # có bảng nối annotation_set_assets, không ràng buộc số lượng.
            # Request model ở đây chỉ còn vai trò mang metadata mô tả.
            assets=[],
            metadata={
                "archive_key": archive_key,
                "records": entry["records"],
                "references_matched": entry["matched"],
                "references_missed": entry["missed"],
                "assets_linked": len(asset_hashes),
            },
        )
        from storage_api.annotation_normalize import normalized_identifier
        from storage_api.normalization_models import AnnotationArtifact
        from storage_api.stream_normalize import normalize_large_jsonl
        canonical_id = normalized_identifier(set_id)
        if database.annotation_set_metadata(canonical_id) is not None:
            out.append({**entry,"annotation_set_id":str(canonical_id),"replayed":True})
            continue
        digest,total = _digest_of(s3,entry["landing_key"])
        source = AnnotationArtifact(request,digest,s3.bucket,entry["landing_key"],total,asset_hashes,"pending")
        canonical = normalize_large_jsonl(s3,database,source,resolved)
        if database.annotation_set_metadata(set_id) is None:
            database.commit_annotation_artifacts([source,canonical])
        else:
            database.commit_annotation_artifacts([canonical])
        out.append({**entry,"annotation_set_id":str(canonical_id),"assets_linked":len(asset_hashes)})
    return out


def _extract_labels_from_zip(
    s3: Any,
    database: Any,
    dataset_id: Any,
    source_system: str,
    archive_key: str,
    max_annotation_bytes: int,
    created_by: str,
) -> list[dict[str, Any]]:
    from storage_api.annotation_auto import ANNOTATION_FORMAT_MEDIA_TYPE, commit_auto_label
    from storage_api.archive import MAX_ENTRIES, safe_entry_name
    from storage_api.models import AutoLabelCommitRequest
    from storage_api.parquet_split import _S3RangeFile
    from storage_api.s3 import landing_key
    from storage_api.sources import detect_annotation_format

    archive_size = s3.object_size(s3.bucket, archive_key)
    handle = _S3RangeFile(s3, s3.bucket, archive_key, archive_size)
    try:
        archive = zipfile.ZipFile(handle)
    except zipfile.BadZipFile as error:
        raise ArchiveLabelError(
            f"invalid zip archive while extracting labels: key={archive_key!r}, error={error}"
        ) from error
    results: list[dict[str, Any]] = []
    with archive:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        if len(infos) > MAX_ENTRIES:
            raise ArchiveLabelError(
                f"zip has too many entries: entries={len(infos)}, limit={MAX_ENTRIES}"
            )
        for info in infos:
            name = safe_entry_name(info.filename)
            if name is None:
                continue
            annotation_format = detect_annotation_format(name)
            if annotation_format is None:
                continue
            if info.file_size > max_annotation_bytes:
                logger.warning(
                    "zip label candidate exceeds annotation limit",
                    extra={"entry_name": name, "entry_size": info.file_size},
                )
                continue
            with archive.open(info) as entry:
                content = entry.read(max_annotation_bytes + 1)
            if len(content) > max_annotation_bytes:
                raise ArchiveLabelError(
                    f"zip label entry exceeds limit while reading: entry={name!r}"
                )
            token = hashlib.sha256(f"{archive_key}\x00{name}\x00label".encode()).hexdigest()[:32]
            key = landing_key(
                s3.raw_root,
                source_system,
                name.rsplit("/", 1)[-1],
                _label_moment(archive_key),
                token,
            )
            media_type = ANNOTATION_FORMAT_MEDIA_TYPE.get(
                annotation_format, "application/octet-stream"
            )
            s3.put_landing(key, content, media_type)
            result = commit_auto_label(
                s3,
                database,
                AutoLabelCommitRequest(
                    dataset_id=dataset_id,
                    source_system=source_system,
                    original_name=name,
                    landing_key=key,
                    created_by=created_by,
                ),
                max_annotation_bytes,
                "pending",
            )
            results.append(
                {
                    "name": name,
                    "annotation_format": annotation_format,
                    "status": result.status,
                    "annotation_set_id": (
                        None if result.annotation_set_id is None else str(result.annotation_set_id)
                    ),
                    "reason": result.reason,
                }
            )
    return results


def _deterministic_set_id(archive_key: str, name: str):
    """annotation_set_id TẤT ĐỊNH theo (archive, tên file nhãn).

    Chạy lại cùng archive phải cho cùng id, nếu không lần hai sẽ tạo set thứ
    hai cho đúng một file nhãn. Cùng lý lẽ với _entry_token() của
    archive_stream.py, chỉ khác kiểu trả về.
    """
    import hashlib
    import uuid

    digest = hashlib.sha256(f"{archive_key}\x00{name}".encode()).hexdigest()
    return uuid.UUID(digest[:32])


def _digest_of(s3: Any, key: str) -> tuple[bytes, int]:
    """SHA-256 + kích thước của một object, đọc THEO KHỐI.

    Không dùng read_object(): file nhãn tới hàng GiB, mà băm chỉ cần từng khối
    đi qua chứ không cần cả file trong RAM cùng lúc.
    """
    import hashlib

    digest = hashlib.sha256()
    total = s3.object_size(s3.bucket, key)
    offset = 0
    while offset < total:
        chunk = s3.read_range(s3.bucket, key, offset, min(CHUNK_BYTES, total - offset))
        if not chunk:
            break
        digest.update(chunk)
        offset += len(chunk)
    return digest.digest(), total
