"""Rút nhãn khỏi archive: chuyển JSON array -> JSONL, cắt tiền tố đường dẫn.

Dữ liệu trong các test này chép NGUYÊN VĂN từ ar/html.json của MonkeyDoc v2
(chỉ rút ngắn phần bảng), không phải ví dụ bịa.
"""

from __future__ import annotations

import io
import json

from storage_api import archive_labels

# Một record thật, cắt ngắn phần <table>.
REAL_LINE = (
    '{"messages":[{"content":"<image>This is the image of a table. Please output '
    'the table in html format.","role":"user"},{"content":"<table><tr><td>x</td>'
    '</tr></table>","role":"assistant"}],'
    '"images":["MonkeyDocv2/synth40m/table/ar/nonsemantic/000/ar_table_000000.png"]}'
)


def test_detects_label_entries() -> None:
    assert archive_labels.is_label_entry("ar/html.json")
    assert archive_labels.is_label_entry("ar/otsl.json")
    assert not archive_labels.is_label_entry("ar/000/x.png")


def test_reads_json_array_line_by_line() -> None:
    """Nguồn là JSON array xuống dòng sau mỗi phần tử. Phải đọc theo DÒNG —
    cả file là 1,46 GiB, json.load() sẽ nuốt hết RAM."""
    body = "[\n" + REAL_LINE + ",\n" + REAL_LINE + "\n]\n"
    got = list(archive_labels.iter_json_array_records(io.StringIO(body)))
    assert len(got) == 2
    for line, record in got:
        assert not line.endswith(","), "dấu phẩy đuôi phải bị cắt cho JSONL hợp lệ"
        assert json.loads(line) == record
        assert record["images"][0].endswith("ar_table_000000.png")


def test_bad_line_is_skipped_not_fatal() -> None:
    """Một record hỏng trong một triệu record không đáng để mất toàn bộ nhãn."""
    body = "[\n" + REAL_LINE + ",\n{ hỏng ,,,\n" + REAL_LINE + "\n]\n"
    got = list(archive_labels.iter_json_array_records(io.StringIO(body)))
    assert len(got) == 2


def test_strips_prefix_to_match_archive_paths() -> None:
    """Nhãn ghi MonkeyDocv2/synth40m/table/ar/…, ảnh land theo ar/….

    Đã đo bằng resolve_asset_references() trên dữ liệu THẬT: dạng đầy đủ
    TRƯỢT, dạng trong-archive KHỚP. Không cắt là 0 nhãn nối được.
    """
    archive = {"ar/nonsemantic/000/ar_table_000000.png"}
    record = json.loads(REAL_LINE)
    fixed, matched, missed = archive_labels.rewrite_references(record, archive)
    assert matched == 1 and missed == 0
    assert fixed["images"] == ["ar/nonsemantic/000/ar_table_000000.png"]


def test_prefix_stripping_is_not_hardcoded() -> None:
    """Cắt theo hậu tố chung, không hardcode 'MonkeyDocv2/…' — bộ dữ liệu sau
    có tiền tố khác, hardcode nghĩa là lại phải sửa code."""
    archive = {"images/train/a.png"}
    record = {"images": ["SomeOtherCorpus/v3/images/train/a.png"]}
    fixed, matched, _ = archive_labels.rewrite_references(record, archive)
    assert matched == 1
    assert fixed["images"] == ["images/train/a.png"]


def test_unmatched_reference_is_kept_not_dropped() -> None:
    """Giữ nguyên tham chiếu không khớp: xoá đi là mất dấu vết điều tra."""
    record = {"images": ["khong/ton/tai.png"]}
    fixed, matched, missed = archive_labels.rewrite_references(record, set())
    assert matched == 0 and missed == 1
    assert fixed["images"] == ["khong/ton/tai.png"]


def test_handles_single_image_key() -> None:
    """Dạng một-ảnh (`image`) phải chạy như dạng nhiều-ảnh (`images`)."""
    archive = {"a/b/c.png"}
    fixed, matched, _ = archive_labels.rewrite_references(
        {"image": "prefix/a/b/c.png"}, archive
    )
    assert matched == 1 and fixed["image"] == "a/b/c.png"


