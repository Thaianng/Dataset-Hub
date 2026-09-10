"""Nguồn dữ liệu xa để NiFi kéo về.

Ranh giới giữa hai đường nạp dữ liệu:

  file trên máy người dùng  -> POST /v1/uploads/direct  (byte qua API)
  dữ liệu đã ở S3 / URL     -> đăng ký nguồn, NiFi kéo  (byte không qua API)

NiFi không với tới ổ cứng của người dùng nên đường đầu không bỏ được; đường sau
tồn tại vì kéo hàng trăm nghìn object mà bắt chúng đi qua tiến trình API thì API
trở thành nút thắt, mất luôn retry/backpressure/provenance mà NiFi có sẵn.

API chỉ LIỆT KÊ nguồn thành từng item; việc tải byte là của NiFi.
"""

import json
import logging
import re
import urllib.error
import urllib.request
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote, unquote, urljoin, urlparse

from storage_api.errors import AnnotationValidationError
from storage_api.s3 import S3Connector

logger = logging.getLogger(__name__)

MAX_ITEMS_PER_SOURCE = 100_000
IMAGE_SUFFIXES = (
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".avif", ".heic",
)

# Collection archives represent a complete dataset. A raw .gz/.zst stream can
# wrap only one file, so it stays on the legacy NiFi path.
DATASET_ARCHIVE_SUFFIXES = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.zst", ".tzst")

# All archive suffixes recognized while listing remote sources. Collection
# archives are claimed by the backend worker; raw compressors remain on NiFi.
ARCHIVE_SUFFIXES = DATASET_ARCHIVE_SUFFIXES + (".gz", ".zst")

# Đuôi mà tầng sau CÓ xử lý riêng. Dùng để nhận ra "tên này đã đủ dùng chưa"
# khi suy filename từ URL — không phải để lọc file.
MEANINGFUL_SUFFIXES = ARCHIVE_SUFFIXES + IMAGE_SUFFIXES + (
    ".parquet", ".pdf", ".json", ".jsonl", ".ndjson", ".csv", ".txt", ".xml",
)

# Tham số query hay mang tên file thật khi path không mang. Thứ tự có ý nghĩa:
# tên rõ ràng nhất trước.
FILENAME_QUERY_KEYS = (
    "filename",
    "filepath",
    "response-content-disposition",
    "file",
    "name",
)

HF_TREE_PAGE_SIZE = 1000
HF_DATASET_URL_RE = re.compile(
    r"^https://huggingface\.co/datasets/(?P<repo>[^/?#]+(?:/[^/?#]+)?)/?(?:[?#].*)?$"
)


def parse_s3_uri(uri: str) -> tuple[str, str]:
    parsed = urlparse(uri)
    if parsed.scheme != "s3" or not parsed.netloc:
        raise AnnotationValidationError(
            f"S3 source must look like s3://bucket/prefix: uri={uri!r}"
        )
    return parsed.netloc, parsed.path.lstrip("/")


# Tham số cho biết URL có hạn dùng, và cách đọc thời điểm chết từ nó.
# 'expires'/'x-amz-expires' là SỐ GIÂY kể từ lúc ký (cần 'x-amz-date' mới
# tính ra được thời điểm tuyệt đối) nên chỉ dùng để NHẬN BIẾT; 'auth_key' của
# ModelScope và 'Expires' của CloudFront/GCS là timestamp Unix tuyệt đối.
_EXPIRY_EPOCH_KEYS = ("auth_key", "expires")
_EXPIRY_MARKER_KEYS = ("auth_key", "expires", "x-amz-expires", "se", "sig", "token")


