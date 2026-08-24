"""Tách dataset HuggingFace dạng Parquet-only (ảnh nhúng byte trong cột,
không có file ảnh rời) thành ảnh + nhãn COCO trong registry.

Ranh giới với luồng "huggingface"/"huggingface-labels" thường: ở đó NiFi tải
TỪNG FILE ảnh/nhãn rời qua kind="http". Ở đây một item nguồn là NGUYÊN MỘT
file .parquet (có thể trăm MB) chứa hàng nghìn row, mỗi row là một ảnh +
nhãn của nó — NiFi chỉ land nguyên file này vào S3 như một object bình
thường, rồi gọi commit_parquet_source() để server tự mở ra, tách từng row.

Đọc Parquet theo ROW GROUP qua HTTP Range GET (S3Connector.read_range), không
tải nguyên file vào RAM: file 220MB x nhiều dataset chạy song song sẽ làm
tràn RAM nếu đọc trọn.

Chỉ hỗ trợ schema kiểu D4LA (khảo sát thực tế qua
`huggingface.co/datasets/tuandunghcmut/D4LA`):
  image: struct<bytes: binary, path: string>
  file_name: string
  category_ids: list<int32>
  category_names: list<string>
  quads: list<list<float>>          # mỗi quad: 8 số x0,y0,x1,y1,x2,y2,x3,y3
                                      # normalized 0..1, polygon 4 điểm

Schema khác (vd bbox thay vì quads, tên cột khác) KHÔNG được nhận diện —
ảnh vẫn được tách vào registry (có giá trị độc lập với nhãn), nhưng phần
nhãn bị bỏ qua có log rõ lý do thay vì đoán bừa hoặc raise làm hỏng cả
nguồn. Mở rộng thêm schema khác thì thêm nhánh vào _detect_label_columns().
"""

import io
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, BinaryIO
from uuid import UUID, uuid4

import pyarrow.parquet as pq
from PIL import Image

from storage_api.annotation import commit_annotation
from storage_api.database import DatabaseConnector
from storage_api.errors import AnnotationValidationError, ObjectMissingError
from storage_api.iceberg import IcebergConnector
from storage_api.ingest import run_batch
from storage_api.models import AnnotationCommitRequest, CommitItem, IngestCommitRequest
from storage_api.s3 import S3Connector, landing_key
from storage_api.sources import detect_split_from_path

logger = logging.getLogger(__name__)

# Số row gom vào một lần gọi run_batch() — IngestCommitRequest.items giới
# hạn tối đa 1000 (models.py), để dư biên cho gọi lại/hai worker chồng nhau.
BATCH_SIZE = 500

IMAGE_COLUMN_CANDIDATES = ("image", "img")


@dataclass(frozen=True)
class ParquetSplitResult:
    n_rows: int
    n_images_committed: int
    n_images_quarantined: int
    annotation_set_id: UUID | None
    label_skip_reason: str | None


class _S3RangeFile(BinaryIO):
    """File-like đọc [pos, pos+n) qua S3 Range GET — cho phép pyarrow đọc
    footer/schema/row-group của một object S3 mà không tải nguyên file vào
    RAM. Mỗi read() phát một HTTP Range GET riêng tới S3 — pyarrow tự gọi
    seek()+read() theo đúng offset nó cần (footer trước, rồi từng
    row-group), nên không cần buffer nội bộ ở đây."""

    def __init__(self, s3: S3Connector, bucket: str, key: str, size: int) -> None:
        self._s3 = s3
        self._bucket = bucket
        self._key = key
        self._size = size
        self._pos = 0

    def seek(self, offset: int, whence: int = 0) -> int:
        if whence == 0:
            self._pos = offset
        elif whence == 1:
            self._pos += offset
        elif whence == 2:
            self._pos = self._size + offset
        else:
            raise ValueError(f"unsupported whence: {whence!r}")
        return self._pos

    def tell(self) -> int:
        return self._pos

    def read(self, size: int = -1) -> bytes:
        remaining = self._size - self._pos
        length = remaining if size is None or size < 0 else min(size, remaining)
        content = self._s3.read_range(self._bucket, self._key, self._pos, length)
        self._pos += len(content)
        return content

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def writable(self) -> bool:
        return False

    def close(self) -> None:
        pass

    @property
    def closed(self) -> bool:
        return False


