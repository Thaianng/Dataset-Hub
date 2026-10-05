r"""
Ví dụ:

    python3 -m dataset_hub_tools.upload_dataset_full \
      --images   eval_dataset/DLA_eval/images \
      --labels   eval_dataset/DLA_eval/hub_upload \
      --manifest eval_dataset/DLA_eval/hub_upload/manifest.json \
      --slug vtsai/dla-eval \
      --pretty-name "DLA Eval — Document Layout" \
      --api-url http://127.0.0.1:8001 \
      --api-key "$DATASET_HUB_API_KEY"
"""

import argparse
import json
import logging
import os
import sys
import uuid
from pathlib import Path
from uuid import UUID

from storage_client.api import StorageApiConnector
from storage_client.dataset_uploader import upload_dataset, validate_upload_inputs
from storage_client.dataset_tasks import add_dataset_tasks, validate_task_categories

logger = logging.getLogger("upload_dataset_full")


def positive_integer(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError(f"value must be positive: value={value!r}")
    return parsed


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sinh/tra dataset ID, đăng ký dataset, rồi nạp ảnh + nhãn",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--images", type=Path, required=True, help="thư mục ảnh")
    parser.add_argument("--labels", type=Path, required=True, help="thư mục chứa file nhãn")
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--dataset-task", action="append", help="Add an intended dataset task; repeat for multiple tasks. Omit to use manifest tasks")
    parser.add_argument("--slug", required=True, help="danh tính bền của bộ, vd vtsai/dla-eval")
    parser.add_argument("--pretty-name", help="mặc định: lấy phần sau dấu / của slug")
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--api-key", default=os.environ.get("DATASET_HUB_API_KEY"))
    parser.add_argument("--source-system", default="cli")
    parser.add_argument(
        "--created-by",
        default="cli",
        help=(
            "Bị server ghi đè bằng display_name của API key đang dùng "
            "(storage_api/deps.py::stamp_creator) — giữ để không phá script cũ."
        ),
    )
    parser.add_argument(
        "--dataset-id",
        type=UUID,
        help=(
            "Ép dùng đúng UUID này thay vì tra theo slug. Chỉ cần khi bạn muốn "
            "một ID định trước; bình thường KHÔNG truyền, để script tự lo."
        ),
    )
    parser.add_argument(
        "--checkpoint",
        type=Path,
        help="mặc định: <images>/../.<slug>.checkpoint.sqlite — giữ để chạy lại được",
    )
    parser.add_argument("--batch-size", type=positive_integer, default=200)
    parser.add_argument("--concurrency", type=positive_integer, default=16)
    parser.add_argument("--max-attempts", type=positive_integer, default=5)
    parser.add_argument("--chunk-size-mib", type=positive_integer, default=16)
    parser.add_argument(
        "--allow-unmatched-labels",
        action="store_true",
        help=(
            "Cảnh báo thay vì CHẶN khi file nhãn trỏ tới ảnh không có trong bộ. "
            "Mặc định là chặn — cùng hành vi preflight với wizard trên UI."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="kiểm tra mọi thứ rồi dừng TRƯỚC khi upload byte đầu tiên",
    )
    return parser.parse_args()


def find_dataset_by_slug(api: StorageApiConnector, slug: str) -> dict[str, object] | None:
    """Tra dataset theo slug.

    Dùng POST /v1/datasets/search chứ không GET /v1/datasets/{slug}: slug chứa
    dấu `/` (vd "vtsai/dla-eval") bị Starlette tách thành hai path segment nên
    route một-đoạn không bao giờ khớp — đã là lỗi thật một lần, xem
    routers/datasets.py::list_dataset_versions.

    `query` là tìm chuỗi con trên nhiều cột (pretty_name, slug, display_name của
    chủ sở hữu) chứ không phải so bằng, nên phải tự lọc lại đúng slug ở đây —
    "dla-eval" cũng khớp "vtsai/dla-eval-v2".
    """
    response = api.post("/v1/datasets/search", {"query": slug, "limit": 200})
    items = response.get("items")
    if not isinstance(items, list):
        return None
    for item in items:
        if isinstance(item, dict) and item.get("slug") == slug:
            return item
    return None


def resolve_dataset_id(
    api: StorageApiConnector, slug: str, pretty_name: str, forced_id: UUID | None, task_categories: list[str]
) -> tuple[UUID, bool]:
    """Trả (dataset_id, vừa tạo mới hay không).

    Ba nhánh, theo đúng thứ tự ưu tiên:
      1. --dataset-id truyền tay -> dùng đúng cái đó (vẫn đăng ký nếu chưa có).
      2. slug đã tồn tại         -> DÙNG LẠI id cũ. Đây là nhánh làm cho việc
                                    chạy lại lệnh trở thành "tiếp tục".
      3. còn lại                 -> sinh uuid4() mới rồi đăng ký.
    """
    if forced_id is not None:
        existing = api.get_optional(f"/v1/datasets/{str(forced_id)}")
        if existing is not None:
            actual_slug = existing.get("slug")
            if actual_slug != slug:
                raise RuntimeError(
                    "dataset_id đã tồn tại nhưng mang slug khác — dừng để tránh "
                    f"nạp nhầm bộ: dataset_id={str(forced_id)!r}, "
                    f"slug_trên_server={actual_slug!r}, slug_bạn_truyền={slug!r}"
                )
            logger.info("dùng dataset đã có (theo --dataset-id): %s", forced_id)
            add_dataset_tasks(api, forced_id, task_categories)
            return forced_id, False
        create_dataset(api, forced_id, slug, pretty_name, task_categories)
        return forced_id, True

    found = find_dataset_by_slug(api, slug)
    if found is not None:
        dataset_id = UUID(str(found["dataset_id"]))
        logger.info("slug %r đã tồn tại -> dùng lại dataset_id=%s", slug, dataset_id)
        add_dataset_tasks(api, dataset_id, task_categories)
        return dataset_id, False

    # Chỉ tới đây mới sinh ID mới. uuid4() là đúng thứ UI cũng làm
    # (frontend/src/uuid.ts): server không cấp phát ID, client tự sinh, và
    # ràng buộc PRIMARY KEY bên server vẫn chặn trùng.
    dataset_id = uuid.uuid4()
    logger.info("slug %r chưa có -> sinh dataset_id mới=%s", slug, dataset_id)
    create_dataset(api, dataset_id, slug, pretty_name, task_categories)
    return dataset_id, True


def create_dataset(api: StorageApiConnector, dataset_id: UUID, slug: str, pretty_name: str, task_categories: list[str]) -> None:
    api.post(
        "/v1/datasets",
        {"dataset_id": str(dataset_id), "slug": slug, "pretty_name": pretty_name, "task_categories": task_categories},
    )
    logger.info("đã đăng ký dataset: slug=%s dataset_id=%s", slug, dataset_id)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    arguments = parse_arguments()

    # Kiểm đường dẫn TRƯỚC khi chạm mạng: sai đường dẫn là lỗi hay gặp nhất, và
    # phát hiện nó sau khi đã tạo dataset nghĩa là để lại một bộ rỗng trên server.
    if not arguments.images.is_dir():
        print(f"không thấy thư mục ảnh: {arguments.images}", file=sys.stderr)
        return 1
    if not arguments.labels.is_dir():
        print(f"không thấy thư mục nhãn: {arguments.labels}", file=sys.stderr)
        return 1
    if not arguments.manifest.is_file():
        print(f"không thấy manifest: {arguments.manifest}", file=sys.stderr)
        return 1

    pretty_name = arguments.pretty_name or arguments.slug.rsplit("/", 1)[-1]
    checkpoint = arguments.checkpoint or (
        arguments.images.resolve().parent
        / f".{arguments.slug.replace('/', '_')}.checkpoint.sqlite"
    )

    manifest = validate_upload_inputs(arguments.images, arguments.labels, arguments.manifest)
    if arguments.dry_run:
        print(json.dumps({"dry_run": True, "dataset_id": str(arguments.dataset_id) if arguments.dataset_id else None,
            "slug": arguments.slug, "annotations": len(manifest.annotations), "checkpoint": str(checkpoint),
            "task_categories": list(dict.fromkeys(arguments.dataset_task or [item.task for item in manifest.annotations]))},
            ensure_ascii=False, indent=2))
        return 0

    if not arguments.api_key:
        raise ValueError("Set DATASET_HUB_API_KEY or supply --api-key")
    api = StorageApiConnector(arguments.api_url, arguments.max_attempts, arguments.api_key)
    selected_tasks = validate_task_categories(api, arguments.dataset_task or [item.task for item in manifest.annotations])
    dataset_id, created = resolve_dataset_id(api, arguments.slug, pretty_name, arguments.dataset_id, selected_tasks)

    result = upload_dataset(
        images_root=arguments.images,
        labels_root=arguments.labels,
        manifest_path=arguments.manifest,
        dataset_id=dataset_id,
        source_system=arguments.source_system,
        created_by=arguments.created_by,
        checkpoint_path=checkpoint,
        api_url=arguments.api_url,
        api_key=arguments.api_key,
        batch_size=arguments.batch_size,
        concurrency=arguments.concurrency,
        max_attempts=arguments.max_attempts,
        # upload_dataset nhận BYTE, không phải MiB — cờ dòng lệnh là MiB cho
        # người đọc, quy đổi ở đây.
        chunk_size_bytes=arguments.chunk_size_mib * 1024 * 1024,
        strict_match=not arguments.allow_unmatched_labels,
    )

    images = result.images
    print()
    print(f"dataset_id : {dataset_id}")
    print(f"slug       : {arguments.slug}")
    print(
        f"ảnh        : quét {images.scanned_files}, "
        f"tiếp tục {images.resumed_files}, tải mới {images.uploaded_files}"
    )
    print(
        f"             mới trong lake {images.new_images}, "
        f"trùng {images.duplicate_in_lake}, cách ly {images.quarantined}"
    )
    for annotation in result.annotations:
        print(
            f"nhãn       : {annotation.annotation_format} "
            f"({annotation.asset_reference_count} ảnh tham chiếu)"
            + (" [replay]" if annotation.replayed else "")
        )
    print(f"checkpoint : {checkpoint}")
    print()
    print("Trùng nội dung KHÔNG phải lỗi: Hub lưu theo content_sha256 nên hai file")
    print("khác tên cùng byte chỉ tốn một chỗ, và cả hai tên vẫn tra được.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
