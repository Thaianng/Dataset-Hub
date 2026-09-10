"""Smoke test toàn luồng: landing -> CAS -> bảng -> version.

Khác bản cũ ở chỗ payload là ảnh PNG thật (server bây giờ probe từng file), và
bài kiểm tra không chỉ đếm mà còn xác minh bất biến:

  * byte nằm ở img/sha256/ab/cd/<hex> hash lại đúng bằng <hex>
  * cùng nội dung nộp lần hai không sinh thêm image, chỉ thêm alias
  * phát lại nguyên một batch trả về đúng con số cũ, không nạp lại
  * file hỏng đi vào quarantine chứ không im lặng biến mất
  * đóng băng version hai lần thì lần hai bị từ chối
"""

import hashlib
import json
import os
import struct
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from uuid import uuid4

API_URL = "http://127.0.0.1:8001"
# Script đóng cả hai vai: tạo dataset / đọc ảnh / commit annotation như một
# end-user thật (X-API-Key), NHƯNG presign + ingest-commit là route
# SERVICE-scoped (xem app.py::SERVICE_PATH_PREFIXES) nên phải dùng
# X-Service-Key — khớp với NiFi/CLI thật, không phải quy ước riêng của test.
API_KEY = os.environ["STORAGE_API_KEY"]
SERVICE_KEY = os.environ["INTERNAL_SERVICE_KEY"]
SERVICE_PATH_PREFIXES = (
    "/v1/ingest/commit",
    "/v1/annotations/presign",
    "/v1/uploads/presign",
)


def _auth_header(url: str) -> dict[str, str]:
    path = urllib.parse.urlsplit(url).path
    if any(path == p or path.startswith(f"{p}/") for p in SERVICE_PATH_PREFIXES):
        return {"X-Service-Key": SERVICE_KEY}
    return {"X-API-Key": API_KEY}
# Phải khớp S3_KEY_PREFIX của storage-api — xem compose.yaml.
_RAW_KEY_PREFIX = os.environ.get("S3_KEY_PREFIX", "dataset-hub")
BLOBS_ROOT = f"{_RAW_KEY_PREFIX.strip('/') + '/' if _RAW_KEY_PREFIX else ''}blobs/"
ASSET_COUNT = 1000
BATCH_SIZE = 250
CONCURRENCY = 32
IMAGE_EDGE = 48
# Khử trùng là toàn cục theo nội dung, không theo dataset. Payload tất định sẽ
# bị nhận diện là trùng ở lần chạy thứ hai, nên mỗi lần chạy phải có nội dung
# riêng — nếu không thì bài test đo nhầm đường dedup thay vì đường ingest.
RUN_SALT = int(uuid4().hex[:8], 16)


@dataclass(frozen=True)
class Payload:
    content: bytes
    sha256: str
    original_name: str


def png_bytes(seed: int, edge: int = IMAGE_EDGE) -> bytes:
    """PNG RGB 8-bit dựng bằng stdlib: smoke không được phụ thuộc Pillow."""
    raw = bytearray()
    for y in range(edge):
        raw.append(0)
        for x in range(edge):
            raw.extend((((seed + x) % 251), ((seed * 3 + y) % 241), ((seed * 7 + x * y) % 239)))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", edge, edge, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + chunk(b"IEND", b"")
    )


def build_payload(index: int) -> Payload:
    content = png_bytes(RUN_SALT + index)
    return Payload(
        content=content,
        sha256=hashlib.sha256(content).hexdigest(),
        original_name=f"benchmark/image-{index:06d}.png",
    )


def request_json(url: str, method: str, payload: object | None) -> dict[str, object]:
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url=url,
        data=body,
        method=method,
        headers={"Content-Type": "application/json", **_auth_header(url)},
    )
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            decoded: object = json.loads(response.read())
    except urllib.error.HTTPError as error:
        response_body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"API request failed: method={method}, url={url!r}, "
            f"status={error.code}, response={response_body!r}"
        ) from error
    if not isinstance(decoded, dict):
        raise RuntimeError(f"API response must be an object: url={url!r}, response={decoded!r}")
    return decoded


