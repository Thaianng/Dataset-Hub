from .api import NifiApiConnector
from .dsl import ensure_connection, ensure_controller_service, ensure_port, ensure_process_group, ensure_processor, prune_process_group

# Tên service trong compose, không phải localhost: NiFi gọi từ trong mạng Docker.
STORAGE_API_URL = "http://storage-api:8000"

# Số luồng song song cho ba bước CHỜ MẠNG của flow: kiểm dataset (GET), tải
# byte nguồn (GET), ghi byte lên S3 (PUT). Mọi processor còn lại giữ 1.
#
# Đo thật trên cụm dev (40 ảnh nhỏ, nguồn S3 cùng vùng) trước khi chọn con số
# này — xem README "Luồng ingest bằng NiFi". Ở concurrency=1, thời gian mỗi
# item gần đúng bằng tổng ba round-trip mạng cộng lại vì chúng chạy nối tiếp
# tuyệt đối; đó là lý do nâng đúng ba bước này ăn gần hết phần lợi.
#
# 4 chứ không phải 16: nguồn ngoài (Hugging Face) và Viettel Cloud S3 đều là
# hệ của người khác, và host dev chỉ có 4 core thật (xem INGEST_WORKERS trong
# compose.yaml). Nâng cao hơn là đẩy tải sang phía họ để đổi lấy phần lợi
# ngày càng nhỏ.
NETWORK_BOUND_CONCURRENCY = 4

# schedulingPeriod cho mọi processor của pipeline. "0 sec" là mặc định của
# NiFi: chạy ngay khi có FlowFile trong hàng đợi.
#
# TRƯỚC ĐÂY LÀ "1 sec" VÀ ĐÓ MỚI LÀ NÚT THẮT THẬT — không phải concurrency.
# Một trigger của UpdateAttribute/EvaluateJsonPath/InvokeHTTP xử lý ĐÚNG MỘT
# FlowFile, nên chu kỳ 1 giây khoá toàn chuỗi ở 1 item/giây dù có nâng
# concurrency hay không. Đo thật: 40 ảnh mất 43 giây ở concurrency=1 và 41
# giây ở concurrency=4 — nâng song song 4 lần gần như không đổi gì, vì cả hai
# đều bị chính chu kỳ này chặn.
#
# Processor có hàng đợi rỗng KHÔNG bị trigger (mặc định @TriggerWhenEmpty tắt)
# nên "0 sec" không đốt CPU lúc rảnh.
PIPELINE_SCHEDULING_PERIOD = "0 sec"