def _open_parquet_file(s3: S3Connector, bucket: str, key: str) -> pq.ParquetFile:
    size = s3.object_size(bucket, key)
    handle = _S3RangeFile(s3, bucket, key, size)
    return pq.ParquetFile(handle)


def _detect_image_column(schema_names: list[str]) -> str | None:
    for candidate in IMAGE_COLUMN_CANDIDATES:
        if candidate in schema_names:
            return candidate
    return None


def _detect_split_from_filename(original_name: str | None) -> str | None:
    """Đoán split gốc (train/val/test) từ quy ước đặt tên file HuggingFace
    kiểu 'train-00002-of-00010.parquet', 'test-00001-of-00003.parquet',
    'validation-00000-of-00001.parquet'. Dùng lại đúng bảng mẫu với
    detect_split_from_path() trong sources.py (đoán từ archive .zip/.tar) —
    xem đó để biết nguồn gốc/lý do của SPLIT_NAME_PATTERNS. Trả None nếu
    không khớp mẫu nào (freeze_version khi đó tự quyết theo
    apply_random_fallback, xem manifest.py::resolve_split)."""
    return detect_split_from_path(original_name)


def _detect_label_columns(schema_names: list[str]) -> tuple[str, str, str] | None:
    """Trả (category_ids_col, category_names_col, quads_col) nếu schema
    khớp kiểu D4LA, None nếu không đủ cột để build nhãn — caller khi đó bỏ
    qua phần nhãn thay vì đoán bừa."""
    names = set(schema_names)
    if {"category_ids", "category_names", "quads"} <= names:
        return "category_ids", "category_names", "quads"
    return None


def _quad_to_bbox(quad: list[float], width: int, height: int) -> list[float]:
    xs = [quad[index] * width for index in range(0, 8, 2)]
    ys = [quad[index] * height for index in range(1, 8, 2)]
    x_min, x_max = min(xs), max(xs)
    y_min, y_max = min(ys), max(ys)
    return [x_min, y_min, x_max - x_min, y_max - y_min]


def _quad_to_segmentation(quad: list[float], width: int, height: int) -> list[float]:
    points: list[float] = []
    for index in range(0, 8, 2):
        points.append(quad[index] * width)
        points.append(quad[index + 1] * height)
    return points


@dataclass(frozen=True)
class _PreparedRow:
    item: CommitItem
    row: dict[str, Any]
    width: int
    height: int


def _prepare_row(
    s3: S3Connector,
    source_system: str,
    image_column: str,
    split_column: str | None,
    file_split: str | None,
    moment: datetime,
    row: dict[str, Any],
) -> _PreparedRow | None:
    """Decode để lấy width/height + land byte ảnh lên S3 — CHẠY SONG SONG
    qua ThreadPoolExecutor (decode PIL + PUT S3 đều là việc có thể chồng
    lấp: PIL nhả GIL lúc decode, PUT là I/O mạng). Đây từng là nút thắt lớn
    nhất của toàn pipeline khi chạy tuần tự — một file .parquet chứa hàng
    nghìn ảnh scan tài liệu độ phân giải cao, decode+PUT lần lượt trên một
    luồng mất hàng phút cho một row-group. Trả None nếu row không dùng
    được (thiếu ảnh/file_name) — caller đếm vào n_quarantined.

    split gắn vào CommitItem.attrs["split"] — ưu tiên cột 'split' TRONG
    row (đáng tin nhất, mỗi ảnh tự khai) nếu schema có, không thì dùng
    file_split suy từ TÊN FILE .parquet (mọi ảnh trong cùng file dùng
    chung). Không có cả hai thì để trống — freeze_version() tự random-hash
    split cho ảnh này như hành vi cũ (xem manifest.py::assign_split)."""
    image_field = row.get(image_column)
    file_name = row.get("file_name")
    if not isinstance(image_field, dict) or not file_name:
        return None
    image_bytes = image_field.get("bytes")
    if not image_bytes:
        return None
    try:
        with Image.open(io.BytesIO(image_bytes)) as decoded:
            width, height = decoded.size
    except Exception:  # noqa: BLE001 — ảnh hỏng để prepare_item() trong run_batch() quarantine đúng lý do, ở đây chỉ cần placeholder không crash
        width, height = 1, 1
    key = landing_key(s3.raw_root, source_system, str(file_name), moment, uuid4().hex)
    s3.put_landing(key, image_bytes, "application/octet-stream")
    row_split = row.get(split_column) if split_column else None
    split = str(row_split) if row_split else file_split
    attrs = {"split": split} if split else {}
    return _PreparedRow(
        item=CommitItem(landing_key=key, original_name=str(file_name), attrs=attrs),
        row=row,
        width=width,
        height=height,
    )


