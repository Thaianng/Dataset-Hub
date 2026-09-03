"""Sinh `label_config` (XML giao diện gán nhãn của Label Studio) từ task build_hub.

Tách riêng khỏi router để test được bằng chuỗi thuần, không cần HTTP/DB.

VÌ SAO CHỈ BOUNDING BOX VÀ POLYGON: cầu nối này commit về build_hub dưới dạng
COCO, và bộ chuyển đổi COCO của Label Studio chỉ đọc `rectanglelabels`,
`polygonlabels`, `keypointlabels`, `labels`
(label_studio_sdk/converter/converter.py:786). Đã kiểm chứng bằng thí nghiệm
thật trên chính deployment này: một project cấu hình `<Choices>` (phân loại
ảnh), gán nhãn xong rồi export COCO trả về `images: []` và `annotations: []` —
nhãn KHÔNG mất bên Label Studio, nhưng không có đường nào đi tiếp về Hub. Vì
vậy `image-classification` bị từ chối ở đây kèm lời giải thích, thay vì tạo
project rồi để người dùng phát hiện lúc sync là không có gì để chốt.
"""

from __future__ import annotations

from xml.sax.saxutils import quoteattr

# Nhãn mặc định khi không tìm được category nào (dataset chưa có nhãn nào, và
# người dùng cũng không khai). Một nhãn duy nhất, tên trung tính: đủ để mở
# project và bắt đầu, đổi được trong Settings của Label Studio bất cứ lúc nào.
DEFAULT_LABELS = ("object",)

# Bảng màu Label Studio dùng sẵn trong template của nó — gán vòng tròn để các
# lớp nhãn phân biệt được bằng mắt ngay từ đầu.
_PALETTE = (
    "#FFA39E", "#D4380D", "#FFC069", "#AD8B00", "#D3F261",
    "#389E0D", "#5CDBD3", "#096DD9", "#ADC6FF", "#9254DE",
)

# task build_hub -> tag Label Studio. Xem docstring module về vì sao danh sách
# này ngắn.
_CONTROL_TAG_BY_TASK = {
    "object-detection": "RectangleLabels",
    "zero-shot-object-detection": "RectangleLabels",
    "image-segmentation": "PolygonLabels",
}


class UnsupportedTaskError(ValueError):
    """Task không sinh được giao diện gán nhãn xuất được COCO."""


def supported_tasks() -> list[str]:
    return sorted(_CONTROL_TAG_BY_TASK)


def build_label_config(task: str, labels: list[str] | None = None) -> str:
    """XML `label_config` cho một task. `labels` rỗng/None -> DEFAULT_LABELS.

    `$image` là tên trường trong Task.data mà tầng provision ghi trước khi gọi
    labelstudio_client.push_tasks — đổi một trong hai chỗ mà quên chỗ kia thì
    Label Studio hiện task trắng, không báo lỗi.
    """
    control_tag = _CONTROL_TAG_BY_TASK.get(task)
    if control_tag is None:
        raise UnsupportedTaskError(
            f"không sinh được giao diện gán nhãn cho task {task!r}: cầu nối Label "
            f"Studio chốt nhãn về Hub dưới dạng COCO, mà COCO chỉ chở được "
            f"bounding box/polygon. Task sinh được: {', '.join(supported_tasks())}. "
            f"Nếu vẫn muốn dùng task này, tự truyền label_config."
        )

    names = _clean(labels) or list(DEFAULT_LABELS)
    entries = "\n".join(
        f'    <Label value={quoteattr(name)} background="{_PALETTE[index % len(_PALETTE)]}"/>'
        for index, name in enumerate(names)
    )
    return (
        "<View>\n"
        '  <Image name="image" value="$image" zoom="true" zoomControl="true"/>\n'
        f'  <{control_tag} name="label" toName="image">\n'
        f"{entries}\n"
        f"  </{control_tag}>\n"
        "</View>"
    )


def _clean(labels: list[str] | None) -> list[str]:
    """Bỏ trắng/trùng, giữ nguyên thứ tự xuất hiện — thứ tự category trong file
    COCO nguồn là thứ tự có ý nghĩa với người đã tạo ra nó."""
    if not labels:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for label in labels:
        value = label.strip()
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def categories_from_coco(document: object) -> list[str]:
    """Tên các lớp nhãn trong một document COCO đã parse. Trả rỗng nếu hình dạng
    không như mong đợi — dùng để GỢI Ý nhãn từ file đã có trong bộ, sai hình
    dạng thì rơi về mặc định chứ không phải lỗi."""
    if not isinstance(document, dict):
        return []
    categories = document.get("categories")
    if not isinstance(categories, list):
        return []
    return _clean(
        [entry["name"] for entry in categories if isinstance(entry, dict) and isinstance(entry.get("name"), str)]
    )
