"""Đối chiếu file nhãn với ảnh thật trong bộ dữ liệu.

Vì sao cần: `assets` trong request là do CLIENT khai. Nếu manifest sai thì link
sai mà không có gì phát hiện — annotation set trỏ vào những ảnh chẳng liên quan
gì tới nội dung file nhãn. Module này mở file ra đọc xem nó THỰC SỰ nhắc tới
những ảnh nào, rồi so với ảnh đang có trong bộ.

Nguyên tắc: chỉ đọc đủ để lấy danh sách tên/hash ảnh được tham chiếu. Không
hiểu bbox, không hiểu conversation turn, không chuẩn hoá payload — file nhãn vẫn
được lưu nguyên byte gốc.

Không đoán bừa: định dạng nào không rút được tham chiếu thì trả `supported=False`
để UI nói "không kiểm được" thay vì báo xanh giả.
"""

import json
import csv
import io
import pyarrow.parquet as parquet
import pyarrow as arrow
from storage_api.annotation_preview import json_value
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from xml.etree import ElementTree

MAX_PARSE_BYTES = 64 * 1024 * 1024
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
# Khoá hay gặp ở JSONL/VLM khi trỏ tới ảnh. Không vét cạn được mọi quy ước nên
# `assets` (hash trực tiếp) vẫn là đường tin cậy nhất.
# "images" (SỐ NHIỀU) là dạng của bộ dữ liệu đa phương thức kiểu
# instruction-tuning: {"messages": [...], "images": ["a.png", "b.png"]}. Thiếu
# nó thì một file nhãn hợp lệ bị báo "không khớp ảnh nào" — đã gặp thật với
# MonkeyDoc v2, nơi 1,46 GiB nhãn dùng đúng khoá này.
#
# Nhánh list ở dưới đã xử lý được nhiều ảnh mỗi record, nên chỉ cần thêm tên
# khoá; không phải thêm mã.
IMAGE_KEYS = (
    "file_name", "filename", "image", "images", "image_path", "img_path", "path",
)


@dataclass(frozen=True)
class MatchReport:
    """Kết quả đối chiếu. `supported=False` nghĩa là KHÔNG kiểm được, khác hẳn
    với "kiểm rồi và khớp 0" — UI phải phân biệt hai cái đó."""

    supported: bool
    reason: str = ""
    referenced_count: int = 0
    matched_hashes: list[str] = field(default_factory=list)
    unmatched_references: list[str] = field(default_factory=list)
    # Reference khớp được ≥2 content_sha256 khác nhau trong bộ (vd hai ảnh
    # khác nội dung cùng tên "cat.jpg" nộp qua hai thư mục) — KHÁC unmatched:
    # unmatched là "không tìm thấy", ambiguous là "tìm thấy nhiều hơn 1, không
    # tự chọn được, không được âm thầm chọn đại vì ảnh kia sẽ mất nhãn".
    ambiguous_references: list[str] = field(default_factory=list)
    dataset_asset_count: int = 0
    record_count: int | None = None

    @property
    def matched_count(self) -> int:
        return len(self.matched_hashes)

    @property
    def unmatched_count(self) -> int:
        return len(self.unmatched_references)

    @property
    def ambiguous_count(self) -> int:
        return len(self.ambiguous_references)

    @property
    def coverage_pct(self) -> float:
        if self.dataset_asset_count == 0:
            return 0.0
        return round(self.matched_count / self.dataset_asset_count * 100, 1)

    @property
    def fits(self) -> bool:
        """Nhãn khớp bộ khi mọi tham chiếu của nó tìm được ĐÚNG MỘT ảnh, và có
        ít nhất một tham chiếu. Ảnh chưa có nhãn thì KHÔNG tính là lỗi — bộ
        được gán nhãn dần. Ambiguous (khớp nhiều ảnh) LUÔN tính là không fit,
        kể cả khi unmatched_count = 0 — không cho commit khi còn mơ hồ."""
        return (
            self.supported
            and (self.referenced_count > 0 or (self.record_count is not None and self.record_count > 0))
            and self.unmatched_count == 0
            and self.ambiguous_count == 0
        )


def stem(value: str) -> str:
    return PurePosixPath(value.replace("\\", "/")).stem


def basename(value: str) -> str:
    return PurePosixPath(value.replace("\\", "/")).name