def expect_status(url: str, method: str, payload: object, status: int) -> None:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url=url,
        data=body,
        method=method,
        headers={"Content-Type": "application/json", "X-API-Key": API_KEY},
    )
    try:
        with urllib.request.urlopen(request, timeout=60):
            raise RuntimeError(f"expected HTTP {status} but the request succeeded: url={url!r}")
    except urllib.error.HTTPError as error:
        error.read()
        if error.code != status:
            raise RuntimeError(
                f"expected HTTP {status}: url={url!r}, actual={error.code}"
            ) from error


def require_list(value: object, field: str) -> list[object]:
    if not isinstance(value, list):
        raise RuntimeError(f"response field must be a list: field={field!r}, value={value!r}")
    return value


def require_int(value: object, field: str) -> int:
    if not isinstance(value, int):
        raise RuntimeError(f"response field must be an integer: field={field!r}, value={value!r}")
    return value


def put_object(url: str, content: bytes) -> None:
    request = urllib.request.Request(url=url, data=content, method="PUT")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            if response.status not in (200, 204):
                raise RuntimeError(f"landing PUT returned {response.status}: url={url!r}")
    except urllib.error.HTTPError as error:
        response_body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"landing PUT failed: url={url!r}, status={error.code}, response={response_body!r}"
        ) from error


def land_and_commit(
    dataset_id: str,
    source_system: str,
    payloads: list[Payload],
    batch_id: str | None = None,
) -> tuple[dict[str, object], list[str], float, float]:
    started = time.perf_counter()
    presign = request_json(
        f"{API_URL}/v1/uploads/presign",
        "POST",
        {
            "dataset_id": dataset_id,
            "source_system": source_system,
            "items": [{"original_name": payload.original_name} for payload in payloads],
        },
    )
    targets = require_list(presign.get("items"), "items")
    if len(targets) != len(payloads):
        raise RuntimeError(f"presign returned {len(targets)} slots for {len(payloads)} items")
    presign_seconds = time.perf_counter() - started

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=CONCURRENCY) as executor:
        list(
            executor.map(
                lambda pair: put_object(str(pair[0]["url"]), pair[1].content),  # type: ignore[index]
                zip(targets, payloads, strict=True),
            )
        )
    upload_seconds = time.perf_counter() - started

    landing_keys = [str(target["landing_key"]) for target in targets]  # type: ignore[index]
    report = request_json(
        f"{API_URL}/v1/ingest/commit",
        "POST",
        {
            "batch_id": batch_id or uuid4().hex,
            "dataset_id": dataset_id,
            "source_system": source_system,
            "items": [
                {
                    "landing_key": key,
                    "original_name": payload.original_name,
                    "original_path": f"/mnt/source/{payload.original_name}",
                    "attrs": {"class": "benchmark"},
                }
                for key, payload in zip(landing_keys, payloads, strict=True)
            ],
        },
    )
    return report, landing_keys, presign_seconds, upload_seconds


def land_annotation(
    dataset_id: str,
    task: str,
    annotation_format: str,
    media_type: str,
    original_name: str,
    content: bytes,
    assets: list[str],
    supersedes: str | None,
) -> tuple[dict[str, object], bytes]:
    presign = request_json(
        f"{API_URL}/v1/annotations/presign",
        "POST",
        {
            "dataset_id": dataset_id,
            "source_system": "smoke-annotations",
            "items": [{"original_name": original_name}],
        },
    )
    targets = require_list(presign.get("items"), "items")
    if len(targets) != 1 or not isinstance(targets[0], dict):
        raise RuntimeError(f"annotation presign returned an invalid target: {targets!r}")
    target = targets[0]
    put_object(str(target["url"]), content)
    annotation_set_id = str(uuid4())
    response = request_json(
        f"{API_URL}/v1/annotations/commit",
        "POST",
        {
            "annotation_set_id": annotation_set_id,
            "dataset_id": dataset_id,
            "task": task,
            "annotation_format": annotation_format,
            "media_type": media_type,
            "source_system": "smoke-annotations",
            "original_name": original_name,
            "original_path": f"/exports/{original_name}",
            "landing_key": str(target["landing_key"]),
            "created_by": "smoke",
            "assets": assets,
            "metadata": {"producer": "integration-test"},
            "supersedes": supersedes,
        },
    )
    replay = request_json(
        f"{API_URL}/v1/annotations/commit",
        "POST",
        {
            "annotation_set_id": annotation_set_id,
            "dataset_id": dataset_id,
            "task": task,
            "annotation_format": annotation_format,
            "media_type": media_type,
            "source_system": "smoke-annotations",
            "original_name": original_name,
            "original_path": f"/exports/{original_name}",
            "landing_key": str(target["landing_key"]),
            "created_by": "smoke",
            "assets": assets,
            "metadata": {"producer": "integration-test"},
            "supersedes": supersedes,
        },
    )
    if replay.get("replayed") is not True:
        raise RuntimeError(f"annotation commit replay was not idempotent: {replay!r}")
    return response, content


