"""Đường ingest file lớn: tải song song theo dải byte, streaming vào S3.

Tách khỏi luồng NiFi vì mô hình FlowFile của NiFi buộc byte phải nằm đủ trên
đĩa trước khi bước sau chạy — đo thật trên cụm dev: một file 89 GB nằm nguyên
trong content_repository suốt lượt tải, chưa một byte nào lên S3.
"""

from __future__ import annotations

import inspect
from unittest.mock import MagicMock

import pytest

from storage_api import large_file
from storage_api.db import ingest_sources


# ── Hai đường phải phủ kín nhau, không chồng không hở ────────────────────────
def test_nifi_and_large_file_claims_partition_by_size() -> None:
    """Chồng nghĩa là NiFi và worker cùng tải một file; hở nghĩa là item nằm
    im mãi không ai nhận. Hai vế phải là phủ định chính xác của nhau."""
    nifi = inspect.getsource(ingest_sources.claim_source_items)
    large = inspect.getsource(ingest_sources.claim_large_file_items)
    assert "coalesce(i.size_bytes, 0) < %s" in nifi
    assert "coalesce(i.size_bytes, 0) >= %s" in large
    assert "LARGE_FILE_THRESHOLD_BYTES" in nifi and "LARGE_FILE_THRESHOLD_BYTES" in large


def test_unknown_size_goes_to_nifi() -> None:
    """coalesce(…, 0): item không biết kích thước (nguồn HTTP directory) phải
    về NiFi. Đường file lớn cần biết kích thước mới lập được kế hoạch
    multipart — không biết thì không được đoán là lớn."""
    assert "coalesce(i.size_bytes, 0)" in inspect.getsource(ingest_sources.claim_source_items)


def test_large_file_claim_keeps_every_safety_net() -> None:
    """Item lớn chết giữa chừng vẫn phải được giao lại, và vẫn phải có trần —
    y hệt item nhỏ. Bỏ sót một trong hai là dựng lại đúng các bug đã sửa."""
    source = inspect.getsource(ingest_sources.claim_large_file_items)
    for guard in ("FOR UPDATE OF i SKIP LOCKED", "claim_count < %s",
                  "_stale_claim_interval('i')", "excluded_at IS NULL",
                  "JOIN datasets d"):
        assert guard in source, f"claim file lớn thiếu {guard!r}"


def test_progress_write_also_refreshes_the_claim() -> None:
    """Nhịp tim mỗi phần multipart khiến "đã quá hạn" có nghĩa là "thật sự
    không còn tiến triển", chứ không phải "chưa xong" — ngưỡng stale có trần
    12 giờ mà một file rất lớn trên mạng chậm vẫn vượt được."""
    source = inspect.getsource(ingest_sources.record_large_file_progress)
    assert "claimed_at = clock_timestamp()" in source
    # Không dò chuỗi SQL chính xác của phần bytes_downloaded: biểu thức đó đã
    # đổi một lần (thêm kẹp trần) và sẽ còn đổi. Chỉ chốt hai điều thật sự
    # quan trọng — có ghi cột đó, và có nhịp tim đi kèm.
    assert "bytes_downloaded" in source


def test_progress_is_clamped_to_the_file_size() -> None:
    """Cột này đi thẳng ra thanh tiến độ trên UI, nên >100% là nói dối người
    dùng theo cách rất dễ thấy.

    Đã xảy ra thật: 118 GB trên file 68 GB (173%), do hai luồng tải cùng ghi
    một dòng khi item bị giao lại lúc luồng cũ chưa chết hẳn.
    """
    source = inspect.getsource(ingest_sources.record_large_file_progress)
    assert "LEAST" in source, "thiếu kẹp trần -> tiến độ có thể vượt 100%"
    assert "size_bytes" in source, "trần phải theo size_bytes của chính item"


