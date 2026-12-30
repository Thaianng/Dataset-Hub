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
import hashlib
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from storage_client.api import StorageApiConnector
from storage_client.image_paths import canonical_image_path
from storage_client.image_rotation import DrawnLabels, matching_orientation, rotated_file
from storage_client.kie_schema import DatasetKieSchemas

logger = logging.getLogger(__name__)

SEARCH_PAGE_SIZE = 500
MEMBERS_PAGE_SIZE = 500


@dataclass(frozen=True)
class DownloadSummary:
    dataset_id: UUID
    dataset_version: str | None
    n_images: int
    n_annotation_sets: int
    n_rotated_images: int
    # Images whose label sets were drawn at different orientations: only the newest set fits the file.
    n_conflicting_images: int
    images_dir: Path
    annotations_dir: Path


def _iter_pages(
    connector: StorageApiConnector,
    path: str,
    dataset_id: UUID,
    filters: dict[str, object],
) -> Iterator[dict[str, object]]:
    """Yield search pages lazily so presigned URLs do not expire in a large download."""
    cursor: str | None = None
    while True:
        payload: dict[str, object] = {
            "dataset_id": str(dataset_id), "limit": SEARCH_PAGE_SIZE, **filters,
        }
        if cursor is not None:
            payload["cursor"] = cursor
        response = connector.post(path, payload)
        page_items = response.get("items")
        if not isinstance(page_items, list):
            raise RuntimeError(f"{path} response has no items list: response={response!r}")
        for item in page_items:
            if isinstance(item, dict):
                yield item
        cursor = response.get("next_cursor")
        if not isinstance(cursor, str):
            break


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
) -> Iterator[dict[str, object]]:
    """Read every frozen member page through the UUID-safe endpoint."""
    encoded_version = urllib.parse.quote(dataset_version, safe="")
    cursor: int | None = None
    while True:
        query = f"?limit={MEMBERS_PAGE_SIZE}" + (f"&cursor={cursor}" if cursor is not None else "")
        response = connector.get_required(
            f"/v1/datasets/{dataset_id}/versions/{encoded_version}/members{query}"
        )
        page_items = response.get("items")
        if not isinstance(page_items, list):
            raise RuntimeError(f"version members response has no items list: response={response!r}")
        for item in page_items:
            if isinstance(item, dict):
                yield item
        cursor = response.get("next_cursor")
        if not isinstance(cursor, int):
            break


def _safe_destination(root: Path, relative_path: str) -> Path:
    destination = (root / relative_path).resolve()
    resolved_root = root.resolve()
    if not destination.is_relative_to(resolved_root):
        raise RuntimeError(
            f"download path escapes output directory: root={resolved_root}, path={relative_path!r}"
        )
    return destination


def _download_to_file(
    url: str, destination: Path, expected_sha256: str, orientation: int, max_attempts: int,
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f".{destination.name}.part")
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            digest = hashlib.sha256()
            with urllib.request.urlopen(url, timeout=120) as response:
                with temporary.open("wb") as output:
                    while chunk := response.read(1024 * 1024):
                        output.write(chunk)
                        digest.update(chunk)
            actual_sha256 = digest.hexdigest()
            if expected_sha256 and actual_sha256 != expected_sha256:
                raise RuntimeError(
                    "download checksum mismatch: "
                    f"destination={destination}, expected={expected_sha256}, actual={actual_sha256}"
                )
            if orientation != 1:
                temporary.write_bytes(rotated_file(temporary.read_bytes(), orientation))
            os.replace(temporary, destination)
            return
        except (OSError, RuntimeError, urllib.error.URLError, TimeoutError) as error:
            last_error = error
            temporary.unlink(missing_ok=True)
            logger.warning(
                "download failed and will be retried",
                extra={"attempt": attempt, "attempts": max_attempts, "destination": str(destination)},
            )
    raise RuntimeError(f"download exhausted retries: destination={destination}") from last_error


# URL, destination, SHA-256 of the stored file, orientation to write into the pixels (1 = keep the file).
DownloadTask = tuple[str, Path, str, int]


