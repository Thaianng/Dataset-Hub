"""Kéo ảnh + nhãn của một dataset về máy local.

Chỉ dùng /v1/assets/search và /v1/annotation-sets/search — cả hai đã trả sẵn
URL presigned GET cho từng item. KHÔNG tự tính lại CAS key từ content_sha256:
storage_api/s3.py::cas_key() ghi rõ "chỉ dùng để SINH key lúc ghi lần đầu",
DB (qua hai endpoint search này) mới là nguồn chân lý về vị trí thật của blob.

Khi `dataset_version` được truyền vào, tải đúng snapshot đã freeze thay vì
dữ liệu sống hiện tại: ảnh lấy từ endpoint version members theo dataset UUID,
nhãn lấy qua /v1/annotation-sets/search rồi LỌC LẠI chỉ giữ annotation_set_id
nào thật sự xuất hiện trong members của version đó. Annotation set không bị
xoá vật lý khi bị supersede (chỉ đổi trạng thái), nên set đã đóng băng trong
một version cũ vẫn luôn tải được qua endpoint search sống.
"""

import logging
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from storage_client.api import StorageApiConnector

logger = logging.getLogger(__name__)

SEARCH_PAGE_SIZE = 500
MEMBERS_PAGE_SIZE = 500


@dataclass(frozen=True)
class DownloadSummary:
    dataset_id: UUID
    dataset_version: str | None
    n_images: int
    n_annotation_sets: int
    images_dir: Path
    annotations_dir: Path


def _iter_pages(
    connector: StorageApiConnector, path: str, dataset_id: UUID
) -> list[dict[str, object]]:
    """Gộp mọi trang của một endpoint /search theo cursor thành một list phẳng."""
    items: list[dict[str, object]] = []
    cursor: str | None = None
    while True:
        payload: dict[str, object] = {"dataset_id": str(dataset_id), "limit": SEARCH_PAGE_SIZE}
        if cursor is not None:
            payload["cursor"] = cursor
        response = connector.post(path, payload)
        page_items = response.get("items")
        if not isinstance(page_items, list):
            raise RuntimeError(f"{path} response has no items list: response={response!r}")
        items.extend(item for item in page_items if isinstance(item, dict))
        cursor = response.get("next_cursor")
        if not isinstance(cursor, str):
            break
    return items


def _resolve_version(
    connector: StorageApiConnector, dataset_id: UUID, dataset_version: str
) -> dict[str, object]:
    """/v1/datasets/{id}/versions tra theo UUID (đúng, không rơi vào lỗi tách
    path segment của slug có dấu "/" — xem app.py::list_dataset_versions),
    trả về đúng VersionResponse cho version yêu cầu."""
    items = connector.get_list(f"/v1/datasets/{dataset_id}/versions")
    for item in items:
        if item.get("dataset_version") == dataset_version:
            return item
    raise RuntimeError(
        f"dataset version not found: dataset_id={dataset_id}, dataset_version={dataset_version!r}"
    )


def _iter_version_members(
    connector: StorageApiConnector, dataset_id: UUID, dataset_version: str
) -> list[dict[str, object]]:
    """Read every frozen member page through the UUID-safe endpoint."""
    encoded_version = urllib.parse.quote(dataset_version, safe="")
    items: list[dict[str, object]] = []
    cursor: int | None = None
    while True:
        query = f"?limit={MEMBERS_PAGE_SIZE}" + (f"&cursor={cursor}" if cursor is not None else "")
        response = connector.get_required(
            f"/v1/datasets/{dataset_id}/versions/{encoded_version}/members{query}"
        )
        page_items = response.get("items")
        if not isinstance(page_items, list):
            raise RuntimeError(f"version members response has no items list: response={response!r}")
        items.extend(item for item in page_items if isinstance(item, dict))
        cursor = response.get("next_cursor")
        if not isinstance(cursor, int):
            break
    return items


def _download_to_file(url: str, destination: Path, max_attempts: int) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            with urllib.request.urlopen(url, timeout=120) as response:
                destination.write_bytes(response.read())
            return
        except (urllib.error.URLError, TimeoutError) as error:
            last_error = error
            logger.warning(
                "download failed and will be retried",
                extra={"attempt": attempt, "attempts": max_attempts, "destination": str(destination)},
            )
    raise RuntimeError(f"download exhausted retries: destination={destination}") from last_error


