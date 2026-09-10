import logging

from .api import NifiApiConnector, require_object
from .dsl import (
    await_group_stopped,
    enable_controller_service,
    ensure_connection,
    ensure_controller_service,
    ensure_process_group,
    ensure_processor,
    prune_connections,
    remove_process_group,
    set_process_group_state,
    start_process_group,
    start_processor,
)
from .landing import build_landing
from .pull_sources import PIPELINE_SCHEDULING_PERIOD, build_pull_sources

logger = logging.getLogger(__name__)


def bootstrap(
    api: NifiApiConnector,
    s3_access_key: str,
    s3_secret_key: str,
    s3_bucket: str,
    s3_key_prefix: str,
    s3_endpoint: str,
    internal_service_key: str,
    api_key: str,
) -> None:
    raw_root = f"{s3_key_prefix.strip('/') + '/' if s3_key_prefix else ''}raw/"
    root_entity = api.request("GET", "/flow/process-groups/root", None)
    root_flow = require_object(root_entity.get("processGroupFlow"), "root processGroupFlow")
    root_id = root_flow.get("id")
    if not isinstance(root_id, str):
        raise RuntimeError(f"NiFi root process group has no ID: response={root_entity!r}")

    ingestion_id = ensure_process_group(
        api,
        root_id,
        "Dataset Hub Ingestion",
        "Connector-owned ingestion. Byte lands in the raw S3 bucket; metadata commits through Storage API.",
        0.0,
        0.0,
    )
    # Dừng trước khi sửa: bootstrap là idempotent, nên nó phải chạy được trên
    # một cụm đang chạy chứ không chỉ trên cụm mới dựng.
    set_process_group_state(api, ingestion_id, "STOPPED")
    await_group_stopped(api, ingestion_id)
    # Nhánh folder cục bộ đã bị bỏ khỏi thiết kế: NiFi chạy trong container
    # nên nó chỉ đọc được thư mục của CHÍNH container đó, mà bind mount
    # ./data không tới nơi trong môi trường Docker lồng nhau — phải dựng một
    # tiến trình bridge `docker cp` file vào, tức là đã có một tiến trình
    # trên máy người dùng đụng được vào file rồi. Tiến trình đó gọi thẳng
    # cvat/cvat/apps/dataset_hub/dataset_hub_tools/upload_images.py là xong, ngắn hơn và không cần NiFi. Xoá ở
    # đây (không chỉ bỏ khỏi code) để cụm đã bootstrap trước đó cũng sạch.
    remove_process_group(api, ingestion_id, "Local Folder Source")
    # Group HTTP cũng đã bỏ: nó chưa bao giờ xử lý nguồn HTTP thật. Nguồn
    # kind="http"/"huggingface*" đi qua "Pull Sources" — ở đó `fetch_url` từ
    # claim response CHÍNH LÀ URL cần tải, nên một InvokeHTTP duy nhất phục
    # vụ được mọi kind. Group này chỉ còn là một InvokeHTTP trỏ
    # https://example.invalid, STOPPED từ đầu, chờ ai đó cấu hình tay —
    # đúng thứ thiết kế claim-based đã làm cho thừa.
    remove_process_group(api, ingestion_id, "HTTP Sources - Hugging Face and Kaggle")
    # Đổi tên = xoá group cũ + dựng group mới, vì bootstrap khớp theo tên. An
    # toàn ở đây vì mọi processor bên trong đều do bootstrap dựng lại nguyên
    # vẹn; chỉ mất flowfile đang nằm trong queue của group cũ, và
    # remove_process_group từ chối xoá nếu queue chưa rỗng.
    remove_process_group(api, ingestion_id, "S3 Sources")

    s3_id, s3_output, s3_quarantine = build_pull_sources(
        api, ingestion_id, internal_service_key, api_key
    )
    (
        landing_id,
        landing_input,
        landing_quarantine,
        build_commit_label_body,
        build_commit_parquet_body,
    ) = build_landing(
        api,
        ingestion_id,
        s3_access_key,
        s3_secret_key,
        s3_bucket,
        s3_endpoint,
        raw_root,
        internal_service_key,
    )

    ensure_connection(
        api, ingestion_id, "Pull sources -> landing", s3_output, landing_input, [],
        "OUTPUT_PORT", "INPUT_PORT", s3_id, landing_id
    )

    # Bốn output port "quarantine" (S3/HTTP/Local/Landing) nhận flowfile lỗi
    # nhưng trước đây không nối đi đâu — NiFi coi port không có outgoing
    # connection là Invalid, và item lỗi kẹt vĩnh viễn trong queue của port.
    # Gộp cả bốn vào một processor duy nhất ghi xuống quarantine/<run_id>/ trên
    # raw bucket, đúng bố cục ARCHITECTURE.md §3 — "quarantine/<run_id>/ file
    # lỗi, giữ để điều tra". run_id lấy từ ${filename}-${uuid} cho tới khi có
    # attribute batch/run thật hơn.
    #
    # Controller service riêng, không dùng chung `landing_credentials`: service
    # đó được tạo BÊN TRONG group landing_id nên chỉ landing_id và con cháu nó
    # nhìn thấy — ingestion_id (cha) không resolve được ID của nó, PUT sẽ báo
    # "Property references a Controller Service that does not exist".
    ingestion_credentials = ensure_controller_service(
        api,
        ingestion_id,
        "Object Store Credentials (quarantine)",
        {
            "Access Key ID": s3_access_key,
            "Secret Access Key": s3_secret_key,
            "Use Default Credentials": "false",
            "Use Anonymous Credentials": "false",
        },
    )
    enable_controller_service(api, ingestion_credentials)
    quarantine_writer = ensure_processor(
        api,
        ingestion_id,
        "Write quarantined items to raw bucket",
        "org.apache.nifi.processors.aws.s3.PutS3Object",
        "nifi-aws-nar",
        {
            "Bucket": s3_bucket,
            "Object Key": (
                raw_root + "quarantine/dt=${now():format('yyyy-MM-dd')}"
                "/${uuid}.${filename:substringAfterLast('.'):toLower()}"
            ),
            "Region": "us-east-1",
            "AWS Credentials Provider Service": ingestion_credentials,
            "Endpoint Override URL": s3_endpoint,
            "Use Path Style Access": "true",
            "Use Chunked Encoding": "false",
        },
        ["success", "failure"],
        PIPELINE_SCHEDULING_PERIOD,
        1400.0,
        700.0,
    )
    ensure_connection(
        api, ingestion_id, "Pull quarantine -> raw bucket", s3_quarantine, quarantine_writer, [],
        "OUTPUT_PORT", "PROCESSOR", s3_id, ingestion_id
    )
    ensure_connection(
        api, ingestion_id, "Landing quarantine -> raw bucket", landing_quarantine, quarantine_writer, [],
        "OUTPUT_PORT", "PROCESSOR", landing_id, ingestion_id
    )

    # Sau mọi ensure_connection, trước mọi start: xoá cạnh của lần bootstrap
    # trước mà thiết kế hiện tại không còn khai.
    prune_connections(api, s3_id)
    prune_connections(api, landing_id)
    prune_connections(api, ingestion_id)

    start_process_group(api, landing_id)
    # dataset.id/source.system tới từ claim response theo từng item (xem "Read
    # work attributes"), không phải config tĩnh — an toàn để tự chạy ngay sau
    # bootstrap. Trước đây group này bị bỏ STOPPED, khiến nguồn đăng ký qua
    # POST /v1/datasets/{id}/sources "kẹt" ở 0% cho tới khi ai đó start tay.
    start_process_group(api, s3_id)
    start_processor(api, quarantine_writer)
    # Processor MỚI được ensure_processor() tạo luôn ở trạng thái STOPPED cá
    # nhân (xem ensure_processor, POST tạo mới không set state) — start
    # process group không ép được các processor đã stopped riêng lẻ chạy lại
    # nếu chúng được tạo SAU lần group đã RUNNING từ trước. Xác nhận bằng
    # test thật: "Build commit-label request body" và "Build commit-parquet
    # request body" kẹt STOPPED, làm nghẽn toàn bộ nhánh nhãn/parquet dù group
    # báo RUNNING. Start tường minh từng processor mới thêm sau này ở đây,
    # đừng dựa vào start_process_group một mình.
    start_processor(api, build_commit_label_body)
    start_processor(api, build_commit_parquet_body)
    logger.info(
        "NiFi ingestion scaffold is ready",
        extra={
            "root_group_id": ingestion_id,
            "s3_group_id": s3_id,
            "landing_group_id": landing_id,
        },
    )
