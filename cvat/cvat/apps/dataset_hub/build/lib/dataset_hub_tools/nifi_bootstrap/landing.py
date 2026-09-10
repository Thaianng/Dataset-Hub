from .api import NifiApiConnector
from .dsl import (
    ensure_connection,
    ensure_controller_service,
    ensure_port,
    ensure_process_group,
    ensure_processor,
    enable_controller_service,
    prune_process_group,
)
from .pull_sources import PIPELINE_SCHEDULING_PERIOD, STORAGE_API_URL, NETWORK_BOUND_CONCURRENCY


def build_landing(
    api: NifiApiConnector,
    ingestion_id: str,
    s3_access_key: str,
    s3_secret_key: str,
    s3_bucket: str,
    s3_endpoint: str,
    raw_root: str,
    internal_service_key: str,
) -> tuple[str, str, str, str, str]:
    """Dựng process group "Landing to Object Store": nhận byte đã tải từ "Pull
    Sources", bung archive nếu cần, ghi vào raw bucket, gộp thành batch rồi
    commit metadata vào Storage API. Hashing/probing/copy CAS đều làm phía
    server — NiFi chỉ land byte và báo chỗ.

    Trả về (landing_id, landing_input, landing_quarantine,
    build_commit_label_body, build_commit_parquet_body) — 5 ID mà `flow.py`
    cần: 3 ID đầu để nối "Pull Sources" -> "Landing to Object Store" và nối
    port quarantine vào quarantine writer chung; 2 ID cuối vì processor MỚI
    tạo luôn STOPPED cá nhân (xem `ensure_processor`) và cần được start
    tường minh sau khi cả group đã RUNNING.
    """
    landing_id = ensure_process_group(
        api,
        ingestion_id,
        "Landing to Object Store",
        "Land bytes in the raw bucket, batch the item list, then commit to the "
        "Storage API. Hashing, probing and the copy into CAS happen server-side.",
        200.0,
        0.0,
    )
    landing_credentials = ensure_controller_service(
        api,
        landing_id,
        "Object Store Credentials",
        {
            "Access Key ID": s3_access_key,
            "Secret Access Key": s3_secret_key,
            "Use Default Credentials": "false",
            "Use Anonymous Credentials": "false",
        },
    )
    enable_controller_service(api, landing_credentials)
    landing_input = ensure_port(api, landing_id, "ingest-content", "input", -350.0, 0.0)
    landing_quarantine = ensure_port(api, landing_id, "quarantine", "output", 1400.0, 350.0)

    # Nguồn HTTP/S3 có thể trỏ một archive (dataset.zip) thay vì một ảnh đơn.
    # expand_source() không mở URL ra để biết trước — comment ở sources.py nói
    # rõ "API không đoán nội dung sau URL" — nên việc phát hiện phải xảy ra ở
    # đây, SAU khi đã tải byte về, dựa theo đuôi filename. UnpackContent không
    # có auto-detect theo magic bytes ở NiFi 2.10 (đã kiểm bằng cách tạo thử
    # processor và đọc allowableValues qua REST API) — "use mime.type
    # attribute" là lựa chọn còn lại ngoài chỉ định cứng zip/tar, nhưng
    # InvokeHTTP không tự set mime.type từ Content-Type response, nên chọn
    # cứng Packaging Format theo route thay vì dựa vào attribute không đảm
    # bảo có mặt.
    route_archive = ensure_processor(
        api,
        landing_id,
        "Route archive vs single file",
        "org.apache.nifi.processors.standard.RouteOnAttribute",
        "nifi-standard-nar",
        {
            "Routing Strategy": "Route to Property name",
            "is_zip": "${filename:toLower():endsWith('.zip')}",
            # CHỈ tar THUẦN (không nén thêm) — UnpackContent Packaging
            # Format="tar" đọc byte tar trực tiếp, KHÔNG tự gunzip trước.
            # Trước đây is_tar còn khớp cả '.tar.gz'/'.tgz' rồi route thẳng
            # vào unpack_tar — SAI, khiến TarUnpacker nhận byte gzip thô,
            # thất bại và route vào failure/quarantine. Xác nhận bằng test
            # thật: link chứa faces.tar.gz bị quarantine toàn bộ, 0 ảnh nào
            # trong đó được tách ra dù archive hợp lệ. '.tar.gz'/'.tgz' giờ
            # đi qua is_gzip (giải nén gzip trước) rồi mới quay lại route
            # này lần nữa, lúc đó mới khớp is_tar.
            "is_tar": "${filename:toLower():endsWith('.tar')}",
            # 3 route RIÊNG BIỆT thay vì gộp 1 "is_gzip" — mỗi đuôi cần một
            # cách cắt tên khác nhau sau khi giải nén (xem 3 processor rename
            # tương ứng bên dưới), và EL lồng nhiều ifElse trong MỘT biểu
            # thức đã CHỨNG MINH dễ viết sai theo cách khó nhận ra (2 lần
            # trước trong cùng file này: NiFi âm thầm in thẳng phần code sai
            # cú pháp ra làm literal text thay vì báo lỗi rõ ràng) — tách
            # route giữ mỗi biểu thức đơn giản, tự kiểm chứng được bằng mắt.
            #
            # THỨ TỰ LOẠI TRỪ bắt buộc: RouteOnAttribute route tới TẤT CẢ
            # property khớp true cùng lúc (không phải "khớp cái đầu tiên rồi
            # dừng") — ".tar.gz" tự nó cũng kết thúc bằng ".gz", nên
            # is_gz_plain PHẢI loại trừ nó bằng "not", nếu không "abc.tar.gz"
            # sẽ bị xử lý SONG SONG bởi cả is_tar_gz lẫn is_gz_plain, nhân
            # đôi ảnh — đúng cơ chế đã gây bug double-commit trước đó (khác
            # nguyên nhân, cùng hậu quả). ".tgz" KHÔNG kết thúc bằng ".gz"
            # (là ".tgz" nguyên khối, không phải "*.gz") nên không đụng
            # is_gz_plain, không cần loại trừ thêm.
            "is_tar_gz": "${filename:toLower():endsWith('.tar.gz')}",
            "is_tgz": "${filename:toLower():endsWith('.tgz')}",
            "is_gz_plain": (
                "${filename:toLower():endsWith('.gz')"
                ":and(${filename:toLower():endsWith('.tar.gz'):not()})}"
            ),
            # zstd — cùng khuôn is_tar_gz/is_gz_plain: CompressContent NiFi
            # 2.10 hỗ trợ COMPRESSION_FORMAT_ZSTD="zstd" (xác nhận qua
            # bytecode CompressContent$CompressionStrategy.class thật, không
            # đoán). '.tar.zst' không tự gunzip được như '.tar.gz' — cùng lý
            # do UnpackContent không tự giải nén trước khi unpack tar.
            "is_tar_zst": "${filename:toLower():endsWith('.tar.zst')}",
            "is_zst_plain": (
                "${filename:toLower():endsWith('.zst')"
                ":and(${filename:toLower():endsWith('.tar.zst'):not()})}"
            ),
        },
        # "unmatched" đi tiếp vào build_landing_key qua connection thật (không
        # phải archive thì land thẳng như trước) — không auto-terminate ở đây,
        # nếu không NiFi từ chối PUT vì relationship vừa auto-terminate vừa có
        # connection cùng lúc (400 "Cannot automatically terminate").
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -700.0,
        0.0,
    )
    # KHÔNG lọc theo đuôi file ở đây (đã bỏ File Filter): UnpackContent không
    # có tín hiệu nào phân biệt được "0 entry khớp filter" với "có entry
    # khớp" (fragment.count đếm MỌI entry trong archive, kể cả loại filter
    # bỏ) — không cách nào phát hiện "archive rỗng ảnh" để báo quarantine ở
    # tầng NiFi. Thay vào đó để MỌI file đi tiếp tới commit; probe_image() ở
    # Storage API đã tự quyết định đâu là ảnh hợp lệ, đúng triết lý "server
    # tự xác minh, không tin đuôi file" (ARCHITECTURE.md §4 Step 4) — file
    # .data/.names/.csv trong archive sẽ tự rớt vào quarantine ở đó, và
    # report_source_outcomes() báo ngược đúng kết quả cho ingest_sources.
    unpack_zip = ensure_processor(
        api,
        landing_id,
        "Unpack zip archive",
        "org.apache.nifi.processors.standard.UnpackContent",
        "nifi-standard-nar",
        # File Filter set TƯỜNG MINH thành ".*" (default thật của property
        # này), không bỏ hẳn key: NiFi REST API không xoá property khi PUT
        # thiếu key hay gửi null — nó coi đó là no-op, giữ nguyên giá trị cũ.
        # Xác nhận bằng test PUT trực tiếp — gửi null không đổi được gì.
        {"Packaging Format": "zip", "File Filter": ".*"},
        # "original" (zip gốc sau khi bung xong) không cần giữ — dữ liệu đã ở
        # dạng file con. "failure" (zip hỏng) đi quarantine, không auto-
        # terminate, để không mất provenance khi archive lỗi.
        ["original"],
        PIPELINE_SCHEDULING_PERIOD,
        -350.0,
        -150.0,
    )
    unpack_tar = ensure_processor(
        api,
        landing_id,
        "Unpack tar archive",
        "org.apache.nifi.processors.standard.UnpackContent",
        "nifi-standard-nar",
        {"Packaging Format": "tar", "File Filter": ".*"},
        ["original"],
        PIPELINE_SCHEDULING_PERIOD,
        -350.0,
        150.0,
    )
    # File nén gzip ('.tar.gz', '.tgz', '.gz' trần) — UnpackContent KHÔNG tự
    # gunzip, phải giải nén tường minh bằng CompressContent trước rồi mới
    # quay lại route_archive để nhận diện lại (đệ quy, giống zip-trong-zip).
    # Không hỗ trợ '.tar.Z'/'.Z' (nén bằng thuật toán "compress" LZW cổ
    # điển): đã kiểm chứng CompressContent NiFi 2.10 CHỈ hỗ trợ gzip/
    # deflate/bzip2/xz/lzma/snappy/lz4/zstd/brotli — không có 'Z' trong danh
    # sách COMPRESSION_FORMAT_* của processor thật (đọc trực tiếp bytecode
    # class, không đoán). File .tar.Z sẽ rơi vào "unmatched" -> land thẳng
    # như 1 file nhị phân bình thường, probe_image() tự quarantine nó vì
    # không phải ảnh — không mất provenance, chỉ không tách được ảnh bên
    # trong. Chấp nhận giới hạn này: định dạng .Z gần như đã lỗi thời.
    #
    # BA CẶP (decompress + rename) RIÊNG cho 3 đuôi, KHÔNG gộp bằng EL lồng
    # nhau: CompressContent's "Update Filename" chỉ biết cắt đúng đuôi
    # ".gz" (xác nhận qua bytecode — literal ".gz" duy nhất, không có nhánh
    # cho ".tgz"), nên phải tự đặt tên rõ ràng cho từng trường hợp thay vì
    # dựa vào nó hoặc viết một biểu thức ifElse lồng phức tạp (rủi ro cú
    # pháp cao — 2 lần trước trong file này NiFi đã âm thầm in thẳng code
    # sai cú pháp ra làm literal text thay vì báo lỗi).
    decompress_tar_gz = ensure_processor(
        api,
        landing_id,
        "Decompress .tar.gz",
        "org.apache.nifi.processors.standard.CompressContent",
        "nifi-standard-nar",
        {"Mode": "decompress", "Compression Format": "gzip", "Update Filename": "false"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -350.0,
        300.0,
    )
    rename_tar_gz = ensure_processor(
        api,
        landing_id,
        "Rename .tar.gz to .tar",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        # "foo.tar.gz" -> "foo.tar": substringBeforeLast('.') cắt 1 lần cho
        # "foo.tar.gz" -> "foo.tar" (bỏ ".gz") — ĐÃ ĐỦ, không cần cắt 2 lần.
        # (Từng định dùng substring(0, length():minus(3)) nhưng đó là EL
        # LỒNG ${...} bên trong tham số của biểu thức ${...} khác — chính
        # loại cú pháp đã gây lỗi 2 lần trước; bỏ hẳn theo hướng đó.)
        {"filename": "${filename:substringBeforeLast('.')}"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -150.0,
        250.0,
    )
    decompress_tgz = ensure_processor(
        api,
        landing_id,
        "Decompress .tgz",
        "org.apache.nifi.processors.standard.CompressContent",
        "nifi-standard-nar",
        {"Mode": "decompress", "Compression Format": "gzip", "Update Filename": "false"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -350.0,
        450.0,
    )
    rename_tgz = ensure_processor(
        api,
        landing_id,
        "Rename .tgz to .tar",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        # "foo.tgz" -> "foo.tar": substringBeforeLast('.') cắt "foo.tgz"
        # thành "foo" (bỏ ".tgz"), nối lại ".tar".
        {"filename": "${filename:substringBeforeLast('.')}.tar"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -150.0,
        400.0,
    )
    decompress_gz_plain = ensure_processor(
        api,
        landing_id,
        "Decompress .gz",
        "org.apache.nifi.processors.standard.CompressContent",
        "nifi-standard-nar",
        # Update Filename=true AN TOÀN ở đây: đã loại trừ .tar.gz qua route
        # is_gz_plain (xem route_archive), nên "Update Filename" chỉ còn gặp
        # đúng trường hợp nó xử lý đúng — cắt ".gz" ở cuối, không cần
        # UpdateAttribute riêng.
        {"Mode": "decompress", "Compression Format": "gzip", "Update Filename": "true"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -350.0,
        600.0,
    )
    decompress_tar_zst = ensure_processor(
        api,
        landing_id,
        "Decompress .tar.zst",
        "org.apache.nifi.processors.standard.CompressContent",
        "nifi-standard-nar",
        {"Mode": "decompress", "Compression Format": "zstd", "Update Filename": "false"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -350.0,
        750.0,
    )
    rename_tar_zst = ensure_processor(
        api,
        landing_id,
        "Rename .tar.zst to .tar",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        # "foo.tar.zst" -> "foo.tar": substringBeforeLast('.') cắt 1 lần,
        # cùng công thức rename_tar_gz ở trên (bỏ ".zst").
        {"filename": "${filename:substringBeforeLast('.')}"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -150.0,
        700.0,
    )
    decompress_zst_plain = ensure_processor(
        api,
        landing_id,
        "Decompress .zst",
        "org.apache.nifi.processors.standard.CompressContent",
        "nifi-standard-nar",
        # Update Filename=true an toàn — đã loại trừ .tar.zst qua route
        # is_zst_plain (xem route_archive), cùng lý do decompress_gz_plain.
        {"Mode": "decompress", "Compression Format": "zstd", "Update Filename": "true"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -350.0,
        850.0,
    )
    # UnpackContent tự set 2 core attribute chuẩn khi bung một entry: `path`
    # (đường dẫn thư mục TƯƠNG ĐỐI của entry đó bên trong archive, vd
    # "train/images/") và `filename` (tên file, không kèm thư mục) — xác
    # nhận bằng cách đọc bytecode CoreAttributes.PATH/CoreAttributes.FILENAME
    # trong UnpackContent$ZipUnpacker$ZipInputStreamCallback.class thật của
    # NiFi 2.10.0, không đoán từ tài liệu. Ghi `path` đó vào source.path
    # NGAY SAU khi bung — đây là nơi DUY NHẤT thông tin thư mục gốc còn tồn
    # tại; sau khi qua route_archive lần nữa (bung đệ quy) hoặc build_landing_key,
    # `path` bị ghi đè bởi chính landing key mới nên phải chốt lại trước.
    #
    # GIỚI HẠN ĐÃ BIẾT (chấp nhận, không sửa — xác nhận với người yêu cầu
    # tính năng): archive LỒNG TRONG archive (vd "val/nested.zip" nằm trong
    # zip cha) — mỗi lần UnpackContent bung, `path` được NiFi TÍNH LẠI THEO
    # CHÍNH archive con đó, không cộng dồn tiền tố thư mục của archive cha.
    # Ảnh bên trong "val/nested.zip" sẽ có source.path bắt đầu lại từ gốc
    # (vd "images/d.jpg", MẤT tiền tố "val/"), nên detect_split_from_path()
    # không đoán được split cho những ảnh đó — ảnh vẫn được lấy đủ (không
    # mất dữ liệu), chỉ mất khả năng gợi ý split ở đúng trường hợp hiếm này.
    # Muốn sửa triệt để cần một attribute riêng tích luỹ path qua từng tầng
    # đệ quy — không làm vì độ phức tạp không tương xứng với tần suất gặp
    # (archive lồng archive theo cấu trúc split là bất thường trong thực
    # tế).
    # ${path} là CoreAttributes.PATH — GIÁ TRỊ KHÔNG NHẤT QUÁN giữa 2
    # unpacker, xác nhận bằng test thật: ZipUnpacker trả path KHÔNG có dấu
    # '/' cuối (vd "train/images"), TarUnpacker trả CÓ dấu '/' cuối (vd
    # "faces/an2i/") — nối cứng "${path}/${filename}" đúng cho zip nhưng ra
    # "faces/an2i//x.pgm" (2 dấu '/') cho tar. RouteOnAttribute rẽ theo
    # endsWith('/') RỒI 2 UpdateAttribute riêng — không dùng ifElse với
    # biểu thức ${...} lồng bên trong tham số: tài liệu EL chính thức
    # (expression-language-guide.html, đọc trực tiếp từ NiFi 2.10.0) chỉ
    # đưa ví dụ ifElse với LITERAL STRING làm tham số ('a','b'), không có
    # ví dụ nào dùng ${...} động — 2 lần thử theo hướng đó trước đây đều
    # sai theo cách khó nhận ra (NiFi không báo lỗi cú pháp, chỉ cho ra kết
    # quả sai lặng lẽ), nên không tin dùng nữa dù "trông có vẻ đúng".
    route_by_path_suffix = ensure_processor(
        api,
        landing_id,
        "Route by path trailing slash",
        "org.apache.nifi.processors.standard.RouteOnAttribute",
        "nifi-standard-nar",
        {
            "Routing Strategy": "Route to Property name",
            "has_trailing_slash": "${path:endsWith('/')}",
        },
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -350.0,
        0.0,
    )
    tag_unpacked_path_with_slash = ensure_processor(
        api,
        landing_id,
        "Tag path (already has slash)",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {"source.path": "${path}${filename}", "source.type": "archive-entry"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -150.0,
        -50.0,
    )
    tag_unpacked_path_no_slash = ensure_processor(
        api,
        landing_id,
        "Tag path (needs slash)",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {"source.path": "${path}/${filename}", "source.type": "archive-entry"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        -150.0,
        50.0,
    )
    # NiFi không hash, không probe, không dựng CAS key nữa. Nó đưa byte vào
    # landing rồi báo cho Storage API biết chỗ. Hash và metadata do server tính
    # từ chính byte đã nằm trên object store — xem VERSIONING.md T1–T3.
    build_landing_key = ensure_processor(
        api,
        landing_id,
        "Build landing key",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {
            "source.system": "${source.system:replaceEmpty('unknown')}",
            "landing.key": (
                raw_root + "landing/dt=${now():format('yyyy-MM-dd')}"
                "/src=${source.system:replaceEmpty('unknown')}"
                "/${uuid}.${filename:substringAfterLast('.'):toLower()}"
            ),
            # Bin theo cả dataset lẫn nguồn: một batch phải thuần một dataset và
            # một source_system, nếu không hai thuộc tính đó biến mất lúc merge.
            "bin.key": "${dataset.id}|${source.system:replaceEmpty('unknown')}",
        },
        [],
        PIPELINE_SCHEDULING_PERIOD,
        0.0,
        0.0,
    )
    land_object = ensure_processor(
        api,
        landing_id,
        "Land bytes in raw bucket",
        "org.apache.nifi.processors.aws.s3.PutS3Object",
        "nifi-aws-nar",
        {
            "Bucket": s3_bucket,
            "Object Key": "${landing.key}",
            "Region": "us-east-1",
            "AWS Credentials Provider Service": landing_credentials,
            # Bỏ dòng này khi trỏ AWS S3 thật: AWS tự resolve theo Region, không
            # cần Endpoint Override URL. Đây là chỗ duy nhất trong flow NiFi
            # biết tới endpoint S3-compatible không phải AWS (Viettel Cloud).
            "Endpoint Override URL": s3_endpoint,
            "Use Path Style Access": "true",
            # AWS SDK v2 (Java) mặc định PUT bằng aws-chunked streaming
            # signature. Viettel Cloud trả 400 rỗng với kiểu PUT đó — cùng lý
            # do storage_api/s3.py phải tắt payload_signing_enabled phía boto3.
            "Use Chunked Encoding": "false",
            "Multipart Threshold": "100 MB",
            "Multipart Part Size": "50 MB",
        },
        [],
        PIPELINE_SCHEDULING_PERIOD,
        350.0,
        0.0,
        concurrent_tasks=NETWORK_BOUND_CONCURRENCY,
    )
    # Nhãn tự động (kind="huggingface-labels", PHA 2) rẽ khỏi đường ảnh ngay
    # sau khi land — không probe ảnh, không gộp batch, gọi thẳng
    # commit-label cho TỪNG file một (server tự đoán task/format, validate,
    # commit trong 1 lần gọi — xem storage_api/annotation_auto.py). Ảnh vẫn
    # đi tiếp đường cũ (item_metadata -> merge_batch -> ...).
    route_by_kind = ensure_processor(
        api,
        landing_id,
        "Route image vs label",
        "org.apache.nifi.processors.standard.RouteOnAttribute",
        "nifi-standard-nar",
        {
            "Routing Strategy": "Route to Property name",
            "is_label": "${source.kind:equals('huggingface-labels')}",
            "is_parquet": "${source.kind:equals('huggingface-parquet')}",
            "is_review": "${source.kind:equals('http'):and(${filename:toLower():matches('.*\\.(zip|tar|tar\\.gz|tgz|tar\\.zst|tzst)$')})}",
        },
        [],
        PIPELINE_SCHEDULING_PERIOD,
        550.0,
        0.0,
    )
    # Endpoint tự đủ: commit_auto_label_item() bên trong đã tự gọi
    # mark_source_item_landed/quarantined (xem app.py) trước khi trả response
    # — NiFi không cần làm gì thêm với body trả về, mọi relationship
    # auto-terminate. Chấp nhận trade-off: nếu chính request POST này lỗi
    # tầng HTTP (mất mạng, 5xx thật), item đó không được báo lại và
    # ingest_sources kẹt ở 'ready' — hiếm, và không tệ hơn hành vi cũ trước
    # khi có report_source_outcomes.
    commit_label = ensure_processor(
        api,
        landing_id,
        "Commit auto-detected label",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "POST",
            "HTTP URL": (
                f"{STORAGE_API_URL}/v1/ingest/sources/"
                "${source.id}/items/${item.index}/commit-label"
            ),
            "Request Content-Type": "application/json",
            # Route nội bộ (SERVICE_PATH_PREFIXES trong app.py) — xác thực bằng
            # secret dùng chung cho tiến trình, không phải X-API-Key theo user.
            "X-Service-Key": internal_service_key,
        },
        ["Original", "Response", "Retry", "No Retry", "Failure"],
        PIPELINE_SCHEDULING_PERIOD,
        700.0,
        250.0,
        retried_relationships=["Retry"],
        retry_count=3,
    )
    build_commit_label_body = ensure_processor(
        api,
        landing_id,
        "Build commit-label request body",
        "org.apache.nifi.processors.standard.ReplaceText",
        "nifi-standard-nar",
        {
            "Replacement Strategy": "Always Replace",
            "Evaluation Mode": "Entire text",
            "Replacement Value": (
                '{"dataset_id":"${dataset.id}",'
                '"source_system":"${source.system:replaceEmpty(\'unknown\'):escapeJson()}",'
                '"original_name":"${filename:escapeJson()}",'
                '"landing_key":"${landing.key:escapeJson()}",'
                '"created_by":"${source.created_by:replaceEmpty(\'nifi\'):escapeJson()}"}'
            ),
        },
        ["failure"],
        PIPELINE_SCHEDULING_PERIOD,
        550.0,
        250.0,
    )
    # Parquet-only (kind="huggingface-parquet"): file .parquet nguyên vẹn đã
    # land, không probe như ảnh (nó không phải ảnh) — gọi thẳng commit-parquet
    # cho TỪNG file, server tự mở bằng pyarrow, tách ảnh+nhãn bên trong
    # (xem storage_api/parquet_split.py). Cùng cấu trúc với nhánh label ở
    # trên: request tự đủ, mọi relationship auto-terminate.
    build_commit_parquet_body = ensure_processor(
        api,
        landing_id,
        "Build commit-parquet request body",
        "org.apache.nifi.processors.standard.ReplaceText",
        "nifi-standard-nar",
        {
            "Replacement Strategy": "Always Replace",
            "Evaluation Mode": "Entire text",
            "Replacement Value": (
                '{"dataset_id":"${dataset.id}",'
                '"source_system":"${source.system:replaceEmpty(\'unknown\'):escapeJson()}",'
                '"landing_key":"${landing.key:escapeJson()}",'
                '"created_by":"${source.created_by:replaceEmpty(\'nifi\'):escapeJson()}",'
                '"original_name":"${filename:escapeJson()}"}'
            ),
        },
        ["failure"],
        PIPELINE_SCHEDULING_PERIOD,
        550.0,
        500.0,
    )
    commit_parquet = ensure_processor(
        api,
        landing_id,
        "Commit parquet source",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "POST",
            "HTTP URL": (
                f"{STORAGE_API_URL}/v1/ingest/sources/"
                "${source.id}/items/${item.index}/commit-parquet"
            ),
            "Request Content-Type": "application/json",
            # File Parquet có thể hàng trăm MB, tách hàng nghìn ảnh bên
            # trong — timeout mặc định (ngắn) không đủ.
            "Socket Read Timeout": "1800 secs",
            # Route nội bộ (SERVICE_PATH_PREFIXES trong app.py) — xác thực bằng
            # secret dùng chung cho tiến trình, không phải X-API-Key theo user.
            "X-Service-Key": internal_service_key,
        },
        ["Original", "Response", "Retry", "No Retry", "Failure"],
        PIPELINE_SCHEDULING_PERIOD,
        700.0,
        500.0,
        retried_relationships=["Retry"],
        retry_count=3,
    )
    item_metadata = ensure_processor(
        api,
        landing_id,
        "Replace byte content with commit item",
        "org.apache.nifi.processors.standard.ReplaceText",
        "nifi-standard-nar",
        {
            "Replacement Strategy": "Always Replace",
            "Evaluation Mode": "Entire text",
            # source.id/item.index nhúng vào attrs TRƯỚC khi merge_batch gộp
            # nhiều flowfile thành một — sau merge, flowfile attribute riêng
            # của từng item con biến mất, chỉ còn JSON payload là nơi giữ
            # được identity để Storage API báo ngược đúng item nào cho
            # ingest_sources (xem run_batch -> report_source_outcomes).
            "Replacement Value": "{\"landing_key\":\"${landing.key:escapeJson()}\",\"original_name\":\"${filename:escapeJson()}\",\"original_path\":\"${source.path:escapeJson()}\",\"attrs\":{\"source_type\":\"${source.type:replaceEmpty('unknown'):escapeJson()}\",\"source_id\":\"${source.id:escapeJson()}\",\"item_index\":\"${item.index:escapeJson()}\"}}",
        },
        [],
        PIPELINE_SCHEDULING_PERIOD,
        700.0,
        0.0,
    )
    merge_batch = ensure_processor(
        api,
        landing_id,
        "Batch commit items",
        "org.apache.nifi.processors.standard.MergeContent",
        "nifi-standard-nar",
        {
            "Merge Strategy": "Bin-Packing Algorithm",
            "Merge Format": "Binary Concatenation",
            "Correlation Attribute Name": "bin.key",
            "Minimum Number of Entries": "1",
            "Maximum Number of Entries": "128",
            "Max Bin Age": "10 sec",
            "Delimiter Strategy": "Text",
            "Header": "[",
            "Footer": "]",
            "Demarcator": ",",
        },
        ["original"],
        PIPELINE_SCHEDULING_PERIOD,
        1000.0,
        0.0,
    )
    wrap_head = ensure_processor(
        api,
        landing_id,
        "Open batch envelope",
        "org.apache.nifi.processors.standard.ReplaceText",
        "nifi-standard-nar",
        {
            "Replacement Strategy": "Prepend",
            "Evaluation Mode": "Entire text",
            "Replacement Value": "{\"batch_id\":\"${uuid}\",\"dataset_id\":\"${dataset.id}\",\"source_system\":\"${source.system:replaceEmpty('unknown'):escapeJson()}\",\"items\":",
        },
        [],
        PIPELINE_SCHEDULING_PERIOD,
        1300.0,
        0.0,
    )
    wrap_tail = ensure_processor(
        api,
        landing_id,
        "Close batch envelope",
        "org.apache.nifi.processors.standard.ReplaceText",
        "nifi-standard-nar",
        {
            "Replacement Strategy": "Append",
            "Evaluation Mode": "Entire text",
            "Replacement Value": "}",
        },
        [],
        PIPELINE_SCHEDULING_PERIOD,
        1600.0,
        0.0,
    )
    # Nhánh landing hỏng (zip hỏng, PUT S3 lỗi...) trước đây chỉ ghi byte ra
    # raw/quarantine/ rồi im lặng: item nguồn không được báo gì, phải đợi lưới
    # an toàn claim_count nhặt sau ~25 phút và ghi một lý do SAI
    # ("abandoned_after_5_claims") cho một nguyên nhân đã biết rõ. Đo thật:
    # 5.752 object trên raw/quarantine/ nhưng chỉ 3.961 dòng ingest_quarantine.
    #
    # Chỉ nối được cho các bước TRƯỚC MergeContent: sau khi merge, attribute
    # riêng của từng item (source.id/item.index) không còn tồn tại — nên lỗi
    # của merge/envelope/commit vẫn đi thẳng ra port như cũ, và item của chúng
    # vẫn resolve bằng lưới an toàn.
    #
    # Request Body Enabled=false: flowfile ở đây còn nguyên byte gốc, đụng vào
    # body là phá byte trước khi nó kịp ghi vào quarantine/ trên raw bucket.
    report_landing_failure = ensure_processor(
        api,
        landing_id,
        "Report landing failure",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "POST",
            "HTTP URL": (
                f"{STORAGE_API_URL}/v1/ingest/sources/"
                "${source.id}/items/${item.index}/quarantined"
                "?reason=landing_pipeline_failed"
            ),
            "Request Body Enabled": "false",
            "X-Service-Key": internal_service_key,
        },
        # "Original" (byte gốc) đi tiếp ra port quarantine. Kết quả gọi API chỉ
        # là báo sổ best-effort nên auto-terminate hết.
        ["Response", "Retry", "No Retry", "Failure"],
        PIPELINE_SCHEDULING_PERIOD,
        1400.0,
        350.0,
        retried_relationships=["Retry"],
        retry_count=3,
    )
    commit_metadata = ensure_processor(
        api,
        landing_id,
        "Commit batch to Storage API",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "POST",
            "HTTP URL": f"{STORAGE_API_URL}/v1/ingest/commit",
            "Request Content-Type": "application/json",
            "Response Body Ignored": "false",
            "Socket Read Timeout": "600 secs",
            # Route nội bộ (SERVICE_PATH_PREFIXES trong app.py) — xác thực bằng
            # secret dùng chung cho tiến trình, không phải X-API-Key theo user.
            "X-Service-Key": internal_service_key,
        },
        ["Original", "Response"],
        PIPELINE_SCHEDULING_PERIOD,
        1900.0,
        0.0,
        retried_relationships=["Retry"],
        retry_count=3,
    )

    review_expression = "${source.kind:equals('http'):and(${filename:toLower():matches('.*\\.(zip|tar|tar\\.gz|tgz|tar\\.zst|tzst)$')})}"
    review_archive = ensure_processor(
        api, landing_id, "Route URL archive to owner review", "org.apache.nifi.processors.standard.RouteOnAttribute",
        "nifi-standard-nar", {"Routing Strategy": "Route to Property name", "review": review_expression},
        [], PIPELINE_SCHEDULING_PERIOD, -500.0, -400.0,
    )
    review_body = ensure_processor(
        api, landing_id, "Build archive review body", "org.apache.nifi.processors.standard.ReplaceText", "nifi-standard-nar",
        {"Replacement Strategy": "Always Replace", "Evaluation Mode": "Entire text",
         "Replacement Value": '{"landing_key":"${landing.key:escapeJson()}","filename":"${filename:escapeJson()}"}'},
        ["failure"], PIPELINE_SCHEDULING_PERIOD, 900.0, -400.0,
    )
    stage_review = ensure_processor(
        api, landing_id, "Stage archive for owner selection", "org.apache.nifi.processors.standard.InvokeHTTP", "nifi-standard-nar",
        {"HTTP Method": "POST", "HTTP URL": f"{STORAGE_API_URL}/v1/ingest/sources/${{source.id}}/items/${{item.index}}/stage-archive",
         "Request Content-Type": "application/json", "X-Service-Key": internal_service_key, "Socket Read Timeout": "60 secs"},
        ["Original", "Response"], PIPELINE_SCHEDULING_PERIOD, 1200.0, -400.0,
        retried_relationships=["Retry"], retry_count=3,
    )
    prune_process_group(
        api,
        landing_id,
        {
            route_archive,
            review_archive, review_body, stage_review,
            unpack_zip,
            unpack_tar,
            decompress_tar_gz,
            rename_tar_gz,
            decompress_tgz,
            rename_tgz,
            decompress_gz_plain,
            decompress_tar_zst,
            rename_tar_zst,
            decompress_zst_plain,
            route_by_path_suffix,
            tag_unpacked_path_with_slash,
            tag_unpacked_path_no_slash,
            build_landing_key,
            land_object,
            route_by_kind,
            build_commit_label_body,
            commit_label,
            build_commit_parquet_body,
            commit_parquet,
            item_metadata,
            report_landing_failure,
            merge_batch,
            wrap_head,
            wrap_tail,
            commit_metadata,
        },
    )

    ensure_connection(
        api, landing_id, "input -> route archive", landing_input, review_archive, [],
        "INPUT_PORT", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(api, landing_id, "review URL -> land intact", review_archive, build_landing_key, ["review"], "PROCESSOR", "PROCESSOR", landing_id, landing_id)
    ensure_connection(api, landing_id, "other sources -> unpack", review_archive, route_archive, ["unmatched"], "PROCESSOR", "PROCESSOR", landing_id, landing_id)
    ensure_connection(api, landing_id, "landed review -> body", route_by_kind, review_body, ["is_review"], "PROCESSOR", "PROCESSOR", landing_id, landing_id)
    ensure_connection(api, landing_id, "review body -> stage", review_body, stage_review, ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id)
    ensure_connection(api, landing_id, "review failed -> report", stage_review, report_landing_failure, ["No Retry", "Failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id)
    ensure_connection(
        api, landing_id, "not an archive -> landing key", route_archive, build_landing_key,
        ["unmatched"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "zip -> unpack", route_archive, unpack_zip,
        ["is_zip"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "tar -> unpack", route_archive, unpack_tar,
        ["is_tar"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "tar.gz -> decompress", route_archive, decompress_tar_gz,
        ["is_tar_gz"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "decompressed tar.gz -> rename", decompress_tar_gz, rename_tar_gz,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "renamed tar.gz -> route archive again", rename_tar_gz, route_archive,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "tgz -> decompress", route_archive, decompress_tgz,
        ["is_tgz"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "decompressed tgz -> rename", decompress_tgz, rename_tgz,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "renamed tgz -> route archive again", rename_tgz, route_archive,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "gz plain -> decompress", route_archive, decompress_gz_plain,
        ["is_gz_plain"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    # .gz trần (không phải .tar.gz/.tgz) không cần rename riêng —
    # CompressContent's Update Filename=true tự cắt đúng ".gz" (đã loại trừ
    # trường hợp .tar.gz qua is_gz_plain ở route_archive). Kết quả có thể
    # là archive khác (hiếm, vd "data.zip.gz") nên vẫn quay lại route_archive
    # để nhận diện lại, không đi thẳng build_landing_key.
    ensure_connection(
        api, landing_id, "decompressed gz plain -> route archive again", decompress_gz_plain, route_archive,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "tar.zst -> decompress", route_archive, decompress_tar_zst,
        ["is_tar_zst"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "decompressed tar.zst -> rename", decompress_tar_zst, rename_tar_zst,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "renamed tar.zst -> route archive again", rename_tar_zst, route_archive,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "zst plain -> decompress", route_archive, decompress_zst_plain,
        ["is_zst_plain"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "decompressed zst plain -> route archive again", decompress_zst_plain, route_archive,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "unzipped file -> route by path suffix", unpack_zip, route_by_path_suffix,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "untarred file -> route by path suffix", unpack_tar, route_by_path_suffix,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "path has slash -> tag with slash", route_by_path_suffix, tag_unpacked_path_with_slash,
        ["has_trailing_slash"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "path no slash -> tag no slash", route_by_path_suffix, tag_unpacked_path_no_slash,
        ["unmatched"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    # Quay LẠI route_archive (không đi thẳng build_landing_key): entry vừa
    # bung ra có thể chính nó lại là archive (zip trong zip, tar.gz trong
    # zip...) — route_archive route theo route_archive("${filename}") lần
    # nữa, is_zip/is_tar khớp thì unpack tiếp, không khớp thì tự nhiên rơi
    # vào "unmatched" -> build_landing_key như file lá thật sự. Không giới
    # hạn độ sâu tường minh: NiFi tự chặn vòng lặp vô hạn bằng backpressure
    # của connection nếu có archive zip-bomb (999999999 lớp lồng nhau) —
    # chấp nhận rủi ro đó thay vì thêm đếm tầng phức tạp, vì thực tế dataset
    # ảnh không ai lồng archive quá vài lớp.
    ensure_connection(
        api, landing_id, "tagged entry (slash) -> route archive again", tag_unpacked_path_with_slash, route_archive,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "tagged entry (no slash) -> route archive again", tag_unpacked_path_no_slash, route_archive,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "corrupt zip -> quarantine", unpack_zip, report_landing_failure,
        ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "corrupt tar -> quarantine", unpack_tar, report_landing_failure,
        ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "corrupt tar.gz -> quarantine", decompress_tar_gz, report_landing_failure,
        ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "corrupt tgz -> quarantine", decompress_tgz, report_landing_failure,
        ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "corrupt gz plain -> quarantine", decompress_gz_plain,
        report_landing_failure, ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "corrupt tar.zst -> quarantine", decompress_tar_zst,
        report_landing_failure, ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "corrupt zst plain -> quarantine", decompress_zst_plain,
        report_landing_failure, ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "landing key -> raw bucket", build_landing_key, land_object,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "raw bucket -> route kind", land_object, route_by_kind,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "image -> commit item", route_by_kind, item_metadata,
        ["unmatched"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "label -> build commit body", route_by_kind, build_commit_label_body,
        ["is_label"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "build body -> commit label", build_commit_label_body, commit_label,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "parquet -> build commit body", route_by_kind, build_commit_parquet_body,
        ["is_parquet"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "build body -> commit parquet", build_commit_parquet_body, commit_parquet,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "commit item -> batch", item_metadata, merge_batch,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "batch -> envelope head", merge_batch, wrap_head,
        ["merged"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "envelope head -> envelope tail", wrap_head, wrap_tail,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "envelope tail -> commit", wrap_tail, commit_metadata,
        ["success"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "landing failures -> quarantine", land_object, report_landing_failure,
        ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "item failures -> quarantine", item_metadata, report_landing_failure,
        ["failure"], "PROCESSOR", "PROCESSOR", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "reported landing failure -> quarantine", report_landing_failure,
        landing_quarantine, ["Original"], "PROCESSOR", "OUTPUT_PORT", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "batch failures -> quarantine", merge_batch, landing_quarantine,
        ["failure"], "PROCESSOR", "OUTPUT_PORT", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "envelope head failures -> quarantine", wrap_head, landing_quarantine,
        ["failure"], "PROCESSOR", "OUTPUT_PORT", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "envelope tail failures -> quarantine", wrap_tail, landing_quarantine,
        ["failure"], "PROCESSOR", "OUTPUT_PORT", landing_id, landing_id
    )
    ensure_connection(
        api, landing_id, "commit failures -> quarantine", commit_metadata, landing_quarantine,
        ["Failure", "No Retry", "Retry"], "PROCESSOR", "OUTPUT_PORT", landing_id, landing_id
    )

    return (
        landing_id,
        landing_input,
        landing_quarantine,
        build_commit_label_body,
        build_commit_parquet_body,
    )