def build_pull_sources(
    api: NifiApiConnector,
    ingestion_id: str,
    internal_service_key: str,
    api_key: str,
) -> tuple[str, str, str]:
    """Dựng process group "Pull Sources": poll việc đã claim từ Storage API và
    tải byte nguồn (S3/HTTP/Hugging Face) về, đẩy ra output port cho "Landing
    to Object Store" xử lý tiếp.

    Trả về (s3_id, s3_output, s3_quarantine) — 3 ID mà `flow.py` cần để nối
    group này với "Landing to Object Store" và với quarantine writer chung.
    """
    # Tên KHÔNG phải "S3 Sources" nữa: group này phục vụ MỌI kind
    # (s3/http/huggingface*), vì `fetch_url` trong claim response đã là URL
    # tải sẵn sàng dùng — một InvokeHTTP đủ cho tất cả. Tên cũ khiến người
    # đọc đi tìm một nhánh HTTP riêng không tồn tại.
    s3_id = ensure_process_group(
        api,
        ingestion_id,
        "Pull Sources",
        "Polls Storage API for claimed pull work (ingest_sources registered via "
        "POST /v1/datasets/{id}/sources) and fetches by presigned/resolve URL. "
        "dataset.id and source.system come from the claim response per item, "
        "not static config — safe to leave RUNNING.",
        -700.0,
        -250.0,
    )
    s3_output = ensure_port(api, s3_id, "to-landing", "output", 800.0, 0.0)
    s3_quarantine = ensure_port(api, s3_id, "quarantine", "output", 800.0, 300.0)

    # ListS3 không dùng được cho "kéo từ nguồn người dùng vừa đăng ký": nó là
    # source processor, `Bucket` của nó không nhận Expression Language theo từng
    # flowfile. Thay bằng: hỏi Storage API xem có việc gì -> tách từng việc ->
    # FetchS3Object với bucket/key lấy từ attribute (chỗ này EL chạy được).
    # InvokeHTTP với POST KHÔNG tự chạy được: nó cần một flowfile để kích hoạt
    # (chỉ GET/HEAD/DELETE/OPTIONS mới chạy không cần input). GenerateFlowFile
    # là cái nhịp — mỗi 30 giây đẻ một flowfile rỗng để đi hỏi việc.
    tick = ensure_processor(
        api,
        s3_id,
        "Poll tick",
        "org.apache.nifi.processors.standard.GenerateFlowFile",
        "nifi-standard-nar",
        {"File Size": "0B", "Batch Size": "1"},
        [],
        "30 sec",
        -350.0,
        0.0,
    )
    claim_work = ensure_processor(
        api,
        s3_id,
        "Claim pull work from Storage API",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "POST",
            "HTTP URL": f"{STORAGE_API_URL}/v1/ingest/sources/claim",
            "Request Content-Type": "application/json",
            "Response Body Ignored": "false",
            # Mỗi item chỉ giao cho một bên (FOR UPDATE SKIP LOCKED phía DB) nên
            # chạy nhiều node NiFi không kéo trùng object.
            "Response Generation Required": "false",
            # Route nội bộ (SERVICE_PATH_PREFIXES trong app.py) — xác thực bằng
            # secret dùng chung cho tiến trình, không phải X-API-Key theo user.
            "X-Service-Key": internal_service_key,
        },
        ["Original", "Retry", "No Retry", "Failure"],
        "0 sec",
        0.0,
        0.0,
    )
    split_work = ensure_processor(
        api,
        s3_id,
        "Split work items",
        "org.apache.nifi.processors.standard.SplitJson",
        "nifi-standard-nar",
        {"JsonPath Expression": "$.*"},
        ["original", "failure"],
        PIPELINE_SCHEDULING_PERIOD,
        350.0,
        0.0,
    )
    read_work = ensure_processor(
        api,
        s3_id,
        "Read work attributes",
        "org.apache.nifi.processors.standard.EvaluateJsonPath",
        "nifi-standard-nar",
        {
            "Destination": "flowfile-attribute",
            "source.id": "$.source_id",
            "item.index": "$.item_index",
            "source.kind": "$.kind",
            "source.locator": "$.locator",
            "source.bucket": "$.bucket",
            "source.fetch_url": "$.fetch_url",
            "source.filename": "$.filename",
            "dataset.id": "$.dataset_id",
            "source.system": "$.source_system",
            "source.created_by": "$.created_by",
        },
        ["failure", "unmatched"],
        PIPELINE_SCHEDULING_PERIOD,
        700.0,
        0.0,
    )
    # Item bị quarantine vẫn phải báo ngược cho Storage API — không báo thì
    # ingest_sources.status kẹt ở 'ready' vĩnh viễn nếu CÓ bất kỳ item nào
    # lỗi (link chết, không phải ảnh...), vì n_fetched chỉ đếm thành công.
    # `reason` đi qua QUERY STRING của URL, không phải request body: ở tầng
    # này flowfile vẫn giữ nguyên byte ảnh gốc (ReplaceText đổi content chỉ
    # xảy ra sau ở landing_id, sau khi land xong) — set request body ở đây
    # sẽ phá byte trước khi nó kịp ghi vào quarantine/ trên raw bucket.
    # Định nghĩa SỚM (trước check_dataset/fetch_s3) để cả nhánh "dataset
    # gone" lẫn "fetch failed" đều dùng chung được, mỗi nhánh chỉ cần một
    # UpdateAttribute nhỏ set "quarantine.reason" riêng trước khi vào đây.
    mark_quarantined = ensure_processor(
        api,
        s3_id,
        "Mark work item quarantined",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "POST",
            "HTTP URL": (
                f"{STORAGE_API_URL}/v1/ingest/sources/"
                "${source.id}/items/${item.index}/quarantined?reason=${quarantine.reason}"
            ),
            "Request Body Enabled": "false",
            # Route nội bộ (SERVICE_PATH_PREFIXES trong app.py) — xác thực bằng
            # secret dùng chung cho tiến trình, không phải X-API-Key theo user.
            "X-Service-Key": internal_service_key,
        },
        # "Original" (byte ảnh gốc, không đổi) đi tiếp tới s3_quarantine —
        # không auto-terminate. Kết quả gọi API (thành công hay không) chỉ
        # là best-effort báo tiến độ, không auto-terminate thì processor
        # thành Invalid vì các relationship này chưa từng nối đi đâu.
        ["Response", "Retry", "No Retry", "Failure"],
        "0 sec",
        700.0,
        400.0,
    )
    # filename KHÔNG còn suy ra bằng Expression Language nữa — Storage API
    # tính sẵn và trả trong claim response (sources.py::derive_filename), ở
    # đây chỉ chép lại. Đây là thứ QUYẾT ĐỊNH archive có được bung hay không
    # ("Route archive vs single file" trong landing.py route thuần theo
    # filename), nên nó phải đúng với mọi dạng URL.
    #
    # Biểu thức cũ là `substringBefore('?'):substringAfterLast('/')`. Nó xử lý
    # đúng "đuôi nằm trong path + query string rác" (presigned URL S3), nhưng
    # SAI hẳn với trường hợp ngược lại: CDN kiểu ModelScope để path là hash
    # LFS trần (`/lfs-objects/c8/d1/5504a411…`) và đuôi thật ở
    # `?filename=vi.tar.zst`, nên cắt query string là vứt luôn đuôi. Đã gặp
    # thật: một file 95,6 GB `.tar.zst` suy ra tên `5504a411…ac64`, không
    # khớp nhánh archive nào, và nếu tải xong sẽ bị commit như MỘT tấm ảnh
    # rồi quarantine "corrupt:UnidentifiedImageError".
    #
    # Vì sao chuyển sang Python thay vì sửa EL: lấy `filename=` ra khỏi query
    # string cần ifElse lồng nhau, mà landing.py trong chính repo này đã ghi
    # rằng kiểu biểu thức đó viết sai HAI LẦN và NiFi im lặng in phần sai ra
    # làm literal text thay vì báo lỗi. Ở Python có urlparse và có test.
    set_filename = ensure_processor(
        api,
        s3_id,
        "Set filename from claim response",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {"filename": "${source.filename}"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        700.0,
        180.0,
    )
    # Dataset có thể bị xoá SAU khi item đã được claim nhưng TRƯỚC khi byte
    # kịp tải — delete_dataset() chỉ xoá PostgreSQL, không biết gì về flowfile
    # đang bay trong NiFi (không có cơ chế đẩy sự kiện ngược lại). Không kiểm
    # tra ở đây thì fetch_s3 vẫn tải nguyên byte từ nguồn ngoài (tốn băng
    # thông, có thể hàng trăm MB) rồi mới bị commit từ chối ở cuối chuỗi vì
    # /v1/ingest/commit gọi require_dataset() — quá muộn để tránh lãng phí.
    # Check rẻ (GET không byte) chặn sớm, trước khi tốn công fetch.
    check_dataset = ensure_processor(
        api,
        s3_id,
        "Check dataset still exists",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "GET",
            "HTTP URL": f"{STORAGE_API_URL}/v1/datasets/" + "${dataset.id}",
            "Response Body Ignored": "true",
            # /v1/datasets/{id} KHÔNG nằm trong SERVICE_PATH_PREFIXES (app.py)
            # nên xác thực bằng X-API-Key, không phải X-Service-Key như các
            # route ingest nội bộ khác trong file này. NiFi kiểm tra dataset
            # của MỌI user (không chỉ 1 người), nên api_key truyền vào đây
            # BẮT BUỘC là key của một tài khoản is_admin=true — key của user
            # thường sẽ bị 403 ngay khi NiFi gặp dataset không thuộc về họ,
            # làm nghẽn pipeline cho mọi dataset khác. Xem README để biết
            # cách cấp key admin cho NiFi.
            "X-API-Key": api_key,
        },
        ["Original"],
        PIPELINE_SCHEDULING_PERIOD,
        875.0,
        0.0,
        retried_relationships=["Retry"],
        retry_count=3,
        concurrent_tasks=NETWORK_BOUND_CONCURRENCY,
    )
    # InvokeHTTP chứ không FetchS3Object: NiFi 2.10 không có tuỳ chọn path-style
    # cho FetchS3Object, nên nó dùng virtual-host style — mà
    # `vtsai-datalake.os-north-1.viettelcloud.vn` không tồn tại trong DNS (đã
    # kiểm chứng bằng curl). Storage API trả presigned URL, NiFi chỉ GET; nhờ
    # vậy cùng một processor phục vụ cả nguồn S3 lẫn nguồn HTTP, và NiFi không
    # cần giữ credential S3 của nguồn.
    # "Retry"/"No Retry" KHÔNG được auto-terminate: chúng là phản hồi HTTP
    # thật từ nguồn (5xx / 4xx), không phải rác. Auto-terminate chúng nghĩa
    # là một link chết 404 làm flowfile biến mất lặng lẽ mà KHÔNG ai báo cho
    # ingest_sources — item giữ nguyên landed_at/quarantined_at NULL, và cơ
    # chế claim lại theo thời gian giao lại nó MỖI 5 PHÚT vĩnh viễn, nguồn
    # kẹt 'ready' mãi. Xác nhận bằng chính cụm đang chạy: relationship
    # "No Retry" và "Retry" đều autoTerminate=true trước sửa này.
    #
    # 5xx đi qua retry cấp processor (3 lần, penalize giữa các lần) rồi mới
    # rơi xuống connection "Retry" — cho nguồn chập chờn cơ hội tự phục hồi
    # mà vẫn có trần. 3 lần là con số cân với ngưỡng stale 5 phút của
    # claim_source_items: nhiều hơn thì tổng thời gian retry vượt ngưỡng và
    # item bị giao lại song song trong lúc lần retry cuối vẫn đang chạy.
    fetch_s3 = ensure_processor(
        api,
        s3_id,
        "Fetch source object",
        "org.apache.nifi.processors.standard.InvokeHTTP",
        "nifi-standard-nar",
        {
            "HTTP Method": "GET",
            "HTTP URL": "${source.fetch_url}",
            "Response Body Ignored": "false",
            "Socket Read Timeout": "120 secs",
            # InvokeHTTP để trống User-Agent theo mặc định -> một số CDN
            # (đã xác nhận: ModelScope OSS, "denied by UA ACL = blacklist")
            # chặn thẳng UA rỗng dù cùng URL/auth_key qua curl vẫn 200. Set
            # một UA trình duyệt thật để không bị đánh đồng với bot mặc định.
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
        },
        ["Original"],
        PIPELINE_SCHEDULING_PERIOD,
        1050.0,
        0.0,
        retried_relationships=["Retry"],
        retry_count=3,
        concurrent_tasks=NETWORK_BOUND_CONCURRENCY,
    )
    # Lý do quarantine mang theo status code thật (`invokehttp.status.code`,
    # tên attribute đọc từ bytecode InvokeHTTP.class của NiFi 2.10, không
    # đoán) — "404" và "503" dẫn tới hai hành động sửa khác hẳn nhau, gộp cả
    # hai thành "fetch_failed" trần thì người dùng phải tự mò. Chỉ dùng chữ
    # cái/số/gạch dưới: giá trị này đi thẳng vào QUERY STRING của
    # mark_quarantined mà không qua bước URL-encode nào.
    mark_quarantine_reason_source_rejected = ensure_processor(
        api,
        s3_id,
        "Set quarantine reason (source rejected)",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {"quarantine.reason": "fetch_failed_http_${invokehttp.status.code}"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        1250.0,
        250.0,
    )
    # Tách khỏi "dataset gone": 404 nghĩa là dataset ĐÃ BỊ XOÁ THẬT, còn 5xx /
    # lỗi mạng chỉ nghĩa là KHÔNG KIỂM ĐƯỢC. Gộp cả hai vào "dataset_deleted"
    # (hành vi cũ) là ghi một lý do SAI vào sổ: người đọc sẽ đi tìm ai đã xoá
    # dataset trong khi thật ra Storage API chỉ đang ốm.
    mark_quarantine_reason_check_failed = ensure_processor(
        api,
        s3_id,
        "Set quarantine reason (dataset check failed)",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {"quarantine.reason": "dataset_check_failed_http_${invokehttp.status.code}"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        875.0,
        450.0,
    )
    mark_quarantine_reason_dataset_gone = ensure_processor(
        api,
        s3_id,
        "Set quarantine reason (dataset gone)",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {"quarantine.reason": "dataset_deleted"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        875.0,
        300.0,
    )
    ensure_connection(
        api, s3_id, "tick -> claim", tick, claim_work, ["success"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "claim -> split", claim_work, split_work, ["Response"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "split -> read attributes", split_work, read_work, ["split"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "read -> derive filename", read_work, set_filename, ["matched"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "derive filename -> fetch", set_filename, check_dataset, ["success"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "dataset exists -> fetch", check_dataset, fetch_s3, ["Response"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "dataset gone -> reason", check_dataset, mark_quarantine_reason_dataset_gone,
        ["No Retry"], "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "dataset check failed -> reason", check_dataset,
        mark_quarantine_reason_check_failed, ["Failure", "Retry"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "reason -> mark quarantined (check failed)",
        mark_quarantine_reason_check_failed, mark_quarantined, ["success"],
        "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "reason -> mark quarantined (dataset)", mark_quarantine_reason_dataset_gone,
        mark_quarantined, ["success"], "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    # KHÔNG còn "Mark work item landed" gọi ngay sau HTTP fetch: "tải byte
    # thành công" (200 OK) không có nghĩa là "có ảnh hợp lệ vào registry" —
    # một file .zip toàn CSV/text vẫn tải về OK nhưng 0 ảnh thật. Trước đây
    # điều đó khiến n_fetched/status báo sai (done, 1/1) dù registry rỗng.
    # Giờ "landed"/"quarantined" chỉ được Storage API tự báo SAU KHI biết kết
    # quả commit thật — xem storage_api/ingest.py::report_source_outcomes,
    # gọi nội bộ, không qua NiFi nữa.
    ensure_connection(
        api, s3_id, "fetch -> landing output", fetch_s3, s3_output, ["Response"],
        "PROCESSOR", "OUTPUT_PORT", s3_id, s3_id
    )
    mark_quarantine_reason_fetch_failed = ensure_processor(
        api,
        s3_id,
        "Set quarantine reason (fetch failed)",
        "org.apache.nifi.processors.attributes.UpdateAttribute",
        "nifi-update-attribute-nar",
        {"quarantine.reason": "fetch_failed"},
        [],
        PIPELINE_SCHEDULING_PERIOD,
        1250.0,
        550.0,
    )
    ensure_connection(
        api, s3_id, "fetch failure -> reason", fetch_s3, mark_quarantine_reason_fetch_failed,
        ["Failure"], "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    # MỘT connection mang cả hai relationship, không phải hai connection cùng
    # cặp đầu-cuối: NiFi gộp nhiều relationship vào một connection, hai
    # connection trùng source+destination là cấu hình không hợp lệ.
    # "No Retry" = 4xx (sai vĩnh viễn, không retry). "Retry" ở đây là 5xx đã
    # cạn 3 lần retry cấp processor — cả hai đều là kết cục cuối cùng.
    ensure_connection(
        api, s3_id, "fetch rejected -> reason", fetch_s3, mark_quarantine_reason_source_rejected,
        ["No Retry", "Retry"], "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "reason -> mark quarantined (rejected)", mark_quarantine_reason_source_rejected,
        mark_quarantined, ["success"], "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "reason -> mark quarantined (fetch)", mark_quarantine_reason_fetch_failed,
        mark_quarantined, ["success"], "PROCESSOR", "PROCESSOR", s3_id, s3_id
    )
    ensure_connection(
        api, s3_id, "quarantined -> quarantine output", mark_quarantined, s3_quarantine,
        ["Original"], "PROCESSOR", "OUTPUT_PORT", s3_id, s3_id
    )

    prune_process_group(
        api,
        s3_id,
        {
            tick, claim_work, split_work, read_work, set_filename, check_dataset, fetch_s3,
            mark_quarantined, mark_quarantine_reason_dataset_gone,
            mark_quarantine_reason_fetch_failed, mark_quarantine_reason_source_rejected,
            mark_quarantine_reason_check_failed,
        },
    )

    return s3_id, s3_output, s3_quarantine