def _download_tasks(tasks: Iterable[DownloadTask], concurrency: int, max_attempts: int) -> int:
    pending: set[Future[None]] = set()
    submitted = 0
    with ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="dataset-download") as executor:
        for url, destination, expected_sha256, orientation in tasks:
            pending.add(executor.submit(
                _download_to_file, url, destination, expected_sha256, orientation, max_attempts,
            ))
            submitted += 1
            if len(pending) >= concurrency * 2:
                completed, pending = wait(pending, return_when=FIRST_COMPLETED)
                for future in completed:
                    future.result()
        for future in pending:
            future.result()
    return submitted


def _working_orientations(connector: StorageApiConnector, dataset_id: UUID) -> tuple[dict[str, int], set[str]]:
    response = connector.get_optional(f"/v1/datasets/{dataset_id}/image-orientations")
    if response is None:  # the dataset itself was found just before
        raise RuntimeError("This Dataset Hub server cannot tell which images were turned; ask for a server update")
    return response["orientations"], set(response["conflicts"])


def _drawn_labels(snapshot: dict[str, object], content_sha256: str) -> DrawnLabels:
    metadata = snapshot.get("metadata")
    recorded = metadata.get("image_orientations") if isinstance(metadata, dict) else None
    return DrawnLabels(task=str(snapshot.get("task")), annotation_format=str(snapshot.get("annotation_format")),
        source_system=snapshot.get("source_system"), created_at=str(snapshot.get("created_at")),
        orientation=recorded.get(content_sha256, 1) if isinstance(recorded, dict) else 1)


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

    if dataset_version is None:
        dataset = connector.get_required(f"/v1/datasets/{dataset_id}")
        metadata = dataset.get("metadata")
        if not isinstance(metadata, dict):
            raise ValueError(f"Dataset has no metadata object: dataset_id={dataset_id}")
        schemas = metadata.get("kie_schemas")
        descriptors = _iter_pages(connector,"/v1/annotation-sets/search",dataset_id,{"effective_only":True})
    else:
        encoded = urllib.parse.quote(dataset_version,safe="")
        manifest = connector.get_required(f"/v1/datasets/{dataset_id}/versions/{encoded}/manifest")
        schemas = manifest.get("kie_schemas")
        snapshots = manifest.get("annotation_sets_snapshot")
        if not isinstance(snapshots,dict) or not all(isinstance(value,dict) for value in snapshots.values()):
            raise RuntimeError(f"Version manifest has no annotation descriptors: dataset_id={dataset_id}, version={dataset_version}")
        descriptors = iter(snapshots.values())
        pinned = manifest.get("image_orientations") or {}
    if schemas is not None:
        catalog = DatasetKieSchemas.model_validate(schemas)
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "kie-schemas.json").write_text(catalog.model_dump_json(indent=2), encoding="utf-8")
    normalized = set()
    for descriptor in descriptors:
        metadata = descriptor.get("metadata")
        marker = metadata.get("hub_normalization") if isinstance(metadata,dict) else None
        normalized.add(marker.get("version") if isinstance(marker,dict) else None)
    if normalized == {1,None} or normalized - {1,None}:
        raise RuntimeError(f"Dataset labels require Live normalization before downloading: dataset_id={dataset_id}, normalization_versions={normalized}")
    canonical = normalized == {1} or (not normalized and dataset_version is None)

    def image_destination(item: dict[str,object]) -> Path:
        if canonical:
            digest,mime = item.get("content_sha256"),item.get("mime")
            if not isinstance(digest,str) or not isinstance(mime,str):
                raise RuntimeError(f"Image descriptor is missing checksum/MIME: {item}")
            return _safe_destination(output_dir,canonical_image_path(digest,mime))
        original = item.get("original_path") or item.get("original_name")
        if not isinstance(original,str):
            raise RuntimeError(f"Image descriptor is missing its original path: {item}")
        return _safe_destination(images_dir,original)

    annotation_set_ids: set[str] | None
    rotated: set[str] = set()
    conflicting: set[str] = set()
    if dataset_version is None:
        orientations, conflicts = _working_orientations(connector, dataset_id)
        image_items = _iter_pages(connector, "/v1/assets/search", dataset_id, {})
        # original_path giữ cấu trúc thư mục lúc nộp (vd "train/cls0/img0.png")
        # — tải về đúng cấu trúc đó thay vì đổ phẳng, để khớp lại được với
        # nhãn COCO ghi đường dẫn tương đối.

        def working_image_tasks() -> Iterator[DownloadTask]:
            seen: set[str] = set()
            for item in image_items:
                url = item.get("url")
                original_path = item.get("original_path") or item.get("original_name")
                content_sha256 = item.get("content_sha256")
                if not isinstance(url, str) or not isinstance(original_path, str) or not isinstance(content_sha256, str):
                    raise RuntimeError(f"malformed asset item: item={item!r}")
                if canonical and content_sha256 in seen:
                    continue
                seen.add(content_sha256)
                orientation = orientations.get(content_sha256, 1)
                if orientation != 1:
                    rotated.add(content_sha256)
                if content_sha256 in conflicts:
                    conflicting.add(content_sha256)
                yield url, image_destination(item), content_sha256, orientation
        image_tasks = working_image_tasks()
        annotation_set_ids = None
    else:
        _resolve_version(connector, dataset_id, dataset_version)
        annotation_set_ids = set()
        member_items = _iter_version_members(connector, dataset_id, dataset_version)

        def version_image_tasks() -> Iterator[DownloadTask]:
            for item in member_items:
                url = item.get("url")
                original_path = item.get("original_path") or item.get("original_name")
                content_sha256 = item.get("content_sha256")
                if not isinstance(url, str) or not isinstance(original_path, str) or not isinstance(content_sha256, str):
                    raise RuntimeError(f"malformed version member item: item={item!r}")
                for set_id in item.get("annotation_set_ids") or []:
                    if isinstance(set_id, str):
                        annotation_set_ids.add(set_id)
                orientation, agree = matching_orientation(pinned.get(content_sha256, 1),
                    [_drawn_labels(snapshots[set_id], content_sha256) for set_id in item.get("annotation_set_ids") or []
                     if set_id in snapshots])
                if orientation != 1:
                    rotated.add(content_sha256)
                if not agree:
                    conflicting.add(content_sha256)
                yield url, image_destination(item), content_sha256, orientation
        image_tasks = version_image_tasks()

    n_images = _download_tasks(image_tasks, concurrency, max_attempts)
    if conflicting:
        logger.warning("%d images have label sets drawn at different orientations; only the newest set fits the file: %s",
            len(conflicting), ", ".join(sorted(conflicting)[:5]))

    annotation_items = _iter_pages(
        connector,
        "/v1/annotation-sets/search",
        dataset_id,
        {"active_only": dataset_version is None,"effective_only":dataset_version is None},
    )

    def annotation_tasks() -> Iterator[DownloadTask]:
        for item in annotation_items:
            annotation_set_id = item.get("annotation_set_id")
            if annotation_set_ids is not None and annotation_set_id not in annotation_set_ids:
                continue
            url = item.get("url")
            original_name = item.get("original_name")
            content_sha256 = item.get("content_sha256")
            if not isinstance(annotation_set_id, str) or not isinstance(url, str) or not isinstance(original_name, str) or not isinstance(content_sha256, str):
                raise RuntimeError(f"malformed annotation set item: item={item!r}")
            task = item.get("task")
            if not isinstance(task,str):
                raise RuntimeError(f"Annotation descriptor is missing its task: {item}")
            relative = f"{task}/{original_name}" if canonical else f"{annotation_set_id}__{Path(original_name).name}"
            yield (
                url,
                _safe_destination(annotations_dir, relative),
                content_sha256,
                1,
            )

    n_annotation_sets = _download_tasks(annotation_tasks(), concurrency, max_attempts)

    return DownloadSummary(
        dataset_id=dataset_id,
        dataset_version=dataset_version,
        n_images=n_images,
        n_annotation_sets=n_annotation_sets,
        n_rotated_images=len(rotated),
        n_conflicting_images=len(conflicting),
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

    Trả về THƯ MỤC đã tải (images/ + annotations/ theo chuẩn của từng task; version cũ giữ định dạng đã đóng),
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
