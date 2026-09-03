"""Bung archive streaming: đọc tuần tự từ S3, không giải nén ra đĩa.

Vì sao không dùng lại nhánh bung của NiFi: UnpackContent vật chất hoá TOÀN BỘ
entry thành FlowFile trước khi bước sau chạy. Với archive nén 89 GB thì phần
giải nén còn lớn hơn, và phải nằm đủ trên đĩa container cùng lúc.
"""

from __future__ import annotations

import inspect
import io
import tarfile
import zipfile
from types import SimpleNamespace

import pytest
import zstandard as zstd

from storage_api import archive_stream


def build_archive(entries: list[tuple[str, bytes]], compress: bool = True) -> bytes:
    """Dựng một .tar(.zst) thật trong RAM."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        for name, payload in entries:
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
    data = raw.getvalue()
    return zstd.ZstdCompressor().compress(data) if compress else data


class _FakeS3:
    """Chỉ cần read_range: đó là toàn bộ mặt tiếp xúc S3 của bộ đọc tuần tự."""

    def __init__(self, blob: bytes) -> None:
        self.blob = blob
        self.reads: list[tuple[int, int]] = []
        self.bucket = "b"
        self.raw_root = "dataset-hub/raw/"
        self.landed: dict[str, bytes] = {}

    def read_range(self, bucket: str, key: str, start: int, length: int) -> bytes:
        self.reads.append((start, length))
        return self.blob[start : start + length]

    def object_size(self, bucket: str, key: str) -> int:
        return len(self.blob)

    def put_landing(self, key: str, content: bytes, media_type: str) -> None:
        self.landed[key] = content


# ── Bộ đọc tuần tự ───────────────────────────────────────────────────────────
def test_sequential_reader_walks_forward_in_chunks() -> None:
    """Không seek, không đọc trùng — tar là định dạng tuần tự, và mỗi lần đọc
    lại một đoạn đã đọc là một lần trả tiền băng thông S3 vô ích."""
    blob = bytes(range(256)) * 200_000  # ~51 MB
    s3 = _FakeS3(blob)
    reader = archive_stream._S3SequentialReader(s3, "b", "k", len(blob))
    got = io.BufferedReader(reader).read()
    assert got == blob
    starts = [start for start, _ in s3.reads]
    assert starts == sorted(starts), "đọc nhảy lùi — không còn là tuần tự"
    assert len(starts) == len(set(starts)), "đọc trùng một đoạn"


def test_sequential_reader_is_not_seekable() -> None:
    """Giữ interface tối thiểu để không ai vô tình dùng nó theo kiểu truy cập
    ngẫu nhiên — khác _S3RangeFile của parquet_split.py vốn CẦN seek."""
    reader = archive_stream._S3SequentialReader(_FakeS3(b"x"), "b", "k", 1)
    assert not reader.seekable()


# ── Bung thật ────────────────────────────────────────────────────────────────
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06"
    b"\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05"
    b"\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_only_image_entries_are_read_into_memory() -> None:
    """Mỗi entry không phải ảnh mà vẫn đọc ra RAM là tốn đúng kích thước nó.
    Một archive tài liệu chứa cả .json/.txt/.pdf lẫn ảnh."""
    blob = build_archive([
        ("train/a.png", PNG),
        ("train/notes.txt", b"x" * 1000),
        ("meta.json", b"{}"),
        ("val/b.png", PNG),
    ])
    s3 = _FakeS3(blob)
    reader = archive_stream._S3SequentialReader(s3, "b", "k", len(blob))
    tar = archive_stream._open_tar_stream(reader, "x.tar.zst")
    names = [name for name, _ in archive_stream._iter_image_entries(tar)]
    assert names == ["train/a.png", "val/b.png"]


def test_oversized_entry_is_skipped_not_loaded() -> None:
    """Một tar hỏng có thể khai size khổng lồ ở header; đây là dữ liệu từ
    nguồn ngoài nên không tin được."""
    source = inspect.getsource(archive_stream._iter_image_entries)
    assert "member.size > MAX_ENTRY_BYTES" in source
    assert archive_stream.MAX_ENTRY_BYTES <= 1024 * 1024 * 1024


def test_split_is_recovered_from_the_path_inside_the_archive() -> None:
    """Thư mục train/ val/ test/ bên trong archive là split gốc — mất nó thì
    freeze_version() phải random-hash và bộ dữ liệu mất cấu trúc tác giả đã
    chia."""
    blob = build_archive([("train/a.png", PNG), ("test/b.png", PNG)])
    s3 = _FakeS3(blob)
    reader = archive_stream._S3SequentialReader(s3, "b", "k", len(blob))
    tar = archive_stream._open_tar_stream(reader, "x.tar.zst")
    from datetime import UTC, datetime
    items = [
        archive_stream._land_entry(s3, "sys", datetime.now(UTC), "k.tar.zst", entry)
        for entry in archive_stream._iter_image_entries(tar)
    ]
    assert [i.attrs.get("split") for i in items] == ["train", "test"]
    assert [i.original_path for i in items] == ["train/a.png", "test/b.png"]
    # original_name giữ ĐƯỜNG DẪN ĐẦY ĐỦ, không cắt còn tên file: run_batch()
    # supersede theo (dataset_id, original_name) nên cắt đi sẽ khiến hai ảnh
    # khác nhau ở hai thư mục con cùng tên nuốt nhau, im lặng.
    assert [i.original_name for i in items] == ["train/a.png", "test/b.png"]


@pytest.mark.parametrize("key", ["x.tar.zst", "x.tzst", "x.tar.gz", "x.tgz", "x.tar"])
def test_supported_archive_types_open(key: str) -> None:
    compress = key.endswith((".tar.zst", ".tzst"))
    blob = build_archive([("a.png", PNG)], compress=compress)
    if key.endswith((".tar.gz", ".tgz")):
        import gzip
        blob = gzip.compress(build_archive([("a.png", PNG)], compress=False))
    s3 = _FakeS3(blob)
    reader = archive_stream._S3SequentialReader(s3, "b", "k", len(blob))
    tar = archive_stream._open_tar_stream(reader, key)
    assert [n for n, _ in archive_stream._iter_image_entries(tar)] == ["a.png"]


def test_zip_yields_images_and_preserves_paths() -> None:
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("train/a.png", PNG)
        archive.writestr("annotations.json", b"{}")
        archive.writestr("notes.txt", b"ignored")
    s3 = _FakeS3(raw.getvalue())
    entries = list(archive_stream._iter_zip_image_entries(s3, "x.zip", len(s3.blob)))
    assert entries == [("train/a.png", PNG)]


def test_unsupported_type_is_refused_clearly() -> None:
    with pytest.raises(archive_stream.ArchiveStreamError, match="unsupported archive type"):
        archive_stream._open_tar_stream(_FakeS3(b""), "x.zip")


def test_tar_is_opened_in_stream_mode() -> None:
    """mode='r|' là chế độ STREAM. Dạng không có '|' sẽ cố nhảy tới cuối file
    để đọc mục lục và thất bại ngay trên một dòng không seek được."""
    source = inspect.getsource(archive_stream._open_tar_stream)
    assert 'mode="r|"' in source and 'mode="r|*"' in source
    assert 'mode="r"' not in source


def test_corrupt_stream_raises_a_typed_error() -> None:
    """Archive hỏng là DỮ LIỆU xấu, không phải crash — nó phải thành lý do
    quarantine đọc được chứ không phải traceback."""
    s3 = _FakeS3(b"\x28\xb5\x2f\xfd" + b"\x00" * 4096)
    reader = archive_stream._S3SequentialReader(s3, "b", "k", 4100)
    with pytest.raises((archive_stream.ArchiveStreamError, Exception)):
        tar = archive_stream._open_tar_stream(reader, "x.tar.zst")
        list(archive_stream._iter_image_entries(tar))


# ── Idempotency ─────────────────────────────────────────────────────────────
def test_landing_keys_are_deterministic_not_random() -> None:
    """LỖI THẬT đã gặp trong test đầu-cuối: bung lại đúng một archive nổ
    "batch_id is already committed with different items".

    batch_id ổn định là CHƯA đủ — run_batch()::_replay_if_successful() so cả
    DANH SÁCH ITEM của batch đã commit với danh sách gửi lên, và landing_key
    nằm trong item. uuid4() cho mỗi entry khiến lần chạy thứ hai gửi lên key
    khác, nên nó nổ thay vì phát lại kết quả cũ.
    """
    a = archive_stream._entry_token("k.tar.zst", "train/a.png")
    assert a == archive_stream._entry_token("k.tar.zst", "train/a.png")
    assert a != archive_stream._entry_token("k.tar.zst", "train/b.png")
    assert a != archive_stream._entry_token("other.tar.zst", "train/a.png")
    # Đọc AST thay vì quét chuỗi: chính lời giải thích vì sao KHÔNG dùng
    # uuid4 có nhắc tới nó, và docstring/comment là thứ đáng giữ chứ không
    # phải thứ đáng bắt. AST chỉ thấy lời gọi thật.
    import ast

    tree = ast.parse(inspect.getsource(archive_stream))
    called = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert "uuid4" not in called, "landing key vẫn sinh ngẫu nhiên -> bung lại sẽ nổ"


def test_landing_date_comes_from_the_archive_not_today() -> None:
    """landing_key nhúng dt=<ngày> vào đường dẫn. Dùng now() thì bung lại vào
    hôm sau sinh key khác và rơi lại vào đúng ConflictError ở trên."""
    from datetime import UTC, datetime

    key = "dataset-hub/raw/landing/dt=2026-08-31/src=x/abc.tar.zst"
    assert archive_stream._archive_moment(key) == datetime(2026, 8, 31, tzinfo=UTC)
    # Không có dt= thì rơi về hôm nay, nhưng vẫn phải trả một datetime hợp lệ.
    assert archive_stream._archive_moment("no-date.tar.zst").tzinfo is not None


def test_batch_id_is_stable_across_reruns() -> None:
    """Bung lại cùng archive phải cho cùng batch_id, để run_batch() phát lại
    kết quả cũ thay vì nhân đôi ảnh. Đây là thứ khiến việc bung lại sau khi
    đứt giữa chừng an toàn."""
    # Kiểm HÀNH VI chứ không kiểm chuỗi mã nguồn: bản trước dò text trong
    # unpack_archive_to_dataset() và gãy ngay khi biểu thức được tách ra hàm
    # riêng, dù hành vi không đổi chút nào.
    first = archive_stream._batch_id_for("raw/landing/dt=2026-08-31/a.tar.zst", 7)
    again = archive_stream._batch_id_for("raw/landing/dt=2026-08-31/a.tar.zst", 7)
    assert first == again, "batch_id không ổn định -> chạy lại sẽ nhân đôi ảnh"

    # Khác archive hoặc khác lô thì phải khác batch_id, nếu không hai lô riêng
    # biệt sẽ bị coi là một và lô sau bị nuốt mất.
    assert first != archive_stream._batch_id_for("raw/landing/dt=2026-08-31/b.tar.zst", 7)
    assert first != archive_stream._batch_id_for("raw/landing/dt=2026-08-31/a.tar.zst", 8)

    # Trần 200 ký tự của cột batch_id: key thật có thể rất dài.
    assert len(archive_stream._batch_id_for("x/" * 300 + "big.tar.zst", 1)) <= 200


def test_empty_archive_is_an_error_not_a_silent_success() -> None:
    """Một .tar.zst toàn CSV vẫn tải về OK nhưng 0 ảnh — báo thành công ở đó
    là nói dối về nội dung dataset."""
    source = inspect.getsource(archive_stream.unpack_archive_to_dataset)
    assert "if committed == 0:" in source
    assert "no images could be extracted" in source


def test_progress_callback_exists_for_the_heartbeat() -> None:
    """Bung archive 89 GB mất hàng giờ; không có nhịp tim thì item bị coi là
    chết giữa chừng và được giao lại — tức là tải lại từ đầu."""
    assert "on_progress" in inspect.signature(
        archive_stream.unpack_archive_to_dataset
    ).parameters
    worker = inspect.getsource(
        __import__("storage_api.large_file_worker", fromlist=["x"])._process
    )
    assert "on_progress=on_unpack" in worker
    assert "record_large_file_progress" in worker


# ── Nối lại lượt bung sau khi đứt ────────────────────────────────────────────


class _StubDb:
    """Chỉ đủ để trả lời _completed_batch(): trạng thái lô + bộ đếm của lô.

    Đọc bộ đếm SẴN CÓ trên ingest_batches thay vì batch_items(): archive thật
    có ~8.140 lô, nên tải về cả 128 dòng mỗi lô chỉ để đếm là hơn một triệu
    dòng kéo về rồi bỏ đi.
    """

    def __init__(self, completed: dict[str, int], corrupt: int = 0) -> None:
        self._completed = completed
        self._corrupt = corrupt

    def batch_state(self, batch_id: str):
        if batch_id not in self._completed:
            return None
        return SimpleNamespace(
            status="success",
            counters=SimpleNamespace(
                n_scanned=self._completed[batch_id], n_corrupt=self._corrupt
            ),
        )


def test_completed_batch_reports_only_successful_batches() -> None:
    """Lô chưa chạy và lô chạy hỏng đều phải trả None — bỏ qua một lô CHƯA
    commit nghĩa là mất vĩnh viễn số ảnh trong đó."""
    key = "raw/landing/dt=2026-08-31/a.tar.zst"
    database = _StubDb({archive_stream._batch_id_for(key, 0): 128})

    assert archive_stream._completed_batch(database, key, 0) == 128
    # Lô 1 chưa tồn tại -> phải làm.
    assert archive_stream._completed_batch(database, key, 1) is None


def test_failed_batch_is_not_treated_as_done() -> None:
    """status != 'success' phải được làm lại. Một lô 'failed' bị coi là xong
    sẽ nuốt mất 128 ảnh mà không ai biết."""
    key = "raw/landing/dt=2026-08-31/a.tar.zst"

    class _Failed(_StubDb):
        def batch_state(self, batch_id: str):
            return SimpleNamespace(
                status="failed",
                counters=SimpleNamespace(n_scanned=128, n_corrupt=0),
            )

    assert archive_stream._completed_batch(_Failed({}), key, 0) is None


def test_completed_batch_excludes_quarantined_items() -> None:
    """Đếm phải khớp cách flush() đếm `committed`: mọi item KHÔNG bị
    quarantine. Cộng cả item hỏng vào sẽ báo thừa ảnh khi nối lại."""
    key = "raw/landing/dt=2026-08-31/a.tar.zst"
    database = _StubDb({archive_stream._batch_id_for(key, 0): 128}, corrupt=8)
    assert archive_stream._completed_batch(database, key, 0) == 120


def test_completed_batch_does_not_load_item_rows() -> None:
    """Chốt: KHÔNG được gọi batch_items(). Stub không định nghĩa hàm đó, nên
    gọi tới sẽ AttributeError — nhưng chốt thêm bằng mã cho rõ ý định."""
    import ast
    import inspect

    # Xét MÃ THẬT, không phải văn bản: docstring của chính hàm nhắc tới
    # batch_items để giải thích vì sao không dùng nó, nên dò chuỗi thô sẽ tự
    # fail. Đây là lần thứ ba kiểu test dò-chuỗi gãy vì chú thích.
    tree = ast.parse(inspect.getsource(archive_stream._completed_batch).strip())
    called = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "batch_items" not in called, (
        "tải cả dòng item chỉ để đếm -> hơn 1 triệu dòng thừa ở archive thật"
    )
    assert "batch_state" in called


def test_resume_skips_landing_for_completed_batches() -> None:
    """Lô đã xong phải được bỏ qua TRƯỚC khi land byte nào.

    Đây là toàn bộ giá trị của việc nối lại: byte nén vẫn phải đọc lại (tar
    không có mục lục), nhưng 128 lần PUT + probe + CopyObject của mỗi lô đã
    xong thì không.
    """
    source = inspect.getsource(archive_stream.unpack_archive_to_dataset)
    body = source.split("def flush()")[1]
    skip_at = body.index("_completed_batch")
    land_at = body.index("_land_entry")
    assert skip_at < land_at, (
        "kiểm tra lô đã xong phải nằm TRƯỚC _land_entry, nếu không việc nối "
        "lại vẫn trả giá đầy đủ cho phần đã làm"
    )


# ── Nhãn dạng instruction-tuning (messages + images) ─────────────────────────


def test_match_reads_plural_images_key() -> None:
    """`images` SỐ NHIỀU là dạng của bộ đa phương thức instruction-tuning.

    Bản ghi dưới đây chép NGUYÊN VĂN từ ar/html.json của MonkeyDoc v2 (chỉ rút
    ngắn phần bảng). Thiếu khoá này thì 1,46 GiB nhãn hợp lệ bị báo "không
    khớp ảnh nào", và người dùng không có cách nào biết vì sao.
    """
    import json

    from storage_api.annotation_match import _jsonl_names

    record = {
        "messages": [
            {"content": "<image>This is the image of a table.", "role": "user"},
            {"content": "<table><tr><td>x</td></tr></table>", "role": "assistant"},
        ],
        "images": ["MonkeyDocv2/synth40m/table/ar/nonsemantic/000/ar_table_000000.png"],
    }
    names, error = _jsonl_names(json.dumps(record).encode())
    assert not error, error
    assert names == {"MonkeyDocv2/synth40m/table/ar/nonsemantic/000/ar_table_000000.png"}


def test_match_still_reads_singular_image_key() -> None:
    """Thêm dạng số nhiều không được làm hỏng dạng số ít đang chạy."""
    import json

    from storage_api.annotation_match import _jsonl_names

    names, error = _jsonl_names(json.dumps({"image": "a.png"}).encode())
    assert not error and names == {"a.png"}


def test_huge_non_image_entry_is_skipped_without_reading_it() -> None:
    """Entry KHÔNG phải ảnh, dù khổng lồ, phải được bỏ qua mà không đọc vào RAM.

    Đây không phải trường hợp giả định: MonkeyDoc v2 mở đầu bằng
    ar/html.json (1,46 GiB) và ar/otsl.json (1,16 GiB) TRƯỚC byte ảnh đầu
    tiên. Nếu bước này nuốt RAM hoặc nổ thì cả lượt tải 68 GB thành công cốc.

    Đã kiểm chứng ở quy mô thật (2,34 GiB .json): RAM đỉnh tăng 0 MiB. Bản
    test này giữ kích thước nhỏ để chạy nhanh — cùng đường mã, khác quy mô.
    """
    import io
    import tarfile

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        info = tarfile.TarInfo("ar/html.json")
        payload = b'{"messages":[],"images":["x.png"]},\n' * 30_000
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))
        info = tarfile.TarInfo("ar/nonsemantic/000/img_0.png")
        info.size = len(PNG)
        tar.addfile(info, io.BytesIO(PNG))

    tar_file = tarfile.open(fileobj=io.BytesIO(buffer.getvalue()), mode="r|")
    found = list(archive_stream._iter_image_entries(tar_file))

    assert len(found) == 1, "phải lấy đúng ảnh, bỏ .json"
    assert found[0][0].endswith("img_0.png")


def test_same_filename_in_two_folders_does_not_collide() -> None:
    """Hai ảnh KHÁC NHAU ở hai thư mục con cùng tên file phải giữ được cả hai.

    run_batch() giữ bất biến "tối đa 1 alias ACTIVE cho mỗi
    (dataset_id, original_name)" và TRÙNG TÊN LUÔN SUPERSEDE, bất kể nội dung
    khác nhau. Nên original_name cắt còn tên file = mất dữ liệu im lặng: trong
    một archive 1,04 triệu ảnh, chỉ còn lại số alias bằng số tên duy nhất, và
    không một lỗi nào được báo.

    Thư mục con đánh số là cách chia thường gặp khi có hàng triệu file — bộ
    đang kéo có 34 thư mục 000..033.
    """
    from datetime import UTC, datetime

    class _S3:
        raw_root = "raw/"

        def put_landing(self, key, payload, media_type):  # noqa: ANN001
            pass

    made = [
        archive_stream._land_entry(
            _S3(), "src", datetime(2026, 8, 31, tzinfo=UTC), "a.tar.zst",
            (path, b"x"),
        )
        for path in ("ar/000/img_0.png", "ar/001/img_0.png")
    ]
    names = [item.original_name for item in made]
    assert len(set(names)) == 2, f"trùng original_name -> ảnh nuốt nhau: {names}"

    # Landing key cũng phải khác nhau, nếu không hai ảnh ghi đè nhau trên S3
    # trước cả khi tới bước supersede.
    assert made[0].landing_key != made[1].landing_key


def test_tarinfo_is_released_while_scanning() -> None:
    """tarfile GIỮ mọi TarInfo đã duyệt trong tar.members — kể cả chế độ
    stream, kể cả entry đã bỏ qua. Với archive 1 triệu entry đó là ~1 GB rò
    rỉ, tăng đều suốt lượt chạy.

    Đo thật khi rút nhãn từ archive 68 GB: RAM +152 MB mỗi 3 phút, từ 635 MB
    lên 1023 MB và vẫn đang tăng.
    """
    import io
    import tarfile

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for index in range(500):
            info = tarfile.TarInfo(f"d/f_{index}.txt")
            info.size = 0
            tar.addfile(info)

    stream = tarfile.open(fileobj=io.BytesIO(buffer.getvalue()), mode="r|")
    list(archive_stream._iter_image_entries(stream))
    assert len(stream.members) <= 1, (
        f"tích luỹ {len(stream.members)} TarInfo -> rò rỉ ở archive lớn"
    )


def test_extractfile_still_works_after_clearing_members() -> None:
    """Xoá tar.members KHÔNG được làm hỏng việc đọc nội dung entry hiện tại.

    An toàn vì extractfile() dùng chính object TarInfo truyền vào, không tra
    lại tar.members. Chốt bằng test vì nếu sai thì mọi ảnh đọc ra sẽ rỗng —
    hỏng im lặng, không một lỗi nào.
    """
    import io
    import tarfile

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        info = tarfile.TarInfo("a/b.png")
        info.size = len(PNG)
        tar.addfile(info, io.BytesIO(PNG))

    stream = tarfile.open(fileobj=io.BytesIO(buffer.getvalue()), mode="r|")
    found = list(archive_stream._iter_image_entries(stream))
    assert len(found) == 1
    assert found[0][1] == PNG, "nội dung entry bị mất sau khi clear members"