def locator_expiry(locator: str) -> datetime | None:
    """Thời điểm URL hết hạn, hoặc None nếu không đọc được.

    Vì sao cần: `ingest_source_items.locator` lưu VĨNH VIỄN và được dùng lại
    ở mọi lượt claim, nhưng link người dùng dán có thể là link ký sẵn chết sau
    vài giờ. Bước duyệt file còn cộng thêm một khoảng chờ người bấm — dán link
    lúc 9h, đi họp, 11h quay lại bấm bắt đầu là link đã chết. Cảnh báo trên
    màn duyệt để người dùng biết mình không có cả buổi chiều để cân nhắc.

    Chỉ đọc được với tham số mang timestamp tuyệt đối. 'X-Amz-Expires' là số
    giây kể từ lúc ký nên không tự nó cho ra thời điểm — trường hợp đó
    locator_is_signed() vẫn True mà hàm này trả None, và UI cảnh báo chung
    chung thay vì nói sai một thời điểm cụ thể.
    """
    query = {k.lower(): v for k, v in parse_qs(urlparse(locator).query).items()}
    for key in _EXPIRY_EPOCH_KEYS:
        for value in query.get(key, []):
            # ModelScope: "<epoch>-<md5>-0-<md5>". CloudFront/GCS: "<epoch>".
            head = value.split("-", 1)[0]
            if not head.isdigit():
                continue
            epoch = int(head)
            # Loại giá trị vô nghĩa: 'Expires=0' (không cache) và những con số
            # quá nhỏ để là thời gian thật.
            if epoch < 1_000_000_000:
                continue
            try:
                return datetime.fromtimestamp(epoch, UTC)
            except (OverflowError, OSError, ValueError):
                return None
    return None


def locator_is_signed(locator: str) -> bool:
    """URL có dấu hiệu được ký/có hạn, kể cả khi không đọc ra được thời điểm."""
    query = {k.lower() for k in parse_qs(urlparse(locator).query)}
    return any(key in query for key in _EXPIRY_MARKER_KEYS)


def _has_meaningful_suffix(name: str) -> bool:
    lower = name.lower()
    return any(lower.endswith(suffix) for suffix in MEANINGFUL_SUFFIXES)


def derive_filename(locator: str) -> str:
    """Tên file để NiFi đặt vào flowfile — thứ QUYẾT ĐỊNH archive có được bung
    hay không ("Route archive vs single file" route thuần theo filename).

    Tính ở đây chứ không phải bằng Expression Language trong NiFi vì hai lý do.
    Thứ nhất, EL không có parser URL: lấy `filename=` ra khỏi query string cần
    ifElse lồng nhau, mà chính scripts/nifi_bootstrap/landing.py đã ghi rằng
    kiểu biểu thức đó viết sai HAI LẦN mà NiFi im lặng in phần sai ra làm
    literal thay vì báo lỗi. Thứ hai, ở đây test được.

    Ba tầng, từ tin cậy nhất:

      1. Basename của PATH, nếu nó đã có đuôi có nghĩa. Đây là đường của mọi
         nguồn bình thường (HF resolve URL, autoindex, presigned S3 — query
         string bị bỏ đúng như trước).
      2. Tham số query mang tên file, khi path không mang. Đây là đường của
         CDN kiểu ModelScope: path là hash LFS trần
         (`/lfs-objects/c8/d1/5504a411…`) còn đuôi thật nằm ở
         `?filename=vi.tar.zst`. Cắt query string ở tầng 1 là vứt luôn đuôi —
         đã gặp thật: 95,6 GB `.tar.zst` suy ra tên `5504a411…`, không khớp
         nhánh archive nào.
      3. Cùng lắm thì basename trần, hoặc 'download' nếu URL không có gì.

    Không đoán quá tay: chỉ nhận giá trị query NÀO có đuôi có nghĩa, nên một
    `?name=abc` bất kỳ không ghi đè được basename thật.
    """
    parsed = urlparse(locator)
    basename = unquote(parsed.path).rsplit("/", 1)[-1]
    if _has_meaningful_suffix(basename):
        return basename
    query = parse_qs(parsed.query)
    lowered = {key.lower(): values for key, values in query.items()}
    for key in FILENAME_QUERY_KEYS:
        for value in lowered.get(key, []):
            candidate = unquote(value)
            # Content-Disposition: attachment; filename="x.tar.zst"
            if "filename=" in candidate.lower():
                candidate = candidate.lower().split("filename=")[-1]
            candidate = candidate.strip().strip('";\' ').rsplit("/", 1)[-1]
            if _has_meaningful_suffix(candidate):
                return candidate
    return basename or "download"