def test_exact_match_needs_no_stripping() -> None:
    """Tham chiếu đã đúng dạng archive thì giữ nguyên, không cắt thêm."""
    archive = {"ar/000/x.png"}
    fixed, matched, _ = archive_labels.rewrite_references(
        {"images": ["ar/000/x.png"]}, archive
    )
    assert matched == 1 and fixed["images"] == ["ar/000/x.png"]


def test_label_size_cap_is_bigger_than_the_annotation_commit_cap() -> None:
    """Đường này STREAMING nên trần phải lớn hơn MAX_ANNOTATION_BYTES
    (256 MiB) — trần đó sinh ra cho commit_annotation(), nơi cả file nằm trong
    RAM. html.json thật là 1,46 GiB."""
    assert archive_labels.MAX_LABEL_BYTES > 1_572_458_434


def test_annotation_set_id_is_deterministic() -> None:
    """Chạy lại cùng archive phải cho cùng id, nếu không lần hai tạo set thứ
    hai cho đúng một file nhãn."""
    from storage_api.archive_labels import _deterministic_set_id

    assert _deterministic_set_id("k", "ar/html.json") == _deterministic_set_id(
        "k", "ar/html.json"
    )
    assert _deterministic_set_id("k", "ar/html.json") != _deterministic_set_id(
        "k", "ar/otsl.json"
    )
    assert _deterministic_set_id("k1", "ar/html.json") != _deterministic_set_id(
        "k2", "ar/html.json"
    )


def test_label_path_never_uses_commit_annotation() -> None:
    """commit_annotation() đọc TRỌN file vào RAM và chặn ở
    MAX_ANNOTATION_BYTES (256 MiB). html.json thật là 1,46 GiB — gấp 6 lần.
    Đường này phải đi thẳng xuống commit_annotation_set()."""
    import ast
    import inspect

    from storage_api import archive_labels

    tree = ast.parse(inspect.getsource(archive_labels.extract_labels_from_archive))
    called = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "commit_annotation" not in called
    assert "commit_annotation_artifacts" in called


def test_worker_failure_in_labels_does_not_lose_images() -> None:
    """Nhãn hỏng thì ảnh vẫn phải được giữ: chúng dùng được, chỉ thiếu ground
    truth. Bọc trong try/except là điều kiện của điều đó."""
    import ast
    import inspect

    from storage_api import large_file_worker

    source = inspect.getsource(large_file_worker._process)
    tree = ast.parse(source)
    guarded = any(
        isinstance(node, ast.Try)
        and any(
            isinstance(sub, ast.Call)
            and isinstance(sub.func, ast.Name)
            and sub.func.id == "extract_labels_from_archive"
            for sub in ast.walk(node)
        )
        for node in ast.walk(tree)
    )
    assert guarded, "rút nhãn phải nằm trong try/except, nếu không lỗi nhãn giết cả lượt ảnh"


def test_asset_list_bypasses_the_http_request_cap() -> None:
    """AnnotationCommitRequest.assets chặn ở 10.000 phần tử — đúng cho client
    gửi JSON qua HTTP, nhưng SAI cho worker nội bộ: một file nhãn ở đây có
    1.000.000 tham chiếu.

    Đã nổ thật ở lượt chạy đầu trên archive 68 GB:
      "List should have at most 10000 items, not 1000000"

    Hash thật phải đi qua tham số `assets` của commit_annotation_set(), nơi
    không có trần — DB chỉ có bảng nối, không ràng buộc số lượng.
    """
    import ast
    import inspect

    from storage_api import archive_labels

    tree = ast.parse(
        inspect.getsource(archive_labels.extract_labels_from_archive).strip()
    )
    # Tìm keyword assets=... trong lời gọi AnnotationCommitRequest
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        if name != "AnnotationCommitRequest":
            continue
        for kw in node.keywords:
            if kw.arg == "assets":
                assert isinstance(kw.value, ast.List) and not kw.value.elts, (
                    "assets phải RỖNG trong request — danh sách thật đi qua "
                    "tham số của commit_annotation_set(), nếu không sẽ nổ ở "
                    "trần 10.000"
                )
                return
    raise AssertionError("không tìm thấy AnnotationCommitRequest(assets=...)")