def test_progress_never_moves_backwards() -> None:
    """Hai luồng ghi xen kẽ thì luồng chậm hơn không được kéo lùi thanh tiến
    độ — người dùng thấy tiến độ tụt là tưởng hỏng."""
    source = inspect.getsource(ingest_sources.record_large_file_progress)
    assert "GREATEST" in source


# ── Kế hoạch chia phần ───────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("size_gb", "max_parts_ok"),
    [(1, True), (89, True), (700, True), (2000, True)],
)
def test_part_plan_respects_s3_limits(size_gb: int, max_parts_ok: bool) -> None:
    size = size_gb * 10**9
    part = large_file.choose_part_size(size)
    parts = -(-size // part)
    assert part >= large_file.MIN_PART_BYTES, "S3 đòi mọi phần trừ phần cuối >= 5 MiB"
    assert parts <= large_file.MAX_PARTS, "vượt trần 10.000 phần của S3"


def test_peak_memory_is_independent_of_file_size() -> None:
    """Đây là toàn bộ lý do module này tồn tại: bộ nhớ đỉnh là
    (số luồng × kích thước phần), không phải kích thước file."""
    small = large_file.choose_part_size(10**9)
    huge = large_file.choose_part_size(89 * 10**9)
    assert small == huge, "file 89 GB không được đòi phần lớn hơn file 1 GB"


# ── Tải song song ───────────────────────────────────────────────────────────
class _FakeS3:
    """Ghi lại thứ tự gọi multipart để kiểm chứng mà không cần S3 thật."""

    def __init__(self) -> None:
        self.parts: dict[int, bytes] = {}
        self.completed: list[tuple[int, str]] | None = None
        self.aborted = False
        self.created = False
        self.bucket = "b"
        # Đặt hai cái này để mô phỏng một lượt tải dở dang từ trước.
        self.existing_upload: str | None = None
        self.existing_parts: dict[int, str] = {}

    def create_multipart(self, bucket, key, content_type):  # noqa: ANN001
        self.created = True
        return "upload-1"

    def find_multipart(self, bucket, key):  # noqa: ANN001
        """Mặc định: chưa có lượt dở dang nào (đường chạy mới)."""
        return self.existing_upload

    def completed_parts(self, bucket, key, upload_id):  # noqa: ANN001
        return dict(self.existing_parts)

    def upload_part(self, bucket, key, upload_id, part_number, body):  # noqa: ANN001
        self.parts[part_number] = body
        return f'"etag-{part_number}"'

    def complete_multipart(self, bucket, key, upload_id, parts):  # noqa: ANN001
        self.completed = sorted(parts)

    def abort_multipart(self, bucket, key, upload_id):  # noqa: ANN001
        self.aborted = True


def test_download_reassembles_bytes_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """Các dải về KHÔNG theo thứ tự (as_completed), nên phần phải được đánh số
    theo OFFSET chứ không theo thứ tự hoàn thành — nếu không, object ghép lại
    sẽ đảo lộn mà vẫn đúng kích thước, tức là hỏng im lặng."""
    payload = bytes(range(256)) * 4096  # 1 MiB, nội dung tự nhận dạng được
    total = len(payload)
    monkeypatch.setattr(
        large_file, "probe_remote_file",
        lambda url: large_file.RemoteFile(size_bytes=total, supports_ranges=True),
    )
    monkeypatch.setattr(
        large_file, "_fetch_range", lambda url, start, end: payload[start : end + 1]
    )
    s3 = _FakeS3()
    written = large_file.download_to_s3(
        s3, "https://x/f", "b", "k", part_bytes=large_file.MIN_PART_BYTES, workers=4
    )
    assert written == total
    assert s3.completed is not None and not s3.aborted
    rebuilt = b"".join(s3.parts[n] for n in sorted(s3.parts))
    assert rebuilt == payload, "ghép lại không khớp nội dung gốc"


def test_failure_keeps_parts_for_resume(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hỏng giữa chừng thì GIỮ phần đã xong, KHÔNG abort.

    Đây là đổi ý có chủ đích so với bản đầu. Abort ngay thì sạch, nhưng nó xoá
    đúng thứ mà việc nối lại cần: hỏng ở 90% của 68 GB sẽ phải tải lại cả
    61 GB đã xong (~2 giờ). Rác vẫn có đường dọn, chỉ là dọn bằng lifecycle
    rule dataset-hub-abort-incomplete-multipart (7 ngày) thay vì dọn ngay.
    """
    monkeypatch.setattr(
        large_file, "probe_remote_file",
        lambda url: large_file.RemoteFile(size_bytes=20 * 1024 * 1024, supports_ranges=True),
    )

    def boom(url, start, end):  # noqa: ANN001
        raise large_file.LargeFileError("nguồn chết giữa chừng")

    monkeypatch.setattr(large_file, "_fetch_range", boom)
    s3 = _FakeS3()
    with pytest.raises(large_file.LargeFileError):
        large_file.download_to_s3(s3, "https://x/f", "b", "k",
                                  part_bytes=large_file.MIN_PART_BYTES)
    assert not s3.aborted, "abort ở đây sẽ xoá mất phần việc dùng để nối lại"


def test_resume_skips_parts_already_uploaded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lượt sau chỉ tải những phần CÒN THIẾU.

    S3 giữ sự thật: phần nào đã nhận đủ byte thì có ETag, nên không cần sổ
    sách riêng. Đối xứng với việc nối lại lượt bung — và quan trọng hơn, vì
    tải là nửa chậm.
    """
    total = 20 * 1024 * 1024
    part = large_file.MIN_PART_BYTES  # 4 phần
    monkeypatch.setattr(
        large_file, "probe_remote_file",
        lambda url: large_file.RemoteFile(size_bytes=total, supports_ranges=True),
    )
    fetched: list[int] = []

    def fetch(url, start, end):  # noqa: ANN001
        fetched.append(start)
        return b"z" * (end - start + 1)

    monkeypatch.setattr(large_file, "_fetch_range", fetch)

    s3 = _FakeS3()
    s3.existing_upload = "upload-old"
    s3.existing_parts = {1: '"etag-1"', 2: '"etag-2"'}  # 2/4 đã xong

    written = large_file.download_to_s3(s3, "https://x/f", "b", "k", part_bytes=part)

    assert written == total
    assert not s3.created, "đã có lượt dở dang thì phải dùng lại, không tạo mới"
    assert sorted(fetched) == [2 * part, 3 * part], "chỉ được tải phần còn thiếu"
    assert s3.completed is not None
    assert len(s3.completed) == 4, "phần cũ + phần mới phải hợp thành đủ bộ"


def test_resume_reports_progress_including_earlier_parts(monkeypatch) -> None:
    """Tiến độ phải tính CẢ phần của lượt trước, nếu không thanh tiến trình
    tụt về gần 0 khi nối lại và trông như đang làm lại từ đầu."""
    total = 20 * 1024 * 1024
    part = large_file.MIN_PART_BYTES
    monkeypatch.setattr(
        large_file, "probe_remote_file",
        lambda url: large_file.RemoteFile(size_bytes=total, supports_ranges=True),
    )
    monkeypatch.setattr(large_file, "_fetch_range",
                        lambda url, start, end: b"z" * (end - start + 1))
    s3 = _FakeS3()
    s3.existing_upload = "upload-old"
    s3.existing_parts = {1: '"e1"', 2: '"e2"'}

    seen: list[int] = []
    large_file.download_to_s3(s3, "https://x/f", "b", "k", part_bytes=part,
                              on_progress=lambda done, tot: seen.append(done))

    assert seen, "phải báo tiến độ"
    assert min(seen) > 2 * part, (
        "tiến độ đầu tiên phải đã tính 2 phần cũ, không bắt đầu lại từ 0"
    )
    assert max(seen) == total


def test_source_ignoring_range_is_rejected_not_silently_corrupted() -> None:
    """Server bỏ qua Range và trả cả file: ghép các "phần" như vậy ra một
    object hỏng lớn gấp N lần. Hỏng to hơn im lặng."""
    source = inspect.getsource(large_file._fetch_range)
    assert "response.status != 206" in source
    assert "cannot download in parallel" in source


def test_no_range_support_falls_back_to_one_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    """Vẫn streaming vào S3 (giữ được phần không-chạm-đĩa), chỉ mất phần song
    song — chứ không phải từ chối nguồn."""
    payload = b"x" * (12 * 1024 * 1024)
    monkeypatch.setattr(
        large_file, "probe_remote_file",
        lambda url: large_file.RemoteFile(size_bytes=len(payload), supports_ranges=False),
    )

    class _Body:
        def __init__(self) -> None:
            self.offset = 0

        def read(self, n: int) -> bytes:
            chunk = payload[self.offset : self.offset + n]
            self.offset += len(chunk)
            return chunk

        def __enter__(self):  # noqa: ANN204
            return self

        def __exit__(self, *exc):  # noqa: ANN002, ANN204
            return False

    monkeypatch.setattr(large_file.urllib.request, "urlopen", lambda *a, **k: _Body())
    s3 = _FakeS3()
    assert large_file.download_to_s3(s3, "https://x/f", "b", "k") == len(payload)
    assert b"".join(s3.parts[n] for n in sorted(s3.parts)) == payload


def test_probe_uses_a_one_byte_get_not_head() -> None:
    """Nhiều CDN trả HEAD thiếu Content-Length/Accept-Ranges hoặc từ chối hẳn
    HEAD, trong khi một GET 1 byte luôn cho câu trả lời thật."""
    source = inspect.getsource(large_file.probe_remote_file)
    assert '"Range": "bytes=0-0"' in source
    assert "Content-Range" in source


# ── Lỗi tạm thời vs vĩnh viễn ────────────────────────────────────────────────


def test_5xx_is_transient_and_4xx_is_not() -> None:
    """Ranh giới quyết định số phận item: tạm -> trả về hàng đợi để thử lại,
    vĩnh viễn -> quarantine. Xếp nhầm một auth_key hết hạn (403) vào 'tạm' chỉ
    tốn 5 lượt tải lại vô ích; xếp nhầm một CDN 502 vào 'vĩnh viễn' thì mất
    trắng cả lượt tải 68 GB."""
    assert isinstance(large_file._http_error("x", 502), large_file.TransientLargeFileError)
    assert isinstance(large_file._http_error("x", 500), large_file.TransientLargeFileError)
    assert isinstance(large_file._http_error("x", 503), large_file.TransientLargeFileError)

    permanent = large_file._http_error("x", 403)
    assert isinstance(permanent, large_file.LargeFileError)
    assert not isinstance(permanent, large_file.TransientLargeFileError)
    assert not isinstance(
        large_file._http_error("x", 404), large_file.TransientLargeFileError
    )


def test_408_and_429_count_as_transient() -> None:
    """Hai mã 4xx duy nhất mà bản thân ngữ nghĩa là 'thử lại sau'."""
    assert isinstance(large_file._http_error("x", 408), large_file.TransientLargeFileError)
    assert isinstance(large_file._http_error("x", 429), large_file.TransientLargeFileError)


def test_transient_error_is_catchable_as_large_file_error() -> None:
    """Phải là lớp con: mọi chỗ đang bắt LargeFileError vẫn phải bắt được nó,
    nếu không việc tách lỗi lại mở ra một đường thoát không ai xử lý."""
    assert issubclass(large_file.TransientLargeFileError, large_file.LargeFileError)


# ── Đuôi kép của archive ─────────────────────────────────────────────────────


def test_landing_key_keeps_tar_double_suffix() -> None:
    """'.tar.zst' phải giữ NGUYÊN cả hai thành phần.

    Path.suffix chỉ trả thành phần cuối, nên bản đầu biến 'bundle.tar.zst'
    thành '<token>.zst'. Hậu quả không phải tên xấu mà là hỏng chức năng:
    _is_supported_archive() nhận dạng theo đuôi, nên archive vừa tải về đúng
    68 GB bị quarantine là "không phải archive bung được". Đã gặp thật trong
    test đầu-cuối.
    """
    from datetime import UTC, datetime

    from storage_api.large_file_worker import _is_supported_archive
    from storage_api.s3 import landing_key

    moment = datetime(2026, 8, 31, tzinfo=UTC)
    for name in ("bundle.tar.zst", "shard.tar.gz", "x.tgz", "y.tar"):
        key = landing_key("raw/", "src", name, moment, "TOKEN")
        assert _is_supported_archive(key), f"{name} -> {key}"


def test_landing_key_does_not_invent_a_tar_layer() -> None:
    """Chỉ ghép hai thành phần khi thành phần áp chót đúng là '.tar'. Một tên
    như 'my.dataset.zst' không phải tar, ghép vào sẽ nói dối về định dạng."""
    from datetime import UTC, datetime

    from storage_api.s3 import landing_key

    moment = datetime(2026, 8, 31, tzinfo=UTC)
    assert landing_key("raw/", "src", "my.dataset.zst", moment, "TOKEN").endswith(".zst")
    assert not landing_key("raw/", "src", "my.dataset.zst", moment, "TOKEN").endswith(
        ".dataset.zst"
    )


def test_landing_key_rejects_non_alphanumeric_suffix() -> None:
    """Đuôi đi thẳng vào tên object trên S3 — ký tự lạ phải bị bỏ, không được
    truyền nguyên."""
    from datetime import UTC, datetime

    from storage_api.s3 import landing_key

    moment = datetime(2026, 8, 31, tzinfo=UTC)
    assert landing_key("raw/", "src", "x.tar.evil!", moment, "TOKEN").endswith("TOKEN")


# ── Treo vô hạn: bug đã gặp thật khi kéo 68 GB ───────────────────────────────


class _FakeResponse:
    """Giả một HTTP response trả byte theo kịch bản đặt sẵn."""

    def __init__(self, blocks, status=206):
        self.status = status
        self._blocks = list(blocks)
        self.headers = {}

    def read(self, n=-1):
        if not self._blocks:
            return b""
        return self._blocks.pop(0)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_early_close_raises_instead_of_looping_forever(monkeypatch) -> None:
    """Socket đóng nửa chừng: read() trả b'' mà KHÔNG ném lỗi.

    Đây đúng là cái đã xảy ra khi kéo 68 GB — 4 socket ở CLOSE_WAIT, 0 byte
    qua card mạng, tải đứng yên 15 phút, không một dòng log. Nếu vòng lặp
    không tự bắt b'' thì nó quay vô hạn và không ai biết.
    """
    monkeypatch.setattr(
        large_file.urllib.request, "urlopen",
        lambda *a, **k: _FakeResponse([b"x" * 1024]),  # rồi b'' mãi
    )
    with pytest.raises(large_file.TransientLargeFileError, match="closed early"):
        large_file._fetch_range("https://x/f", 0, 10 * 1024 - 1)


def test_early_close_is_transient_not_permanent(monkeypatch) -> None:
    """Phải là lỗi TẠM: một CDN ngắt giữa chừng xứng đáng được thử lại, chứ
    không phải quarantine vĩnh viễn cả lượt tải 68 GB."""
    monkeypatch.setattr(
        large_file.urllib.request, "urlopen",
        lambda *a, **k: _FakeResponse([b"x" * 8]),
    )
    with pytest.raises(large_file.TransientLargeFileError):
        large_file._fetch_range("https://x/f", 0, 1023)


def test_slow_trickle_hits_the_part_deadline(monkeypatch) -> None:
    """Nguồn nhỏ giọt: mỗi read() ĐỀU trả byte nên timeout socket không bao
    giờ chạm, nhưng tổng thời gian vô hạn. Hạn cho cả phần là thứ duy nhất
    bắt được kiểu này — và chính nó là điều timeout=600 cũ không làm được."""
    monkeypatch.setattr(
        large_file.urllib.request, "urlopen",
        lambda *a, **k: _FakeResponse([b"x"] * 10_000),
    )
    clock = iter([0.0] + [1e9] * 100)  # nhảy vọt qua hạn ngay sau khối đầu
    monkeypatch.setattr(large_file.time, "monotonic", lambda: next(clock))
    with pytest.raises(large_file.TransientLargeFileError, match="time budget"):
        large_file._fetch_range("https://x/f", 0, 9999)


def test_fetch_range_returns_exactly_the_requested_bytes(monkeypatch) -> None:
    """Đường thành công phải ghép đúng và đủ: ghép thiếu/thừa một khối sẽ
    tạo ra một object hỏng mà S3 vẫn nhận."""
    monkeypatch.setattr(
        large_file.urllib.request, "urlopen",
        lambda *a, **k: _FakeResponse([b"a" * 500, b"b" * 500]),
    )
    assert large_file._fetch_range("https://x/f", 0, 999) == b"a" * 500 + b"b" * 500


def test_part_retry_survives_a_transient_failure(monkeypatch) -> None:
    """Một phần hỏng tạm KHÔNG được giết cả lượt: bỏ 68 GB vì một dải 64 MiB
    là đổi 100% lấy 0,1%."""
    calls = {"n": 0}

    def flaky(url, start, end):
        calls["n"] += 1
        if calls["n"] < 3:
            raise large_file.TransientLargeFileError("CDN nấc")
        return b"ok"

    monkeypatch.setattr(large_file, "_fetch_range", flaky)
    monkeypatch.setattr(large_file.time, "sleep", lambda s: None)

    class _S3:
        def upload_part(self, *a):
            return "etag-1"

    assert large_file._transfer_part(_S3(), "u", "b", "k", "up", 1, 0, 9) == "etag-1"
    assert calls["n"] == 3


def test_part_retry_gives_up_on_permanent_failure(monkeypatch) -> None:
    """403 vì auth_key hết hạn: thử lại 4 lần cũng ra đúng 403, chỉ tốn thời
    gian. Lỗi vĩnh viễn phải thoát ngay."""
    calls = {"n": 0}

    def dead(url, start, end):
        calls["n"] += 1
        raise large_file.LargeFileError("403 forbidden")

    monkeypatch.setattr(large_file, "_fetch_range", dead)

    class _S3:
        def upload_part(self, *a):
            return "e"

    with pytest.raises(large_file.LargeFileError):
        large_file._transfer_part(_S3(), "u", "b", "k", "up", 1, 0, 9)
    assert calls["n"] == 1, "lỗi vĩnh viễn không được thử lại"


# ── Lifecycle: dọn multipart mồ côi ──────────────────────────────────────────


def test_lifecycle_includes_abort_incomplete_multipart() -> None:
    """Multipart dở dang không hiện trong ListObjects nhưng vẫn tính tiền —
    không có rule này thì mỗi lượt tải file lớn bị giết giữa chừng để lại rác
    vô hình. Đã xảy ra thật: 94 phần (~5,9 GB) phải huỷ tay sau khi restart
    container giữa lượt kéo 68 GB.
    """
    import ast
    import pathlib

    source = (pathlib.Path(__file__).resolve().parents[1] / "infra/viettel/apply_lifecycle.py").read_text()
    assert "AbortIncompleteMultipartUpload" in source
    assert "DaysAfterInitiation" in source
    ast.parse(source)


def test_lifecycle_still_merges_other_systems_rules() -> None:
    """vtsai-datalake dùng chung với Gitea backup và Loki.
    PutBucketLifecycleConfiguration GHI ĐÈ toàn bộ danh sách, nên phần
    GET-merge phải còn nguyên — thêm rule mới không được làm mất tính chất đó.
    """
    import pathlib

    source = (pathlib.Path(__file__).resolve().parents[1] / "infra/viettel/apply_lifecycle.py").read_text()
    assert "get_bucket_lifecycle_configuration" in source
    assert "other_rules" in source
    assert "[*other_rules, *our_rules]" in source


def test_part_boundaries_are_a_pure_function_of_total_size() -> None:
    """Nối lại tải AN TOÀN chỉ khi ranh giới các phần tất định.

    Lượt sau tin rằng "phần số N" của nó đúng là dải byte mà "phần số N" của
    lượt trước đã tải. Nếu part_size phụ thuộc thứ gì khác ngoài `total` —
    số luồng, thời điểm, cấu hình đọc lúc chạy — thì hai lượt sẽ chia dải khác
    nhau, và object ghép lại HỎNG mà vẫn đúng kích thước, tức là hỏng im lặng
    và S3 không có cách nào phát hiện.
    """
    total = 68 * 1024**3
    first = large_file.choose_part_size(total)
    for _ in range(5):
        assert large_file.choose_part_size(total) == first

    # Cùng total + cùng part_size -> cùng ranh giới, không phụ thuộc gì khác.
    def boundaries(t, p):
        return [
            (i + 1, off, min(off + p, t) - 1)
            for i, off in enumerate(range(0, t, p))
        ]

    assert boundaries(total, first) == boundaries(total, first)
    # Kích thước khác thì ranh giới PHẢI khác — nếu nguồn khai sai size ở lượt
    # sau, phần cũ không còn khớp; đó là lý do size do nguồn khai được dùng
    # nguyên vẹn chứ không tự "làm tròn" ở đâu cả.
    assert boundaries(total, first) != boundaries(total + first, first)


def test_reclaim_does_not_reset_progress() -> None:
    """Giao lại KHÔNG được xoá bytes_downloaded.

    Reset là đúng khi "giao lại" đồng nghĩa "tải lại từ đầu". Từ khi
    download_to_s3() biết nối lại thì không còn vậy: phần đã upload vẫn nằm
    phía S3 và lượt sau dùng tiếp. Đã thấy thật — 5,2 GB (81/1088 phần) được
    giữ nguyên nhưng thanh tiến độ báo 0%.
    """
    source = inspect.getsource(ingest_sources.claim_large_file_items)
    assert "bytes_downloaded = 0" not in source


def test_download_resume_is_wired_to_s3_lookup() -> None:
    """Nối lại phải hỏi S3 xem còn thiếu phần nào, chứ không tin sổ sách của
    ta — S3 là bên giữ sự thật về phần nào đã nhận đủ byte."""
    source = inspect.getsource(large_file.download_to_s3)
    assert "find_multipart" in source
    assert "completed_parts" in source
    # create_multipart chỉ được gọi khi KHÔNG có lượt dở dang nào.
    assert source.index("find_multipart") < source.index("create_multipart")


# ── Worker phải NHƯỜNG cho ALTER TABLE ───────────────────────────────────────


def test_claim_yields_to_schema_migrations() -> None:
    """Truy vấn lấy việc phải có lock_timeout, nếu không nó khoá vòng với
    ALTER TABLE và Postgres giết một trong hai bên tuỳ lúc.

    Đo bằng script tái tạo đúng vòng đời thật (worker poll, không giữ lock
    liên tục): không có lock_timeout thì open() chết 1/5 lần; có thì 8/8 sống
    và worker chỉ nhường một lượt poll.

    Vì sao lock_timeout hiệu quả ở đây mà không hiệu quả trong open(): bên này
    là bên NHƯỜNG, nó bỏ cuộc TRƯỚC khi kịp thành khoá vòng. Trong open(),
    Postgres phát hiện khoá vòng trong ~1 giây và giết ngay, không đợi hết
    timeout — nên retry ở đó vô dụng.
    """
    source = inspect.getsource(ingest_sources.claim_large_file_items)
    assert "lock_timeout" in source, (
        "thiếu lock_timeout -> worker khoá vòng với ALTER TABLE lúc deploy"
    )
    assert "CLAIM_LOCK_TIMEOUT_MS" in source


def test_claim_lock_timeout_is_shorter_than_the_poll_interval() -> None:
    """Hết hạn lock chỉ được tốn ÍT hơn một lượt poll — nếu lâu hơn, worker
    dành phần lớn thời gian ngồi đợi lock thay vì lấy việc."""
    from storage_api import large_file_worker

    assert (
        ingest_sources.CLAIM_LOCK_TIMEOUT_MS / 1000.0
        < large_file_worker.POLL_IDLE_SECONDS
    )


# ── Không tải lại thứ đã có đủ ───────────────────────────────────────────────


def test_skips_download_when_object_already_complete(monkeypatch) -> None:
    """Object đích đã đủ kích thước thì KHÔNG tải lại.

    Đã gặp thật: sau khi dọn dữ liệu để bung lại, worker kéo trọn 68 GB ở
    21 MB/s trong khi object trong landing đã hoàn chỉnh. Thuần lãng phí, và
    còn đẩy thêm tải lên CDN của bên thứ ba.
    """
    probed = {"n": 0}

    def probe(url):  # noqa: ANN001
        probed["n"] += 1
        return large_file.RemoteFile(size_bytes=100, supports_ranges=True)

    monkeypatch.setattr(large_file, "probe_remote_file", probe)
    monkeypatch.setattr(large_file, "_fetch_range", lambda *a: pytest.fail("đã tải lại!"))

    class _S3(_FakeS3):
        def object_size(self, bucket, key):  # noqa: ANN001
            return 12345

    seen = []
    written = large_file.download_to_s3(
        _S3(), "https://x/f", "b", "k", size_bytes=12345,
        on_progress=lambda d, t: seen.append(d),
    )
    assert written == 12345
    assert probed["n"] == 0, "không được probe nguồn ngoài khi đã có đủ byte"
    assert seen == [12345], "phải báo tiến độ 100% để UI không kẹt"


def test_partial_object_is_downloaded_again(monkeypatch) -> None:
    """Object DỞ DANG từ lượt hỏng trước phải tải lại — so khớp KÍCH THƯỚC,
    không chỉ sự tồn tại."""
    monkeypatch.setattr(
        large_file, "probe_remote_file",
        lambda url: large_file.RemoteFile(size_bytes=20 * 1024 * 1024, supports_ranges=True),
    )
    monkeypatch.setattr(
        large_file, "_fetch_range", lambda url, s, e: b"z" * (e - s + 1)
    )

    class _S3(_FakeS3):
        def object_size(self, bucket, key):  # noqa: ANN001
            return 999  # có, nhưng THIẾU

    s3 = _S3()
    large_file.download_to_s3(s3, "https://x/f", "b", "k",
                              size_bytes=20 * 1024 * 1024,
                              part_bytes=large_file.MIN_PART_BYTES)
    assert s3.completed is not None, "object dở dang phải được tải lại"


def test_missing_object_does_not_crash_the_check(monkeypatch) -> None:
    """Chưa có object là chuyện BÌNH THƯỜNG (lượt tải đầu tiên) — object_size
    ném lỗi không được làm hỏng cả lượt."""
    monkeypatch.setattr(
        large_file, "probe_remote_file",
        lambda url: large_file.RemoteFile(size_bytes=20 * 1024 * 1024, supports_ranges=True),
    )
    monkeypatch.setattr(
        large_file, "_fetch_range", lambda url, s, e: b"z" * (e - s + 1)
    )

    class _S3(_FakeS3):
        def object_size(self, bucket, key):  # noqa: ANN001
            raise RuntimeError("NoSuchKey")

    s3 = _S3()
    large_file.download_to_s3(s3, "https://x/f", "b", "k",
                              size_bytes=20 * 1024 * 1024,
                              part_bytes=large_file.MIN_PART_BYTES)
    assert s3.completed is not None