def list_s3_source(s3: S3Connector, uri: str) -> list[tuple[str, int]]:
    """Liệt kê object ảnh dưới một prefix S3.

    Dùng chính credential của storage-api. Nguồn nằm ngoài phạm vi key đó sẽ
    lỗi ngay ở đây thay vì để NiFi thất bại lặng lẽ ở từng object một —
    credential Viettel bị whitelist theo đúng tên bucket nên chuyện này rất dễ
    xảy ra khi trỏ sang bucket khác.
    """
    bucket, prefix = parse_s3_uri(uri)
    items: list[tuple[str, int]] = []
    for key, size, _ in s3.list_objects(bucket, prefix):
        if not key.lower().endswith(IMAGE_SUFFIXES + ARCHIVE_SUFFIXES):
            continue
        items.append((key, size))
        if len(items) > MAX_ITEMS_PER_SOURCE:
            raise AnnotationValidationError(
                f"source has more than {MAX_ITEMS_PER_SOURCE} objects: uri={uri!r}. "
                "Chia nhỏ theo prefix con rồi đăng ký nhiều nguồn."
            )
    if not items:
        raise AnnotationValidationError(
            f"no image objects found under source: uri={uri!r}, "
            f"bucket={bucket!r}, prefix={prefix!r}"
        )
    return items


MS_DATASET_URL_RE = re.compile(
    r"^https://(?:www\.)?modelscope\.cn/datasets/(?P<repo>[^/?#]+/[^/?#]+)"
    r"(?:/(?:tree|files)/(?P<revision>[^/?#]+)(?P<root>(?:/[^?#]*)?))?/?(?:[?#].*)?$"
)
MS_API = "https://modelscope.cn/api/v1/datasets"
# ModelScope OSS chặn thẳng User-Agent rỗng ("denied by UA ACL = blacklist",
# đã xác nhận) — cùng lý do NiFi phải đặt UA thật ở "Fetch source object".
MS_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json",
}


def parse_modelscope_dataset_url(uri: str) -> tuple[str, str, str]:
    """-> (repo, revision, root). Nhận cả link repo lẫn link THƯ MỤC CON.

    Link thư mục con là dạng người dùng thực sự dán vào (họ đang đứng ở đúng
    thư mục muốn lấy), nên bỏ qua `root` sẽ liệt kê cả repo — với MonkeyDocv2
    là chênh lệch giữa một thư mục và toàn bộ kho.
    """
    match = MS_DATASET_URL_RE.match(uri)
    if match is None:
        raise AnnotationValidationError(
            "ModelScope source must look like "
            f"https://modelscope.cn/datasets/<org>/<name>[/tree/<rev>/<folder>]: uri={uri!r}"
        )
    return (
        match.group("repo"),
        match.group("revision") or "master",
        (match.group("root") or "").strip("/"),
    )


def modelscope_download_url(repo: str, revision: str, path: str) -> str:
    """URL tải một file. Sinh từ đường dẫn LOGIC, không phải link CDN người
    dùng dán vào.

    Đây là điểm khác nhau quan trọng với `kind="http"`: link CDN của ModelScope
    mang `auth_key=<hết-hạn>-<chữ-ký>` và chết sau vài giờ, trong khi
    `ingest_source_items.locator` lưu vĩnh viễn và được dùng lại ở mọi lượt
    claim. Lưu đường dẫn logic rồi sinh URL lúc claim thì link luôn tươi —
    đúng cách `kind="s3"` đang làm bằng presign_get().
    """
    return f"{MS_API}/{repo}/repo?Revision={quote(revision)}&FilePath={quote(path)}"