def commit_parquet_source(
    s3: S3Connector,
    database: DatabaseConnector,
    iceberg: IcebergConnector,
    dataset_id: UUID,
    source_system: str,
    landing_key_value: str,
    created_by: str,
    workers: int,
    max_image_bytes: int,
    max_annotation_bytes: int,
    source_id: UUID,
    item_index: int,
    original_name: str | None = None,
) -> ParquetSplitResult:
    database.require_dataset(dataset_id)
    try:
        parquet_file = _open_parquet_file(s3, s3.bucket, landing_key_value)
    except ObjectMissingError:
        raise
    except Exception as error:  # noqa: BLE001 — file hỏng/không phải parquet là dữ liệu, không phải crash
        raise AnnotationValidationError(
            f"could not open parquet file: landing_key={landing_key_value!r}, "
            f"{type(error).__name__}: {error}"
        ) from error

    schema_names = parquet_file.schema_arrow.names
    image_column = _detect_image_column(schema_names)
    if image_column is None:
        raise AnnotationValidationError(
            f"parquet file has no recognizable image column: landing_key={landing_key_value!r}, "
            f"columns={schema_names!r}"
        )
    split_column = "split" if "split" in schema_names else None
    file_split = _detect_split_from_filename(original_name)
    label_columns = _detect_label_columns(schema_names)
    label_skip_reason = None
    if label_columns is None:
        label_skip_reason = (
            f"no recognized label columns in schema (need category_ids, category_names, "
            f"quads): columns={schema_names!r}"
        )
        logger.info(
            "skipping label extraction for parquet source",
            extra={"landing_key": landing_key_value, "reason": label_skip_reason},
        )
    columns = [image_column, "file_name"]
    if label_columns is not None:
        columns.extend(label_columns)
    if split_column is not None:
        columns.append(split_column)
    columns = [name for name in dict.fromkeys(columns) if name in schema_names]
    if "file_name" not in schema_names:
        raise AnnotationValidationError(
            f"parquet file has no 'file_name' column: landing_key={landing_key_value!r}, "
            f"columns={schema_names!r}"
        )

    moment = datetime.now(UTC)
    n_committed = 0
    n_quarantined = 0
    coco_images: list[dict[str, Any]] = []
    coco_annotations: list[dict[str, Any]] = []
    coco_categories: dict[int, str] = {}
    committed_assets: set[str] = set()
    next_image_id = 1
    next_annotation_id = 1

    row_group_count = parquet_file.metadata.num_row_groups
    for group_index in range(row_group_count):
        table = parquet_file.read_row_group(group_index, columns=columns)
        rows = table.to_pylist()
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="parquet-row") as executor:
            row_results = list(
                executor.map(
                    lambda row: _prepare_row(
                        s3, source_system, image_column, split_column, file_split, moment, row
                    ),
                    rows,
                )
            )
        n_quarantined += sum(1 for result in row_results if result is None)
        prepared_rows = [result for result in row_results if result is not None]
        batch_items = [prepared.item for prepared in prepared_rows]
        batch_row_meta = [prepared.row for prepared in prepared_rows]
        batch_dimensions = [(prepared.width, prepared.height) for prepared in prepared_rows]

        if not batch_items:
            continue

        for start in range(0, len(batch_items), BATCH_SIZE):
            chunk_items = batch_items[start : start + BATCH_SIZE]
            chunk_meta = batch_row_meta[start : start + BATCH_SIZE]
            chunk_dims = batch_dimensions[start : start + BATCH_SIZE]
            report = run_batch(
                s3,
                database,
                iceberg,
                IngestCommitRequest(
                    batch_id=f"parquet-{landing_key_value}-{group_index}-{start}",
                    dataset_id=dataset_id,
                    source_system=source_system,
                    items=chunk_items,
                ),
                workers,
                max_image_bytes,
            )
            for item_result, row, (width, height) in zip(
                report.items, chunk_meta, chunk_dims, strict=True
            ):
                if item_result.status == "quarantined":
                    n_quarantined += 1
                    continue
                n_committed += 1
                if label_columns is None or item_result.content_sha256 is None:
                    continue
                committed_assets.add(item_result.content_sha256)
                ids_col, names_col, quads_col = label_columns
                category_ids = row.get(ids_col) or []
                category_names = row.get(names_col) or []
                quads = row.get(quads_col) or []
                image_id = next_image_id
                next_image_id += 1
                coco_images.append({"id": image_id, "file_name": item_result.original_name})
                for category_id, category_name, quad in zip(
                    category_ids, category_names, quads, strict=False
                ):
                    if not isinstance(quad, list) or len(quad) != 8:
                        continue
                    coco_categories[int(category_id)] = str(category_name)
                    coco_annotations.append(
                        {
                            "id": next_annotation_id,
                            "image_id": image_id,
                            "category_id": int(category_id),
                            "bbox": _quad_to_bbox(quad, width, height),
                            "segmentation": [_quad_to_segmentation(quad, width, height)],
                            "iscrowd": 0,
                        }
                    )
                    next_annotation_id += 1

    annotation_set_id: UUID | None = None
    if label_columns is not None and coco_images and coco_annotations:
        coco_document = {
            "images": coco_images,
            "annotations": coco_annotations,
            "categories": [
                {"id": category_id, "name": name} for category_id, name in sorted(coco_categories.items())
            ],
        }
        coco_bytes = json.dumps(coco_document).encode("utf-8")
        coco_key = landing_key(
            s3.raw_root, f"{source_system}-labels", "labels.coco.json", moment, uuid4().hex
        )
        s3.put_landing(coco_key, coco_bytes, "application/json")
        # original_name PHẢI riêng cho từng ITEM nguồn (source_id + item_index,
        # KHÔNG dùng chung "labels.coco.json" cho mọi file, và KHÔNG khoá
        # theo landing_key_value — landing key đổi random mỗi lần NiFi land
        # lại cùng một item, xem "Build landing key" trong bootstrap_nifi.py
        # dùng ${uuid}). commit_annotation() suy ra supersedes từ
        # original_name TRÙNG trong cùng dataset+task (xem
        # annotation.py::active_sibling_annotation_set), rồi gộp COCO cũ+mới
        # qua coco_merge.merge_coco() — merge đó chỉ đúng khi "mới" là bản
        # sửa của CÙNG một file gốc. 13 file .parquet khác nhau tự đánh
        # image_id độc lập nên gộp nhầm giữa chúng làm coco_merge không thể
        # tái phân giải tham chiếu ảnh — xác nhận bằng test thật: 2 item
        # quarantine với lỗi "merged COCO content could not be re-parsed" dù
        # ảnh của chúng đã landed vào registry đúng, chỉ vì trùng
        # original_name="labels.coco.json" giữa các FILE KHÁC NHAU. Khoá
        # theo (source_id, item_index) — mã hoá duy nhất cho MỘT item nguồn,
        # ổn định qua mọi lần retry của CHÍNH item đó (nên retry vẫn merge
        # hợp lý, coi là sửa lại) nhưng không bao giờ đụng item khác.
        original_name = f"labels-{source_id}-{item_index}.coco.json"
        commit_request = AnnotationCommitRequest(
            annotation_set_id=uuid4(),
            dataset_id=dataset_id,
            task="object-detection",
            annotation_format="coco",
            media_type="application/json",
            source_system=f"{source_system}-labels",
            original_name=original_name,
            landing_key=coco_key,
            created_by=created_by,
            assets=sorted(committed_assets),
            metadata={"auto_detected": True, "source": "huggingface-parquet"},
        )
        result = commit_annotation(s3, database, commit_request, max_annotation_bytes)
        annotation_set_id = result.annotation_set.annotation_set_id
    elif label_columns is not None:
        label_skip_reason = "no rows produced usable quad annotations"

    return ParquetSplitResult(
        n_rows=n_committed + n_quarantined,
        n_images_committed=n_committed,
        n_images_quarantined=n_quarantined,
        annotation_set_id=annotation_set_id,
        label_skip_reason=label_skip_reason,
    )