def _coco_names(content: bytes) -> tuple[set[str], str]:
    document = json.loads(content)
    if not isinstance(document, dict):
        return set(), "COCO phải là một JSON object ở gốc"
    images = document.get("images")
    if not isinstance(images, list):
        return set(), "COCO thiếu mảng `images`"
    names = {
        str(entry["file_name"])
        for entry in images
        if isinstance(entry, dict) and entry.get("file_name")
    }
    if not names:
        return set(), "mảng `images` không có `file_name` nào"
    return names, ""


def _jsonl_names(content: bytes) -> tuple[set[str], str]:
    names: set[str] = set()
    for index, raw in enumerate(content.splitlines()):
        line = raw.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as error:
            return set(), f"JSONL không hợp lệ ở dòng {index + 1}: {error}"
        if not isinstance(record, dict):
            return set(), f"JSONL dòng {index + 1} phải là JSON object"
        # `assets` là hash trực tiếp — đường tin cậy nhất, không phải đoán tên.
        assets = record.get("assets")
        if isinstance(assets, list):
            names.update(str(value) for value in assets if isinstance(value, str))
        for key in IMAGE_KEYS:
            value = record.get(key)
            if isinstance(value, str):
                names.add(value)
            elif isinstance(value, list):
                names.update(item for item in value if isinstance(item, str))
    if not names:
        return set(), f"không thấy khoá nào trong {IMAGE_KEYS} hay `assets`"
    return names, ""


def _voc_names(content: bytes) -> tuple[set[str], str]:
    try:
        root = ElementTree.fromstring(content)
    except ElementTree.ParseError as error:
        return set(), f"XML không hợp lệ: {error}"
    names = {node.text.strip() for node in root.iter("filename") if node.text}
    if not names:
        return set(), "không có thẻ <filename>"
    return names, ""


def extract_references(
    content: bytes, annotation_format: str, original_name: str
) -> tuple[set[str], str, bool]:
    """Trả (tham chiếu, lý do không đọc được, đọc được hay không).

    Với định dạng một-file-mỗi-ảnh (YOLO, mask PNG), tham chiếu chính là TÊN của
    file nhãn: `image-000012.txt` nói về `image-000012.*`. Nội dung file không
    chứa tên ảnh nên không có gì khác để đọc.
    """
    if len(content) > MAX_PARSE_BYTES:
        return set(), f"file lớn hơn {MAX_PARSE_BYTES // (1024 * 1024)}MB, bỏ qua bước kiểm", False
    try:
        if annotation_format == "coco":
            names, reason = _coco_names(content)
        elif annotation_format == "jsonl":
            names, reason = _jsonl_names(content)
        elif annotation_format == "csv":
            records = list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))
            names, reason = _jsonl_names(b"\n".join(json.dumps(json_value(record)).encode() for record in records))
        elif annotation_format == "parquet":
            records = parquet.read_table(io.BytesIO(content)).to_pylist()
            names, reason = _jsonl_names(b"\n".join(json.dumps(json_value(record)).encode() for record in records))
        elif annotation_format == "voc-xml":
            names, reason = _voc_names(content)
        elif annotation_format in ("yolo", "mask-png"):
            return {original_name}, "", True
        else:
            return (
                set(),
                f"chưa hỗ trợ đọc tham chiếu từ định dạng {annotation_format!r}",
                False,
            )
    except (json.JSONDecodeError, UnicodeDecodeError, arrow.ArrowInvalid) as error:
        return set(), f"không phân tích được nội dung: {type(error).__name__}: {error}", False
    if reason:
        return set(), reason, False
    return names, "", True


def build_report(
    references: set[str],
    resolved: dict[str, str],
    ambiguous: list[str],
    dataset_asset_count: int,
) -> MatchReport:
    matched: set[str] = set()
    unmatched: list[str] = []
    ambiguous_set = set(ambiguous)
    for reference in sorted(references):
        if reference in ambiguous_set:
            continue
        content_hash = resolved.get(reference)
        if content_hash is None:
            unmatched.append(reference)
        else:
            matched.add(content_hash)
    return MatchReport(
        supported=True,
        referenced_count=len(references),
        matched_hashes=sorted(matched),
        # Cắt danh sách: một file nhãn lệch hoàn toàn sẽ đẻ ra hàng nghìn dòng
        # và không ai đọc quá 50 cái đầu.
        unmatched_references=unmatched[:50],
        ambiguous_references=sorted(ambiguous_set)[:50],
        dataset_asset_count=dataset_asset_count,
    )