def _modelscope_tree(repo: str, revision: str, root: str) -> list[dict]:
    url = f"{MS_API}/{repo}/repo/tree?Revision={quote(revision)}"
    if root:
        url += f"&Root={quote(root)}"
    request = urllib.request.Request(url, headers=MS_HEADERS)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            payload = json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise AnnotationValidationError(
            f"could not list ModelScope dataset: repo={repo!r}, status={error.code}"
        ) from error
    except urllib.error.URLError as error:
        raise AnnotationValidationError(
            f"could not reach ModelScope: repo={repo!r}, {error.reason}"
        ) from error
    files = (payload.get("Data") or {}).get("Files")
    if not isinstance(files, list):
        raise AnnotationValidationError(
            f"unexpected ModelScope tree response: repo={repo!r}, root={root!r}"
        )
    return files


def list_modelscope_source(uri: str) -> list[tuple[str, int | None]]:
    """Liệt kê file trong một dataset ModelScope (hoặc một thư mục của nó).

    KHÔNG đệ quy: API tree trả về đúng một cấp, và một cấp là đúng cái người
    dùng đang nhìn khi họ copy link. Thư mục con muốn lấy thì dán link của
    chính nó — cùng quy ước với việc chia nhỏ prefix ở list_s3_source().

    Không lọc theo đuôi, cùng lý do với list_s3_source()/list_http_directory():
    server (probe_image, và nhánh bung archive của NiFi) mới là nơi quyết định
    cái gì dùng được. Màn duyệt file là nơi người dùng bỏ những thứ không cần.
    """
    repo, revision, root = parse_modelscope_dataset_url(uri)
    items: list[tuple[str, int | None]] = []
    for entry in _modelscope_tree(repo, revision, root):
        if entry.get("Type") != "blob":
            continue
        path = entry.get("Path")
        if not path:
            continue
        items.append((modelscope_download_url(repo, revision, path), entry.get("Size")))
        if len(items) > MAX_ITEMS_PER_SOURCE:
            raise AnnotationValidationError(
                f"ModelScope folder has more than {MAX_ITEMS_PER_SOURCE} files: uri={uri!r}."
            )
    if not items:
        raise AnnotationValidationError(
            f"no files found in ModelScope dataset: repo={repo!r}, root={root!r}. "
            "Thư mục có thể chỉ chứa thư mục con — dán link của chính thư mục con đó."
        )
    return items


def parse_huggingface_dataset_url(uri: str) -> str:
    match = HF_DATASET_URL_RE.match(uri)
    if match is None:
        raise AnnotationValidationError(
            "Hugging Face source must look like "
            f"https://huggingface.co/datasets/<org>/<name>: uri={uri!r}"
        )
    return match.group("repo")


HF_LINK_NEXT_RE = re.compile(r'<([^>]+)>;\s*rel="next"')


def iter_huggingface_tree(repo: str):
    """Yield từng file entry trong tree của một dataset HF, tự phân trang.

    Dùng API công khai (không cần token) — repo private cần thêm
    Authorization header, chưa hỗ trợ ở đây. Tách khỏi list_huggingface_source
    để list_huggingface_label_source() dùng lại được cùng logic phân trang,
    không quét lại tree hai lần bằng hai hàm riêng.

    Phân trang qua header `Link: <url>; rel="next"` (RFC 5988) — KHÔNG phải
    `X-Next-Cursor` như bản đầu tiên từng giả định (chưa kiểm chứng, chỉ
    đúng tình cờ vì dataset test đầu tiên có <1000 file nên không bao giờ
    phân trang). Xác nhận bằng test thật với dataset >1000 file: thiếu hẳn
    train/labels, chỉ vì trang đầu tiên (1000 entry) không đủ chứa nó.
    """
    url = f"https://huggingface.co/api/datasets/{repo}/tree/main?recursive=true&limit={HF_TREE_PAGE_SIZE}"
    while url:
        request = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
                entries = json.loads(response.read())
                link_header = response.headers.get("Link")
        except urllib.error.HTTPError as error:
            raise AnnotationValidationError(
                f"could not list Hugging Face dataset: repo={repo!r}, status={error.code}"
            ) from error
        except urllib.error.URLError as error:
            raise AnnotationValidationError(
                f"could not reach Hugging Face: repo={repo!r}, {error.reason}"
            ) from error
        if not isinstance(entries, list):
            raise AnnotationValidationError(
                f"unexpected Hugging Face tree response: repo={repo!r}"
            )
        for entry in entries:
            if entry.get("type") == "file":
                yield entry
        match = HF_LINK_NEXT_RE.search(link_header) if link_header else None
        url = match.group(1) if match else None