def test_real_asset_hashes_still_reach_the_database() -> None:
    """Bỏ qua trần KHÔNG được làm mất chính danh sách asset: commit phải nhận
    asset_hashes thật, nếu không annotation set thành rỗng và không nối được
    ảnh nào."""
    import ast
    import inspect

    from storage_api import archive_labels

    # AST, không dò chuỗi: docstring của hàm cũng nhắc commit_annotation_set(),
    # nên split trên text sẽ cắt nhầm vào docstring thay vì lời gọi thật. Đây
    # là lần thứ năm kiểu test dò-chuỗi gãy vì chú thích trong repo này.
    tree = ast.parse(
        inspect.getsource(archive_labels.extract_labels_from_archive).strip()
    )
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if getattr(node.func, "id", None) != "AnnotationArtifact":
            continue
        names = {a.id for a in node.args if isinstance(a, ast.Name)}
        assert "asset_hashes" in names, (
            f"commit không nhận danh sách hash thật, chỉ có: {sorted(names)}"
        )
        return
    raise AssertionError("Atomic registration requires the source artifact and its actual asset hashes")


# ── Dừng quét sớm ────────────────────────────────────────────────────────────


class _FakeTar:
    """Giả tar stream: trả TarInfo theo danh sách, đếm số entry đã đọc."""

    def __init__(self, names):
        import tarfile

        self._infos = []
        for name in names:
            info = tarfile.TarInfo(name)
            info.size = 0
            self._infos.append(info)
        self.members = []
        self.read_count = 0

    def next(self):
        if not self._infos:
            return None
        self.read_count += 1
        return self._infos.pop(0)

    def extractfile(self, member):
        import io

        return io.BytesIO(b"[\n]\n")


def _run(names, lookahead, monkeypatch):
    from storage_api import archive_labels

    tar = _FakeTar(names)
    monkeypatch.setattr(
        archive_labels, "_stream_one_label",
        lambda *a: {"name": a[3], "landing_key": "k", "records": 0,
                    "matched": 0, "missed": 0, "assets": []},
    )

    class _Db:
        def archive_image_paths(self, dataset_id):
            return {"a.png"}

    found = archive_labels.extract_labels_to_landing(
        None, _Db(), "ds", "src", "key", lambda: tar, lookahead_entries=lookahead
    )
    return found, tar


def test_early_stop_skips_the_long_image_tail(monkeypatch) -> None:
    """Quét trọn 68 GB chỉ để tìm nhãn ở 2,6 GiB đầu tốn ~23 phút mỗi lượt.
    Sau khi đi qua đủ xa mà không thấy nhãn nữa thì dừng."""
    names = ["a/html.json"] + [f"a/img_{i}.png" for i in range(500)]
    found, tar = _run(names, 50, monkeypatch)
    assert len(found) == 1
    assert tar.read_count < 100, f"đọc {tar.read_count} entry, đáng lẽ dừng sớm"


def test_early_stop_does_not_miss_a_second_label_file(monkeypatch) -> None:
    """Bộ đang chạy có HAI file nhãn LIỀN NHAU (html.json rồi otsl.json).
    Dừng ngay sau file đầu tiên sẽ mất nửa số nhãn — đây là lý do phải có
    quãng nhìn trước thay vì dừng ở nhãn đầu.
    """
    names = ["a/html.json", "a/otsl.json"] + [f"a/img_{i}.png" for i in range(500)]
    found, _ = _run(names, 50, monkeypatch)
    assert len(found) == 2, "bỏ sót file nhãn thứ hai"


def test_early_stop_finds_a_label_buried_among_images(monkeypatch) -> None:
    """File nhãn nằm xen giữa ảnh vẫn phải bắt được, miễn còn trong quãng
    nhìn trước."""
    names = (["a/html.json"] + [f"a/img_{i}.png" for i in range(30)]
             + ["a/extra.json"] + [f"a/z_{i}.png" for i in range(500)])
    found, _ = _run(names, 50, monkeypatch)
    assert len(found) == 2


def test_lookahead_zero_scans_the_whole_archive(monkeypatch) -> None:
    """Đặt 0 để tắt hẳn — dùng khi archive có bố cục lạ (nhãn rải cuối file)."""
    names = ["a/html.json"] + [f"a/img_{i}.png" for i in range(200)] + ["a/tail.json"]
    found, tar = _run(names, 0, monkeypatch)
    assert len(found) == 2, "tắt dừng sớm mà vẫn bỏ sót nhãn cuối"
    assert tar.read_count == len(names)