def download_dataset(
    dataset_id: UUID,
    output_dir: Path,
    api_url: str,
    api_key: str,
    concurrency: int,
    max_attempts: int,
    dataset_version: str | None = None,
) -> DownloadSummary:
    connector = StorageApiConnector(api_url, max_attempts, api_key)
    connector.require_dataset(dataset_id)

    images_dir = output_dir / "images"
    annotations_dir = output_dir / "annotations"

    image_tasks: list[tuple[str, Path]]
    annotation_set_ids: set[str] | None
    if dataset_version is None:
        image_items = _iter_pages(connector, "/v1/assets/search", dataset_id)
        # original_path giữ cấu trúc thư mục lúc nộp (vd "train/cls0/img0.png")
        # — tải về đúng cấu trúc đó thay vì đổ phẳng, để khớp lại được với
        # nhãn COCO ghi đường dẫn tương đối.
        image_tasks = []
        for item in image_items:
            url = item.get("url")
            original_path = item.get("original_path") or item.get("original_name")
            if not isinstance(url, str) or not isinstance(original_path, str):
                raise RuntimeError(f"malformed asset item: item={item!r}")
            image_tasks.append((url, images_dir / original_path))
        annotation_set_ids = None  # None = giữ mọi annotation set, không lọc
    else:
        _resolve_version(connector, dataset_id, dataset_version)
        member_items = _iter_version_members(connector, dataset_id, dataset_version)
        image_tasks = []
        annotation_set_ids = set()
        for item in member_items:
            url = item.get("url")
            original_path = item.get("original_path") or item.get("original_name")
            if not isinstance(url, str) or not isinstance(original_path, str):
                raise RuntimeError(f"malformed version member item: item={item!r}")
            image_tasks.append((url, images_dir / original_path))
            for set_id in item.get("annotation_set_ids") or []:
                if isinstance(set_id, str):
                    annotation_set_ids.add(set_id)

    # Annotation set không bị xoá vật lý khi supersede (chỉ đổi trạng thái),
    # nên set đóng băng trong một version cũ luôn tải được qua search sống —
    # chỉ cần lọc lại đúng ID mà members của version đó tham chiếu.
    annotation_items = _iter_pages(connector, "/v1/annotation-sets/search", dataset_id)
    annotation_tasks: list[tuple[str, Path]] = []
    for item in annotation_items:
        annotation_set_id = item.get("annotation_set_id")
        if annotation_set_ids is not None and annotation_set_id not in annotation_set_ids:
            continue
        url = item.get("url")
        original_name = item.get("original_name")
        if not isinstance(url, str) or not isinstance(original_name, str):
            raise RuntimeError(f"malformed annotation set item: item={item!r}")
        # Tiền tố bằng annotation_set_id: hai annotation set khác nhau có thể
        # trùng original_name (vd hai lần nộp "annotations.json" khác batch).
        annotation_tasks.append(
            (url, annotations_dir / f"{annotation_set_id}__{original_name}")
        )

    all_tasks = image_tasks + annotation_tasks
    if all_tasks:
        workers = min(concurrency, len(all_tasks))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="dataset-download") as executor:
            futures = [
                executor.submit(_download_to_file, url, destination, max_attempts)
                for url, destination in all_tasks
            ]
            for future in futures:
                future.result()

    return DownloadSummary(
        dataset_id=dataset_id,
        dataset_version=dataset_version,
        n_images=len(image_tasks),
        n_annotation_sets=len(annotation_tasks),
        images_dir=images_dir,
        annotations_dir=annotations_dir,
    )


def load_dataset(
    dataset_id: str,
    api_key: str,
    output_dir: str | Path = "./dataset",
    api_url: str = "http://127.0.0.1:8001",
    concurrency: int = 16,
    dataset_version: str | None = None,
) -> DownloadSummary:
    """Wrapper gọn cho notebook/script — kiểu `datasets.load_dataset()` của HF.

    Trả về THƯ MỤC đã tải (images/ + annotations/ giữ nguyên định dạng gốc),
    không trả về object Dataset đọc trực tiếp: mỗi task (detection/VQA/caption)
    có schema nhãn khác nhau, ép về một object chung sẽ phải đoán ý cấu trúc
    thay vì để caller tự parse theo đúng định dạng annotation_format của họ.
    Cần kiểm soát chi tiết hơn (concurrency, max_attempts, retry) thì gọi thẳng
    download_dataset().
    """
    return download_dataset(
        dataset_id=UUID(dataset_id),
        output_dir=Path(output_dir),
        api_url=api_url,
        api_key=api_key,
        concurrency=concurrency,
        max_attempts=5,
        dataset_version=dataset_version,
    )