def list_huggingface_source(repo: str) -> list[tuple[str, int | None]]:
    """Liệt kê file ảnh trong một dataset HF. URL trả về là resolve URL tải
    trực tiếp; NiFi tải qua đúng cơ chế kind="http" đã có, không cần biết gì
    về Hugging Face.

    Trả rỗng (KHÔNG raise) khi repo không có file ảnh rời — caller
    (expand_source) coi đây là tín hiệu để thử kind="huggingface-parquet"
    thay vì kết luận ngay là lỗi, vì nhiều dataset HF hiện đại chỉ có
    .parquet với ảnh nhúng byte trong cột, không có file ảnh rời nào."""
    items: list[tuple[str, int | None]] = []
    for entry in iter_huggingface_tree(repo):
        path = entry.get("path", "")
        if not path.lower().endswith(IMAGE_SUFFIXES + ARCHIVE_SUFFIXES):
            continue
        resolve_url = f"https://huggingface.co/datasets/{repo}/resolve/main/{path}"
        items.append((resolve_url, entry.get("size")))
        if len(items) > MAX_ITEMS_PER_SOURCE:
            raise AnnotationValidationError(
                f"source has more than {MAX_ITEMS_PER_SOURCE} objects: repo={repo!r}. "
                "Chia nhỏ theo subfolder rồi đăng ký nhiều nguồn."
            )
    return items


# Đuôi -> split gốc, đối chiếu THEO TỪNG SEGMENT thư mục hoặc prefix tên
# file, dùng chung cho hai nơi: parquet_split.py (đoán từ tên file
# train-00002-of-00010.parquet của HuggingFace) và detect_split_from_path()
# dưới đây (đoán từ đường dẫn bên trong archive .zip/.tar, vd
# "train/images/x.jpg"). Không phải chuẩn chính thức nào, chỉ là quy ước
# phổ biến — sai lệch (vd thư mục tên "train_backup") coi là chấp nhận
# được, vì mục đích chỉ là gợi ý tốt hơn random-hash, không phải yêu cầu
# chính xác tuyệt đối.
SPLIT_NAME_PATTERNS: tuple[tuple[str, str], ...] = (
    ("train", "train"),
    ("validation", "val"),
    ("valid", "val"),
    ("val", "val"),
    ("test", "test"),
)


def _match_split_token(token: str) -> str | None:
    token = token.lower()
    for prefix, split_name in SPLIT_NAME_PATTERNS:
        if token == prefix or token.startswith(prefix + "-") or token.startswith(prefix + "_"):
            return split_name
    return None


def detect_split_from_path(original_path: str | None) -> str | None:
    """Đoán split gốc (train/val/test) từ ĐƯỜNG DẪN THƯ MỤC — dùng cho ảnh
    tới từ archive .zip/.tar có cấu trúc con (vd "train/images/x.jpg",
    "test/labels/y.txt") mà NiFi bung ra, xem scripts/bootstrap_nifi.py
    processor "Tag path from archive entry" (gán source.path = ${path} từ
    UnpackContent, giữ nguyên thư mục gốc trong archive).

    Dò TỪNG SEGMENT của path (không chỉ segment đầu) vì thư mục con có thể
    lồng ở bất kỳ cấp nào (vd "dataset/v2/train/images/"). Segment đầu
    tiên khớp được ưu tiên (đọc từ ngoài vào trong).

    Trả None nếu path rỗng hoặc không segment nào khớp — caller khi đó
    không gán attrs["split"], để freeze_version() chia theo tỷ lệ mà người
    tạo version đã khai (xem manifest.py::resolve_split).
    """
    if not original_path:
        return None
    for segment in original_path.replace("\\", "/").split("/"):
        if not segment:
            continue
        matched = _match_split_token(segment)
        if matched is not None:
            return matched
    return None