def main() -> None:
    dataset_id = str(uuid4())
    # Server bắt buộc dataset đã đăng ký ngay ở tầng presign (require_dataset
    # trong app.py) — áp dụng cho MỌI client (CLI, UI, NiFi), không phải quy
    # ước riêng của từng client. Smoke test cũng phải đăng ký trước khi ingest.
    # owner không còn là field client-supplied: server tự gán từ API key đã
    # xác thực (xem models.py::DatasetCreateRequest, register_dataset.py).
    request_json(
        f"{API_URL}/v1/datasets",
        "POST",
        {
            "dataset_id": dataset_id,
            "slug": f"smoke/{dataset_id[:8]}",
            "pretty_name": f"Smoke test {dataset_id[:8]}",
        },
    )
    payloads = [build_payload(index) for index in range(ASSET_COUNT)]

    presign_seconds = 0.0
    upload_seconds = 0.0
    commit_started = time.perf_counter()
    total_new = 0
    for offset in range(0, ASSET_COUNT, BATCH_SIZE):
        page = payloads[offset : offset + BATCH_SIZE]
        report, _, presign_time, upload_time = land_and_commit(dataset_id, "smoke", page)
        presign_seconds += presign_time
        upload_seconds += upload_time
        total_new += require_int(report.get("n_new"), "n_new")
        if require_int(report.get("n_corrupt"), "n_corrupt") != 0:
            raise RuntimeError(f"valid PNGs were quarantined: report={report!r}")
        item_results = require_list(report.get("items"), "items")
        returned_hashes = [
            str(item["content_sha256"])
            for item in item_results
            if isinstance(item, dict)
        ]
        if returned_hashes != [payload.sha256 for payload in page]:
            raise RuntimeError(f"ingest item mappings are wrong: report={report!r}")
    commit_seconds = time.perf_counter() - commit_started - presign_seconds - upload_seconds
    if total_new != ASSET_COUNT:
        raise RuntimeError(f"expected {ASSET_COUNT} new images, got {total_new}")

    # ── Bất biến 1: đường dẫn chính là checksum ───────────────────────────────
    sample = payloads[0]
    image = request_json(f"{API_URL}/v1/images/{sample.sha256}", "GET", None)
    expected_key = f"{BLOBS_ROOT}img/sha256/{sample.sha256[0:2]}/{sample.sha256[2:4]}/{sample.sha256}"
    if image.get("s3_key") != expected_key:
        raise RuntimeError(f"CAS key is wrong: expected={expected_key!r}, actual={image.get('s3_key')!r}")
    with urllib.request.urlopen(str(image["url"]), timeout=60) as response:
        stored = response.read()
    if hashlib.sha256(stored).hexdigest() != sample.sha256:
        raise RuntimeError("bytes stored under the CAS key do not hash back to that key")
    if image.get("width") != IMAGE_EDGE or image.get("mime") != "image/png":
        raise RuntimeError(f"probe metadata is wrong: image={image!r}")

    # ── Bất biến 2: nộp lại cùng nội dung không tốn thêm byte ─────────────────
    dedup_report, _, _, _ = land_and_commit(dataset_id, "smoke-again", payloads[:100])
    if require_int(dedup_report.get("n_new"), "n_new") != 0:
        raise RuntimeError(f"resubmitting known content created new images: {dedup_report!r}")
    if require_int(dedup_report.get("n_dup_in_lake"), "n_dup_in_lake") != 100:
        raise RuntimeError(f"dedup counter is wrong: {dedup_report!r}")

    # ── Bất biến 3: phát lại một batch là idempotent ──────────────────────────
    replay_id = uuid4().hex
    first, keys, _, _ = land_and_commit(dataset_id, "replay", payloads[:50], batch_id=replay_id)
    second = request_json(
        f"{API_URL}/v1/ingest/commit",
        "POST",
        {
            "batch_id": replay_id,
            "dataset_id": dataset_id,
            "source_system": "replay",
            "items": [
                {
                    "landing_key": key,
                    "original_name": payload.original_name,
                    "original_path": f"/mnt/source/{payload.original_name}",
                    "attrs": {"class": "benchmark"},
                }
                for key, payload in zip(keys, payloads[:50], strict=True)
            ],
        },
    )
    if second.get("replayed") is not True or second.get("n_scanned") != first.get("n_scanned"):
        raise RuntimeError(f"replaying a committed batch was not idempotent: {second!r}")

    # ── Bất biến 4: file hỏng đi vào quarantine ───────────────────────────────
    broken = Payload(content=b"this is not an image", sha256="", original_name="broken.png")
    broken_report, _, _, _ = land_and_commit(dataset_id, "broken", [broken])
    if require_int(broken_report.get("n_corrupt"), "n_corrupt") != 1:
        raise RuntimeError(f"a non-image was accepted: {broken_report!r}")
    broken_items = require_list(broken_report.get("items"), "items")
    if (
        len(broken_items) != 1
        or not isinstance(broken_items[0], dict)
        or broken_items[0].get("status") != "quarantined"
        or not isinstance(broken_items[0].get("error"), str)
    ):
        raise RuntimeError(f"quarantine item result is incomplete: report={broken_report!r}")

    # ── Annotation: original COCO, mask PNG, VLM JSON and YOLO relabel ─────────
    detection_bytes = json.dumps(
        {
            "images": [{"id": 1, "file_name": payloads[0].original_name}],
            "annotations": [{"id": 1, "image_id": 1, "bbox": [2, 3, 20, 21]}],
        },
        separators=(",", ":"),
    ).encode("utf-8")
    detection, detection_bytes = land_annotation(
        dataset_id,
        "object-detection",
        "coco",
        "application/json",
        "instances.json",
        detection_bytes,
        [payloads[0].sha256],
        None,
    )
    segmentation_bytes = png_bytes(RUN_SALT + ASSET_COUNT + 1)
    segmentation, segmentation_bytes = land_annotation(
        dataset_id,
        "image-segmentation",
        "mask-png",
        "image/png",
        "image-000000-mask.png",
        segmentation_bytes,
        [payloads[0].sha256],
        None,
    )
    # JSONL thật: mỗi dòng một record. Một JSON object đơn lẻ không phải JSONL,
    # và `jsonl` là format đã đăng ký cho task image-text-to-text.
    vlm_bytes = (
        json.dumps(
            {
                "messages": [
                    {"role": "user", "content": "Compare the images."},
                    {"role": "assistant", "content": "They have different colors."},
                ]
            },
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")
    vlm, vlm_bytes = land_annotation(
        dataset_id,
        "image-text-to-text",
        "jsonl",
        "application/x-ndjson",
        "conversation.jsonl",
        vlm_bytes,
        [payloads[0].sha256, payloads[1].sha256],
        None,
    )
    relabel_bytes = b"0 0.5 0.5 0.4 0.4\n1 0.2 0.2 0.1 0.1\n"
    relabel, relabel_bytes = land_annotation(
        dataset_id,
        "object-detection",
        "yolo",
        "text/plain",
        "image-000000.txt",
        relabel_bytes,
        [payloads[0].sha256],
        str(detection["annotation_set_id"]),
    )
    annotation_artifacts = [
        (detection, detection_bytes),
        (segmentation, segmentation_bytes),
        (vlm, vlm_bytes),
        (relabel, relabel_bytes),
    ]
    for annotation_set, expected_bytes in annotation_artifacts:
        expected_hash = hashlib.sha256(expected_bytes).hexdigest()
        if annotation_set.get("content_sha256") != expected_hash:
            raise RuntimeError(f"annotation artifact hash is wrong: {annotation_set!r}")
        expected_key = (
            f"{BLOBS_ROOT}ann/sha256/{expected_hash[0:2]}/{expected_hash[2:4]}/{expected_hash}"
        )
        if annotation_set.get("s3_key") != expected_key:
            raise RuntimeError(
                f"annotation CAS key is wrong: expected={expected_key!r}, "
                f"actual={annotation_set.get('s3_key')!r}"
            )
        with urllib.request.urlopen(str(annotation_set["url"]), timeout=60) as response:
            stored_annotation = response.read()
        if stored_annotation != expected_bytes:
            raise RuntimeError("annotation bytes read from CAS differ from the uploaded artifact")
    if detection.get("assets") != [payloads[0].sha256]:
        raise RuntimeError(f"annotation asset links are wrong: {detection!r}")
    if relabel.get("supersedes") != detection.get("annotation_set_id"):
        raise RuntimeError(f"relabel did not preserve its supersedes link: {relabel!r}")
    annotation_search = request_json(
        f"{API_URL}/v1/annotation-sets/search",
        "POST",
        {
            "dataset_id": dataset_id,
            "asset_sha256": payloads[0].sha256,
            "limit": 10,
        },
    )
    linked_sets = require_list(annotation_search.get("items"), "items")
    if len(linked_sets) != 4:
        raise RuntimeError(
            f"annotation search returned the wrong linked sets: response={annotation_search!r}"
        )

    # ── Query: cursor quét hết, không trùng ───────────────────────────────────
    # Không lọc theo source_system: trùng original_name trong cùng dataset
    # luôn thay thế alias active cũ bất kể nguồn nộp (xem VERSIONING.md) — 100
    # trong 1000 tên đã bị nộp lại qua "smoke-again"/"replay" bên trên nên
    # alias active của chúng giờ mang source_system khác "smoke". Cái còn
    # đúng bất biến là: mỗi original_name có ĐÚNG 1 active alias, tổng vẫn
    # ASSET_COUNT — không phải "1000 alias cụ thể tới từ nguồn smoke".
    search_started = time.perf_counter()
    seen: set[str] = set()
    pages = 0
    cursor: str | None = None
    while True:
        page_response = request_json(
            f"{API_URL}/v1/assets/search",
            "POST",
            {
                "dataset_id": dataset_id,
                "attrs_contains": {"class": "benchmark"},
                "limit": 100,
                "cursor": cursor,
            },
        )
        pages += 1
        for item in require_list(page_response.get("items"), "items"):
            if not isinstance(item, dict):
                raise RuntimeError(f"search item must be an object: item={item!r}")
            alias_id = str(item["alias_id"])
            if alias_id in seen:
                raise RuntimeError(f"cursor pagination returned a duplicate alias: {alias_id}")
            seen.add(alias_id)
        next_cursor = page_response.get("next_cursor")
        if next_cursor is None:
            break
        cursor = str(next_cursor)
    search_seconds = time.perf_counter() - search_started
    if len(seen) != ASSET_COUNT:
        raise RuntimeError(f"cursor scan saw {len(seen)} aliases, expected {ASSET_COUNT}")

    # Không lọc source_system — cùng lý do đã ghi ở cursor scan bên trên:
    # payloads[0] nằm trong 100 phần tử đã bị nộp lại qua "smoke-again", nên
    # alias active của nó giờ mang source_system khác "smoke".
    shard_prefix = payloads[0].sha256[0:2]
    expected_shard = sum(payload.sha256.startswith(shard_prefix) for payload in payloads)
    shard_page = request_json(
        f"{API_URL}/v1/assets/search",
        "POST",
        {
            "dataset_id": dataset_id,
            "shard_prefix": shard_prefix,
            "limit": 500,
        },
    )
    shard_items = require_list(shard_page.get("items"), "items")
    if len(shard_items) != expected_shard:
        raise RuntimeError(
            f"shard query returned {len(shard_items)}, expected {expected_shard} "
            f"for prefix={shard_prefix!r}"
        )

    # ── Đóng gói version ─────────────────────────────────────────────────────
    version_name = f"smoke-{uuid4().hex[:8]}"
    freeze_started = time.perf_counter()
    version = request_json(
        f"{API_URL}/v1/versions",
        "POST",
        {
            "dataset_name": version_name,
            "dataset_version": "v1.0.0",
            # Nối version về dataset: thiếu nó thì /members trả 0 item (không
            # join được image_aliases để lấy field hiển thị) dù member_count
            # vẫn đúng — xem app.py::get_version_members.
            "dataset_id": dataset_id,
            "created_by": "smoke",
            "selector": {"dataset_id": dataset_id, "mime": "image/png"},
            "split": {"train": 80, "val": 10, "test": 10},
        },
    )
    freeze_seconds = time.perf_counter() - freeze_started
    member_count = require_int(version.get("member_count"), "member_count")
    if member_count != ASSET_COUNT:
        raise RuntimeError(f"version has {member_count} members, expected {ASSET_COUNT}")
    split_counts = version.get("split_counts")
    if not isinstance(split_counts, dict) or sum(split_counts.values()) != ASSET_COUNT:
        raise RuntimeError(f"split counts do not add up: {split_counts!r}")

    # Member giờ nằm trong Iceberg (partition theo dataset_name/dataset_version)
    # nên không còn một file parquet để tải và hash. Kiểm qua endpoint phân
    # trang: đọc hết member của version và đối chiếu số lượng với member_count
    # đã ghi trong dataset_versions.
    members_seen = 0
    cursor: int | None = None
    while True:
        query = "?limit=500" + (f"&cursor={cursor}" if cursor is not None else "")
        page = request_json(
            f"{API_URL}/v1/versions/{urllib.parse.quote(version_name, safe='')}"
            f"/v1.0.0/members{query}",
            "GET",
            None,
        )
        items = page.get("items")
        if not isinstance(items, list):
            raise RuntimeError(f"version members response has no items list: {page!r}")
        members_seen += len(items)
        next_cursor = page.get("next_cursor")
        if not isinstance(next_cursor, int):
            break
        cursor = next_cursor
    if members_seen != member_count:
        raise RuntimeError(
            f"version members endpoint returned {members_seen} rows, expected {member_count}"
        )

    expect_status(
        f"{API_URL}/v1/versions",
        "POST",
        {
            "dataset_name": version_name,
            "dataset_version": "v1.0.0",
            "dataset_id": dataset_id,
            "created_by": "smoke",
            "selector": {"dataset_id": dataset_id},
        },
        409,
    )

    stats = request_json(f"{API_URL}/v1/stats", "GET", None)
    total_seconds = presign_seconds + upload_seconds + commit_seconds
    print(
        json.dumps(
            {
                "dataset_id": dataset_id,
                "assets": ASSET_COUNT,
                "concurrency": CONCURRENCY,
                "presign_seconds": round(presign_seconds, 4),
                "upload_seconds": round(upload_seconds, 4),
                "commit_seconds": round(commit_seconds, 4),
                "total_seconds": round(total_seconds, 4),
                "assets_per_second": round(ASSET_COUNT / total_seconds, 2),
                "full_cursor_scan_ms": round(search_seconds * 1000, 2),
                "cursor_pages": pages,
                "shard_prefix": shard_prefix,
                "shard_matches": len(shard_items),
                "freeze_seconds": round(freeze_seconds, 4),
                "members_verified": members_seen,
                "split_counts": split_counts,
                "content_digest": version.get("content_digest"),
                "annotation_sets": len(annotation_artifacts),
                "annotation_asset_references": sum(
                    require_int(item.get("asset_reference_count"), "asset_reference_count")
                    for item, _ in annotation_artifacts
                ),
                "lake": stats,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
