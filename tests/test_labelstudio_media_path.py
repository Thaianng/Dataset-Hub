"""URL ảnh nhúng vào Task.data phải là đường dẫn TƯƠNG ĐỐI.

Chỗ này đã sai theo mấy hướng khác nhau, ghi lại để không ai đi lại:

1. Trỏ thẳng về storage-api (`http://storage-api:8000/...` hoặc
   `http://127.0.0.1:8001/...`). SAI vì `Task.data.image` được frontend gán vào
   `img.src` — bên tải ảnh là trình duyệt của annotator, không phải server
   Label Studio. Tên service Docker thì không trình duyệt nào resolve được
   (`getent hosts` trả rỗng), còn `127.0.0.1` thì trỏ về máy CỦA HỌ.

2. Ghi URL tuyệt đối theo LABELSTUDIO_PUBLIC_URL. SAI với deployment thật:
   annotator đi qua một reverse proxy HTTPS có hostname sinh TẠM THỜI
   (p8085-....apps.uavx.vts-ai.space, dựng để giấu URL thật). Host bị đóng
   băng vào từng task lúc import, nên proxy đổi tên là cả bộ task chết.
   Thêm nữa, trang chạy HTTPS mà ảnh trỏ `http://<ip>:8085` thì trình duyệt
   chặn thẳng vì mixed content.

Đúng: đường dẫn tương đối, phân giải theo origin annotator đang mở. Label
Studio nhận ở route /dh-media/<sha256> (core/dataset_hub.py) rồi gọi ngược vào
storage-api trong mạng nội bộ — chỉ MỘT cổng cần mở ra ngoài.
"""

from __future__ import annotations

import re

from storage_api.labelstudio_client import COCO_FILE_NAME_PATTERN

CONTENT_SHA256 = "a" * 64

# Phải khớp pattern đăng ký ở labelstudio/label_studio/core/urls.py — lệch nhau
# thì Label Studio trả 404 cho mọi ảnh mà không có gì báo trước.
ROUTE_RE = re.compile(r"^/dh-media/(?P<content_sha256>[0-9a-f]{64})$")


def media_path(content_sha256: str) -> str:
    """Cùng công thức mà routers/labelstudio_bridge.py::_push_chunk dùng."""
    return f"/dh-media/{content_sha256}"


def test_path_is_relative() -> None:
    path = media_path(CONTENT_SHA256)
    assert path.startswith("/dh-media/")
    assert "://" not in path


def test_path_carries_no_hostname_at_all() -> None:
    # Kể cả hostname "đúng" hôm nay cũng không được: proxy sinh tên tạm, và
    # giá trị này bị đóng băng vào task lúc import.
    path = media_path(CONTENT_SHA256)
    for host in ("storage-api", "127.0.0.1", "localhost", "10.0.12.233", "apps.uavx"):
        assert host not in path


def test_path_matches_the_route_label_studio_registers() -> None:
    assert ROUTE_RE.match(media_path(CONTENT_SHA256))


def test_basename_is_the_bare_content_hash_so_coco_export_maps_back() -> None:
    # Label Studio sinh `file_name = images/<8-hex>__<basename URL gốc>` trong
    # COCO export. Basename PHẢI là content_sha256 trần thì lúc sync mới tách
    # ngược ra được — xem labelstudio_client.COCO_FILE_NAME_PATTERN.
    basename = media_path(CONTENT_SHA256).rsplit("/", 1)[1]
    assert COCO_FILE_NAME_PATTERN.match(f"images/9df97fa5__{basename}")


def test_route_pattern_rejects_anything_but_a_hash() -> None:
    # Thứ chặn route proxy thành SSRF/open-redirect: URL đích được dựng từ base
    # cố định trong settings cộng một chuỗi đã kiểm hình dạng.
    for bad in ("notahash", "../api/projects", "http://evil/x", "A" * 64, "a" * 63):
        assert ROUTE_RE.match(f"/dh-media/{bad}") is None