def list_huggingface_parquet_source(repo: str) -> list[tuple[str, int | None]]:
    """Liệt kê file .parquet trong một dataset HF — dùng khi repo không có
    ảnh rời (xem list_huggingface_source). Mỗi file .parquet là MỘT item;
    NiFi tải nguyên file qua kind="http" như bình thường, Storage API tách
    ảnh+nhãn ra khỏi nó sau khi land (xem storage_api/parquet_split.py)."""
    items: list[tuple[str, int | None]] = []
    for entry in iter_huggingface_tree(repo):
        path = entry.get("path", "")
        if not path.lower().endswith(".parquet"):
            continue
        resolve_url = f"https://huggingface.co/datasets/{repo}/resolve/main/{path}"
        items.append((resolve_url, entry.get("size")))
        if len(items) > MAX_ITEMS_PER_SOURCE:
            raise AnnotationValidationError(
                f"source has more than {MAX_ITEMS_PER_SOURCE} parquet files: repo={repo!r}."
            )
    if not items:
        raise AnnotationValidationError(
            f"no image files or parquet files found in Hugging Face dataset: repo={repo!r}"
        )
    return items


# Đuôi -> annotation_format, khớp đúng annotation_formats.file_extensions
# trong schema.sql. .json cố ý KHÔNG map — quá chung chung để đoán an toàn
# (có thể là COCO, có thể là metadata không phải nhãn); chỉ nhận .json khi
# tên file gợi ý rõ ràng, xem detect_annotation_format().
LABEL_SUFFIX_TO_FORMAT: dict[str, str] = {
    ".txt": "yolo",
    ".xml": "voc-xml",
    ".jsonl": "jsonl",
    ".ndjson": "jsonl",
    ".csv": "csv",
    ".parquet": "parquet",
}
COCO_NAME_HINTS = ("coco", "annotation", "instances", "labels")


def detect_annotation_format(path: str) -> str | None:
    """Đoán annotation_format từ tên/đuôi file — KHÔNG mở nội dung.

    Trả None nếu không đủ tin cậy để đoán (để item đó bị bỏ qua thay vì gán
    nhầm format, dẫn tới commit thất bại hàng loạt). Đây là lý do
    `.json` trần không map thẳng: chỉ nhận nếu tên gợi ý rõ nó là nhãn
    (vd "_annotations.coco.json", "instances_train.json"), tránh vơ nhầm một
    file JSON metadata bất kỳ trong repo.
    """
    lower = path.lower()
    for suffix, annotation_format in LABEL_SUFFIX_TO_FORMAT.items():
        if lower.endswith(suffix):
            return annotation_format
    if lower.endswith(".json"):
        filename = lower.rsplit("/", 1)[-1]
        if any(hint in filename for hint in COCO_NAME_HINTS):
            return "coco"
        return None
    return None


# annotation_format -> task mặc định khi tự động import, khớp
# task_definitions.allowed_formats trong schema.sql. Chọn task đầu tiên
# trong allowed_formats của mỗi format ở đó mà có nghĩa cho ảnh (Computer
# Vision) — object-detection cho format có toạ độ box, image-classification
# cho format phẳng hơn (jsonl/csv thường là nhãn lớp, không box).
ANNOTATION_FORMAT_TO_TASK: dict[str, str] = {
    "coco": "object-detection",
    "yolo": "object-detection",
    "voc-xml": "object-detection",
    "mask-png": "image-segmentation",
    "jsonl": "image-classification",
    "csv": "image-classification",
    "parquet": "image-feature-extraction",
}


