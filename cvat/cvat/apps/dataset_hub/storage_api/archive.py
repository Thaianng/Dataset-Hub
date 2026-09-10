"""Bung file ZIP thành từng entry để đưa vào landing.

Một file ZIP do người ngoài nộp là dữ liệu không tin được, nên mọi giới hạn ở
đây là bắt buộc chứ không phải tinh chỉnh:

* **Zip bomb** — 42.zip nén 42KB bung ra 4.5PB. Phải chặn theo kích thước đã
  KHAI BÁO trong header trước khi giải nén, và kiểm lại theo byte thật sau khi
  giải nén (header có thể nói dối).
* **Path traversal** — entry tên `../../etc/passwd` hay `/etc/passwd`. Ở đây
  không ghi ra filesystem nên không bị RCE, nhưng tên vẫn đi vào
  `image_aliases.original_name` và làm hỏng việc khớp nhãn, nên chuẩn hoá luôn.
* **Số lượng entry** — một zip vài triệu file rỗng làm nghẽn vòng lặp landing.
"""

import io
import zipfile
from collections.abc import Iterator
from pathlib import PurePosixPath

MAX_ENTRIES = 10_000
MAX_TOTAL_UNCOMPRESSED_BYTES = 8 * 1024 * 1024 * 1024
# Tỉ lệ nén thực tế của ảnh gần 1:1; text đạt ~10:1. Vượt 200:1 gần như chắc
# chắn là zip bomb chứ không phải dữ liệu thật.
MAX_COMPRESSION_RATIO = 200
# macOS nhét thư mục này vào mọi zip; nó không phải dữ liệu người dùng.
IGNORED_PREFIXES = ("__MACOSX/",)


class ArchiveError(ValueError):
    """Zip không dùng được. Message đi thẳng ra người dùng nên phải nói rõ vì sao."""


def safe_entry_name(raw_name: str) -> str | None:
    """Chuẩn hoá tên entry, trả None nếu entry cần bỏ qua.

    Giữ lại cấu trúc thư mục vì nó có ý nghĩa (`train/cat/001.jpg`) và việc khớp
    nhãn dùng chính đường dẫn này.
    """
    name = raw_name.replace("\\", "/")
    if name.endswith("/") or not name.strip():
        return None
    if any(name.startswith(prefix) for prefix in IGNORED_PREFIXES):
        return None
    parts = [
        part
        for part in PurePosixPath(name).parts
        if part not in ("", ".", "..", "/")
    ]
    if not parts:
        return None
    if PurePosixPath(name).name.startswith("."):
        return None
    return "/".join(parts)


def expand_zip(content: bytes, per_file_limit: int) -> Iterator[tuple[str, bytes]]:
    """Sinh (tên entry, byte). Ném ArchiveError khi zip hỏng hoặc vượt giới hạn."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as error:
        raise ArchiveError(f"không phải file ZIP hợp lệ: {error}") from error

    infos = [info for info in archive.infolist() if not info.is_dir()]
    if len(infos) > MAX_ENTRIES:
        raise ArchiveError(
            f"zip có quá nhiều entry: entries={len(infos)}, limit={MAX_ENTRIES}"
        )

    # Kiểm theo kích thước khai báo TRƯỚC khi giải nén một byte nào.
    declared_total = sum(info.file_size for info in infos)
    if declared_total > MAX_TOTAL_UNCOMPRESSED_BYTES:
        raise ArchiveError(
            "zip khai báo kích thước giải nén vượt giới hạn: "
            f"declared_bytes={declared_total}, limit={MAX_TOTAL_UNCOMPRESSED_BYTES}"
        )
    if content and declared_total / len(content) > MAX_COMPRESSION_RATIO:
        raise ArchiveError(
            "tỉ lệ nén bất thường, nghi zip bomb: "
            f"ratio={declared_total / len(content):.0f}:1, limit={MAX_COMPRESSION_RATIO}:1"
        )

    emitted = 0
    written = 0
    for info in infos:
        name = safe_entry_name(info.filename)
        if name is None:
            continue
        if info.file_size > per_file_limit:
            raise ArchiveError(
                f"entry vượt giới hạn mỗi file: entry={name!r}, "
                f"size_bytes={info.file_size}, limit={per_file_limit}"
            )
        with archive.open(info) as handle:
            # Đọc dư một byte để phát hiện header nói dối về file_size.
            data = handle.read(per_file_limit + 1)
        if len(data) > per_file_limit:
            raise ArchiveError(
                f"entry lớn hơn kích thước đã khai báo trong header: entry={name!r}"
            )
        written += len(data)
        if written > MAX_TOTAL_UNCOMPRESSED_BYTES:
            raise ArchiveError(
                "tổng byte giải nén vượt giới hạn giữa chừng — header đã khai báo sai: "
                f"written_bytes={written}, limit={MAX_TOTAL_UNCOMPRESSED_BYTES}"
            )
        emitted += 1
        yield name, data

    if emitted == 0:
        raise ArchiveError("zip không có entry nào dùng được")