def list_huggingface_label_source(repo: str) -> list[tuple[str, int | None]]:
    """Liệt kê file NHÃN (không phải ảnh) trong một dataset HF.

    Dùng ở PHA 2, sau khi nguồn ảnh (kind="huggingface") đã kéo xong —
    commit_annotation() đòi ảnh đã active trong dataset trước khi chấp nhận
    annotation set tham chiếu tới chúng, nên không thể liệt kê/kéo nhãn cùng
    lúc với ảnh. Locator ở đây vẫn là URL resolve, NiFi tải qua kind="http"
    y hệt nguồn ảnh — chỉ khác bước sau khi land, xem
    scripts/bootstrap_nifi.py nhánh "HF label commit".
    """
    items: list[tuple[str, int | None]] = []
    for entry in iter_huggingface_tree(repo):
        path = entry.get("path", "")
        if detect_annotation_format(path) is None:
            continue
        resolve_url = f"https://huggingface.co/datasets/{repo}/resolve/main/{path}"
        items.append((resolve_url, entry.get("size")))
        if len(items) > MAX_ITEMS_PER_SOURCE:
            raise AnnotationValidationError(
                f"source has more than {MAX_ITEMS_PER_SOURCE} label files: repo={repo!r}."
            )
    return items


MAX_DIRECTORY_DEPTH = 20
DIRECTORY_LISTING_TIMEOUT_SECONDS = 30


def _looks_like_directory_listing(uri: str) -> bool:
    """HEAD trước khi tải: URL không kết thúc "/" nhưng server vẫn trả về
    HTML (autoindex một số server không thêm "/" cuối, vd một số cấu hình
    nginx cũ) — kiểm Content-Type để không tưởng nhầm 1 file .html thật là
    thư mục. Coi mọi lỗi mạng/HEAD không hỗ trợ là "không phải thư mục"
    (an toàn hơn — rơi về hành vi cũ, một URL một object, thay vì crawl
    nhầm một endpoint API trả JSON/binary)."""
    try:
        request = urllib.request.Request(uri, method="HEAD")
        with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
            content_type = response.headers.get("Content-Type", "")
    except Exception:  # noqa: BLE001 — HEAD lỗi không phải tín hiệu "là thư mục"
        return False
    return content_type.split(";")[0].strip().lower() == "text/html"


class _DirectoryListingParser(HTMLParser):
    """Trích mọi href trong trang autoindex kiểu Apache/nginx. Không dùng
    thư viện parse HTML ngoài (lxml/bs4) — html.parser là stdlib, đủ cho
    nhu cầu duy nhất ở đây là đọc thuộc tính href của thẻ <a>."""

    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "a":
            return
        for name, value in attrs:
            if name == "href" and value:
                self.hrefs.append(value)


# Href autoindex hay chèn thêm để sắp xếp cột, không phải entry thật.
_DIRECTORY_LISTING_IGNORE_HREFS = ("../", "..", "?", "/")


def _list_directory_entries(uri: str) -> list[tuple[str, bool]]:
    """Trả [(absolute_url, is_directory)] các entry TRỰC TIẾP trong một
    trang mục lục — không đệ quy (list_http_directory bên dưới lo đệ quy)."""
    request = urllib.request.Request(uri, headers={"Accept": "text/html"})
    try:
        with urllib.request.urlopen(  # noqa: S310
            request, timeout=DIRECTORY_LISTING_TIMEOUT_SECONDS
        ) as response:
            html = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as error:
        raise AnnotationValidationError(
            f"could not list HTTP directory: uri={uri!r}, status={error.code}"
        ) from error
    except urllib.error.URLError as error:
        raise AnnotationValidationError(
            f"could not reach HTTP directory: uri={uri!r}, {error.reason}"
        ) from error
    parser = _DirectoryListingParser()
    parser.feed(html)
    entries: list[tuple[str, bool]] = []
    seen: set[str] = set()
    for href in parser.hrefs:
        if href.startswith(_DIRECTORY_LISTING_IGNORE_HREFS) or href.startswith(("http://", "https://", "#", "mailto:")):
            # Href tuyệt đối trỏ ra ngoài thư mục hiện tại (banner quảng
            # cáo, link "về trang chủ" một số server autoindex chèn thêm)
            # bị loại — chỉ nhận href TƯƠNG ĐỐI, nằm trong chính thư mục
            # đang liệt kê.
            continue
        absolute_url = urljoin(uri, href)
        if not absolute_url.startswith(uri):
            continue
        if absolute_url in seen:
            continue
        seen.add(absolute_url)
        entries.append((absolute_url, absolute_url.endswith("/")))
    return entries


def list_http_directory(uri: str) -> list[tuple[str, int | None]]:
    """Crawl ĐỆ QUY một trang mục lục HTTP (autoindex Apache/nginx), liệt
    kê MỌI file trong mọi thư mục con — không chỉ ảnh: archive .zip/.tar
    cũng được liệt kê nguyên vẹn, NiFi tự bung đệ quy sau khi land (xem
    scripts/bootstrap_nifi.py, "tagged entry -> route archive again").
    Không lọc theo đuôi file ở đây — cùng triết lý với list_s3_source():
    server (probe_image ở Storage API) mới là nơi quyết định cái gì là ảnh
    hợp lệ, tránh bỏ sót file vì đoán sai đuôi.

    MAX_DIRECTORY_DEPTH chặn đệ quy vô hạn nếu autoindex có liên kết vòng
    (hiếm nhưng có thể xảy ra với cấu hình symlink lỗi)."""
    items: list[tuple[str, int | None]] = []
    stack: list[tuple[str, int]] = [(uri, 0)]
    visited: set[str] = set()
    while stack:
        current_uri, depth = stack.pop()
        if current_uri in visited:
            continue
        visited.add(current_uri)
        if depth > MAX_DIRECTORY_DEPTH:
            raise AnnotationValidationError(
                f"HTTP directory listing exceeds max depth ({MAX_DIRECTORY_DEPTH}): "
                f"uri={uri!r}. Có thể có liên kết vòng trong autoindex."
            )
        for entry_url, is_directory in _list_directory_entries(current_uri):
            if is_directory:
                stack.append((entry_url, depth + 1))
                continue
            items.append((entry_url, None))
            if len(items) > MAX_ITEMS_PER_SOURCE:
                raise AnnotationValidationError(
                    f"HTTP directory has more than {MAX_ITEMS_PER_SOURCE} files: uri={uri!r}. "
                    "Chia nhỏ theo thư mục con rồi đăng ký nhiều nguồn."
                )
    return items


def expand_source(s3: S3Connector, kind: str, uri: str) -> list[tuple[str, int | None]]:
    if kind == "s3":
        return [(key, size) for key, size in list_s3_source(s3, uri)]
    if kind == "http":
        parsed = urlparse(uri)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise AnnotationValidationError(f"HTTP source must be an absolute URL: uri={uri!r}")
        # URL kết thúc bằng "/" HOẶC server trả về trang HTML (autoindex
        # kiểu Apache/nginx) -> coi là mục lục thư mục, crawl đệ quy để
        # liệt kê MỌI file bên trong (kể cả thư mục con lồng nhau). URL trỏ
        # thẳng một file (mở rộng ảnh, .zip, .parquet...) giữ NGUYÊN hành vi
        # cũ: một URL là một object, không đoán nội dung.
        if uri.endswith("/") or _looks_like_directory_listing(uri):
            items = list_http_directory(uri)
            if not items:
                raise AnnotationValidationError(
                    f"no files found under HTTP directory listing: uri={uri!r}"
                )
            return items
        return [(uri, None)]
    if kind == "huggingface":
        repo = parse_huggingface_dataset_url(uri)
        items = list_huggingface_source(repo)
        if items:
            return items
        # Không có ảnh rời — thử coi đây là dataset dạng Parquet-only (ảnh
        # nhúng byte trong cột, kiểu HF Datasets hiện đại). register_source()
        # đổi kind thực lưu xuống DB thành "huggingface-parquet" khi nhánh
        # này chạy, xem app.py::register_source.
        return list_huggingface_parquet_source(repo)
    if kind == "huggingface-labels":
        repo = parse_huggingface_dataset_url(uri)
        return list_huggingface_label_source(repo)
    if kind == "huggingface-parquet":
        repo = parse_huggingface_dataset_url(uri)
        return list_huggingface_parquet_source(repo)
    if kind == "modelscope":
        return list_modelscope_source(uri)
    raise AnnotationValidationError(f"unknown source kind: kind={kind!r}")
