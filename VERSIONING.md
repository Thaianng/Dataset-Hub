# Từ S3 vào Iceberg — Tài liệu triển khai

> Đọc xong tài liệu này bạn sẽ biết: một tấm ảnh đi từ lúc upload đến lúc team ML train được, qua bao nhiêu bước, mỗi bước ghi dòng nào vào bảng nào, và code thực tế chạy ra sao.

---

## Phần 0.0 — Cái gì đã build, cái gì còn là thiết kế đích

**Ngày 2026-08-17.** Code trong thư mục này triển khai **ngữ nghĩa** của tài liệu
(Phần 1 và Phần 2) nhưng **không** triển khai stack của nó. Đây là chủ ý, không
phải nợ kỹ thuật:

| | Tài liệu này mô tả | `build_hub/` đang chạy |
|---|---|---|
| Object store | AWS S3, 4 bucket riêng | **Viettel Cloud S3 thật**, 1 bucket dùng chung (`vtsai-datalake`), tách bằng prefix `dataset-hub/raw\|blobs\|curated/` — xem README |
| Bảng | Iceberg + Glue catalog | PostgreSQL |
| Engine ghi | Spark / EMR Serverless | Storage API (FastAPI) |
| Kích hoạt | S3 Event → SQS | NiFi hoặc client gọi `/v1/ingest/commit` |
| Membership version | bảng `dataset_manifest` | snapshot trong bảng Iceberg `dataset_hub.dataset_state` + header trong `dataset_versions` |

**Vì sao PostgreSQL thay vì Iceberg cho đường ingest:** bước đắt nhất của ingest
là khử trùng — "hash này đã có chưa". Trên PostgreSQL đó là một probe index
(~0,1 ms). Trên Iceberg đó là anti-join quét bảng, cần Spark, và mỗi commit đẻ
một snapshot nên chính tài liệu này (Phần 4, Phần 9) phải khuyến cáo micro-batch
≥ 2 phút. Iceberg vẫn là đích khi truy vấn phân tích trở thành workload chính —
lúc đó nó là **projection** dựng lại được từ PostgreSQL + CAS, và toàn bộ DDL ở
Phần 2 dùng nguyên.

Những gì đã chạy thật, có smoke test canh: T0–T4 (landing → hash → probe →
CopyObject sang CAS → `images`/`image_aliases`/`ingest_batches`), annotation
nguyên định dạng bất biến (`annotation_sets`/`annotation_set_assets`) và
đóng gói version có split theo hash cùng hai hash toàn vẹn/ngữ nghĩa.
**Chưa có:** pin annotation set vào dataset version, connector CVAT/auto-label,
compaction và `expire_snapshots` (Phần 6) — hai việc cuối chỉ tồn tại khi
Iceberg được bật.

Một chỗ triển khai **cố tình khác** tài liệu: ở Bước 2 Phần 3, tài liệu bỏ hẳn
file trùng nội dung trong cùng một lô, tức mất luôn dòng alias của lần nộp thứ
hai. Code giữ alias cho **mọi** lần nộp và chỉ khử trùng ở bảng `images` — đúng
với chính lý do tách hai bảng nêu ở T3.

### Việc đã xong — tra ở đây trước khi hỏi lại

`[x]` chạy thật, có kiểm chứng (smoke test hoặc test tay ghi lại kết quả).
`[ ]` chưa làm hoặc đã cân nhắc rồi quyết định hoãn — lý do ghi ngay dưới dòng.

**Lưu trữ & ingest**

- [x] T0–T4: landing → hash server-side → probe (mime/width/height/channels/
      pHash/EXIF) → CopyObject sang CAS → `images`/`image_aliases`/
      `ingest_batches`, cả hai đường NiFi và upload trực tiếp — kiểm chứng
      thật trên Viettel Cloud S3, cả đường NiFi lẫn đường presign trực tiếp
- [x] MinIO → Viettel Cloud S3 thật (`os-north-1.viettelcloud.vn`, bucket
      `vtsai-datalake`, dùng chung với hệ khác trong tổ chức). MinIO gỡ bỏ
      hoàn toàn: bỏ least-privilege IAM — key được whitelist cứng theo đúng
      tên bucket `vtsai-datalake` (kiểm chứng: tạo bucket khác đi qua được
      nhưng mọi thao tác sau đó trên bucket đó, kể cả bởi chính key tạo ra
      nó, đều bị từ chối), không có API tạo IAM user hay whitelist thêm
      bucket — tách raw/blobs/curated bằng prefix `dataset-hub/` thay vì
      bucket riêng, lifecycle áp qua GET-merge-PUT thủ công
      (`infra/viettel/apply_lifecycle.py`) vì `PutBucketLifecycleConfiguration`
      ghi đè toàn bộ rule của bucket — không được đụng tự động trên bucket
      dùng chung. Hai điểm tương thích ngầm phải vá để Viettel nhận request:
      boto3 tắt `payload_signing_enabled` + checksum "when_required", NiFi tắt
      `Use Chunked Encoding` trên `PutS3Object` — cả hai default aws-chunked
      streaming của AWS SDK, Viettel trả 400 rỗng. Xem README "Chạy" và "Đổi
      sang S3 khác".
- [x] Đóng gói dataset version: bảng Iceberg `dataset_hub.dataset_state`, phân
      vùng theo `dataset_id`. Mỗi freeze ghi state tự chứa rồi ghim snapshot ID
      bằng Iceberg tag; Viewer và Annotations time-travel đúng snapshot đó.
      Restore đọc snapshot cũ và ghi tiến thành một snapshot/version mới, không
      rollback bảng dùng chung. `manifest.json`, `manifest_sha256` và
      `content_digest` tiếp tục giữ danh tính và tính toàn vẹn ngữ nghĩa.
- [x] Query: keyset cursor, lọc `source_system`/`mime`/`shard_prefix`/`attrs`,
      presigned URL trả kèm mỗi kết quả search
- [x] Gallery xem ảnh ở tab **Viewer** của giao diện web — gọi thẳng
      `/v1/assets/search`, không cache
- [x] Metadata mức bộ dữ liệu (`datasets`) phỏng theo dataset card HuggingFace,
      **chỉ giữ field con người quyết định**: `status`/`visibility`/`gated`,
      `license`, `task_categories`/`languages`/`tags`/`annotations_creators`
      (TEXT[] + GIN, không JSONB — `tags @> ARRAY['x']` vừa có index vừa có
      kiểu), `metadata` JSONB + GIN cho field mở, `card_markdown`.
      Nối `dataset_versions.dataset_id` → `datasets` để
      hai không gian định danh (dataset_id UUID vs dataset_name TEXT) không còn
      rời nhau. Endpoint: `POST/GET/PATCH /v1/datasets`, `POST
      /v1/datasets/search`.
- [x] Từ vựng nhãn có ràng buộc: `task_definitions` (22 task, 3 nhóm) +
      `annotation_formats` (7 định dạng). Task quyết định định dạng nào hợp lệ,
      định dạng mang `cardinality` — `coco` là **một file chung cho cả bộ**,
      `yolo`/`voc-xml`/`mask-png` là **một file mỗi ảnh**. Cardinality thuộc về
      ĐỊNH DẠNG chứ không thuộc task: cùng object-detection nhưng COCO và YOLO
      nộp theo hai cách khác nhau. `/v1/annotations/commit` từ chối cặp
      task/format sai (422) **trước khi đọc byte**. `GET /v1/tasks` để UI dựng
      bộ chọn — thêm task là INSERT một dòng, không sửa code.
- [x] Upload từ trình duyệt: `POST /v1/uploads/direct` (multipart). Không dùng
      presigned PUT ở trình duyệt vì PUT cross-origin cần CORS trên bucket, mà
      `vtsai-datalake` dùng chung và `PutBucketCors` ghi đè toàn bộ cấu hình
      CORS — cùng loại rủi ro đã tránh ở lifecycle (kiểm chứng: bucket hiện
      `NoSuchCORSConfiguration`). Byte đi qua tiến trình API nên đường này chỉ
      hợp cỡ UI; nạp hàng loạt vẫn dùng `cvat/cvat/apps/dataset_hub/dataset_hub_tools/upload_dataset.py`.
- [x] `GET /v1/datasets/{id}/versions` — tra version theo UUID.
      `/v1/versions/{name}` cũ **không dùng được** cho slug kiểu
      `vtsai/road-signs`: dấu `/` dù đã encode `%2F` vẫn bị Starlette tách
      thành hai path segment nên rơi nhầm sang route hai đoạn (kiểm chứng: trả
      404 `dataset_name='vtsai', dataset_version='foo'`). `FreezeVersionRequest`
      nhận thêm `dataset_id` để ghi vào cột nối.
- [x] CLI và UI dùng chung một đường registry, ép ở tầng server chứ không phải
      quy ước client. `require_dataset()` trong `storage_api/app.py` chặn
      `/v1/uploads/presign` và `/v1/annotations/presign` nếu `dataset_id` chưa
      đăng ký — áp dụng cho MỌI client (CLI, UI, NiFi), không phải điều kiện
      riêng của từng bên. `cvat/cvat/apps/dataset_hub/dataset_hub_tools/register_dataset.py` đăng ký idempotent
      (get-or-create, kiểm mismatch khi chạy lại). `upload_dataset()` gọi
      `require_dataset` trước khi tốn công upload byte nào.
      `cvat/cvat/apps/dataset_hub/storage_client/annotation_uploader.py` gọi `POST
      /v1/annotations/validate` sau khi landing, trước khi commit — **cùng
      endpoint** UI wizard gọi, nên hai đường không thể lệch kết quả đối chiếu.
      Khi đối chiếu được (`supported=true`), `assets` gửi lên commit là
      `matched_hashes` từ báo cáo validate, không phải danh sách do manifest
      khai tay — sửa một lệch thật phát hiện khi test: trước đó CLI dùng đúng
      những gì manifest liệt kê nên `asset_reference_count` sai nếu manifest
      thừa/thiếu so với nội dung file thật. Mặc định strict (chặn khi không
      khớp), `--allow-unmatched-labels` hạ xuống cảnh báo.
- [x] Frontend React nối API thật, bỏ hoàn toàn `src/mock/datasets.ts`:
      danh sách dataset lọc theo tình trạng/modality/định dạng/size/task/
      license, wizard đăng ký 4 bước (thông tin → chọn task+format → upload ảnh
      → upload nhãn), trang chi tiết đọc `/v1/datasets/{id}`. Kiểm chứng đủ
      vòng: `empty` → upload ảnh → `unlabeled` → nộp COCO → `ready` → freeze
      → `n_frozen_versions=1`.
- [x] View `dataset_readiness` — **suy ra, không lưu**. Trả lời trực tiếp hai câu
      hỏi lọc: `readiness='ready'` (đủ nhãn) và `['unlabeled',
      'partial_labels']` (thiếu nhãn).
      Cột lưu cứng sẽ sai ngay khoảnh khắc ai đó thêm một ảnh mà quên cập nhật;
      view thì không nói dối được.
      Coverage chỉ đếm set **active** (chưa bị supersede) và có JOIN với
      `dataset_assets` để `n_labeled` không bao giờ vượt `n_assets`.
      Ngưỡng phải materialize: khi p95 `/v1/datasets/search` > 300 ms.
- [x] Tách `blobs` (byte, mọi loại nội dung) khỏi `images` (thuộc tính chỉ ảnh
      mới có). `blobs.kind` chọn probe nào chạy và segment CAS nào được dùng
      (`img/` hay `ann/`); ảnh giữ nguyên `img/` nên không object nào phải di
      chuyển. Migration tại chỗ trong `schema.sql`, chạy được cả trên DB có dữ
      liệu lẫn DB trống — đã chạy thật trên 3001 dòng, `seq` giữ nguyên và
      chuỗi FK `image_aliases → images → blobs` còn nguyên. Đây là điều kiện để
      nhãn đi chung đường ống ingest thay vì phải dựng đường ống thứ hai.
- [x] Lưu nhãn tổng quát nguyên byte trong `ann/sha256/…`; COCO JSON, YOLO TXT,
      mask PNG và VLM JSON đi qua cùng API mà không parse/convert. Quan hệ ảnh có
      thứ tự nằm ở `annotation_set_assets`, provenance nằm ở `annotation_sets`.
      Relabel tạo artifact mới với `supersedes`, không UPDATE artifact cũ. API
      gồm presign/commit/get/search theo dataset/task/format/source/ảnh. Smoke
      test chạy thật cả bốn định dạng, kiểm byte tải lại và relabel trên S3.
- [x] Commit ảnh trả kết quả từng file (`original_path → content_sha256`, status,
      alias hoặc lỗi), lưu trong `ingest_batch_items` nên replay trả đúng mapping.
- [x] Uploader hai pha ảnh + nhãn nhận manifest quan hệ theo relative path, dùng
      mapping hash server trả về rồi upload nguyên artifact; checkpoint resume
      ảnh và `annotation_set_id` làm idempotency key cho nhãn.
- [x] Pin nhãn vào version — bảng member có cột `annotation_set_ids`
      (mọi annotation set ACTIVE, tức chưa bị `supersedes`, phủ ảnh đó tại
      thời điểm freeze; có thể rỗng hoặc nhiều phần tử nếu một ảnh có nhãn
      cho nhiều task). `content_digest` giờ gộp `annotation_set_id` vào từng
      leaf hash — hai version cùng ảnh khác nhãn ra digest khác nhau.
      `manifest.json.annotation_sets_snapshot` lưu task/format tại đúng thời
      điểm freeze — version tự-đủ, đọc lại không cần join DB.
      Kiểm chứng thật qua các lần freeze liên tiếp trên cùng dataset: (v0)
      chưa có nhãn, (v1) có nhãn, (v2) relabel thật (nhãn mới `supersedes`
      nhãn cũ). Kết quả: v0≠v1 và v1≠v2. Xác nhận version cũ
      không bị "trôi" theo relabel sau đó: cả 4 version giữ nguyên digest của
      chính nó sau khi các version sau được tạo.
      Bug thật bắt được lúc build: `%s` trong psycopg được gán theo thứ tự
      XUẤT HIỆN TRONG CHUỖI SQL cuối cùng, không theo thứ tự `.append()` —
      subquery annotation_set_ids nằm trong SELECT (trước WHERE về mặt text)
      nên tham số của nó phải đứng trước tham số của WHERE trong list, không
      phải cứ append là đúng thứ tự.
- [x] Data + label versioning UI. Backend: `active_only` cho
      `POST /v1/annotation-sets/search` (ẩn set đã bị `supersedes`);
      module mới `storage_api/version_content.py` đọc lại partition
      Iceberg + `manifest.json` với cache LRU trong process
      (khoá theo `members_uri`, bất biến nên không cần TTL) — **quy tắc bắt
      buộc**: đọc lại version đã freeze KHÔNG BAO GIỜ dùng
      `stream_members()`/`_member_statement()` vì hai hàm đó tính "active"
      theo trạng thái sống hiện tại, sai ngay khi có ai relabel sau lúc
      freeze; endpoint mới `GET /v1/versions/{name}/{version}/members`
      (phân trang qua pyarrow, JOIN `image_aliases` bằng `DISTINCT ON` để
      dedup TRƯỚC khi cắt trang, không phải sau), `GET .../manifest`,
      `GET /v1/versions/{name}/compare?a=&b=` (set-difference bằng
      pyarrow.compute, trả sample tối đa 100 phần tử chứ không full list),
      `GET /v1/datasets/{id}/activity` (UNION `ingest_batches` +
      `annotation_sets` × 2 + `dataset_versions`, không thêm bảng
      activity_log riêng — upload ảnh không có actor thật vì hệ thống chưa
      có khái niệm người dùng đăng nhập ở bất kỳ đâu).
      Bug route thật bắt được khi test: FastAPI match theo thứ tự đăng ký —
      `/v1/versions/{name}/compare` phải đứng TRƯỚC
      `/v1/versions/{name}/{dataset_version}` trong file, nếu không "compare"
      bị route generic nuốt mất và hiểu nhầm thành tên version (404 sai).
      Frontend: `versionContext` (`live`/`{dataset_version}`) nâng lên
      `DatasetDetailPage`, đưa vào URL query (`?tab=&v=`) để F5 không mất
      chế độ xem; `ViewerTab`/`AnnotationsTab` rẽ nhánh live vs frozen —
      `uniqueAssets()` dedup client-side CHỈ còn dùng cho Live, version cụ
      thể dedup ở server; `AnnotationsTab` hiển thị active/superseded;
      `VersionsTab` thêm nút Freeze
      (nối `POST /v1/versions`, cũng chưa từng được UI gọi), nút "Xem trong
      Viewer", so sánh 2 version; tab Activity mới.
      Kiểm chứng qua vite dev server thật (proxy `/v1` → storage-api) với
      dataset test đầy đủ upload → freeze → xem members/manifest/activity
      qua đúng path frontend sẽ gọi, không chỉ gọi thẳng cổng 8001.
- [x] Sửa 2 lỗ hổng nhãn phát hiện qua audit thật (không phải đọc code):
      (1) **trùng tên ảnh khác nội dung khớp nhầm/mất nhãn im lặng** —
      `resolve_asset_references()` build map tên→hash bằng `dict.setdefault`,
      2 ảnh khác `content_sha256` cùng `original_name` chỉ 1 ảnh được giữ,
      ảnh kia biến mất khỏi map không cảnh báo. Sửa: build index phát hiện
      "mơ hồ" (≥2 content_sha256 khác nhau cùng khớp 1 key), trả riêng
      `ambiguous_references` — KHÔNG tự chọn đại. Đồng thời sửa luôn bug cũ
      hơn bị lộ ra khi audit: hàm chỉ dùng `original_name` (basename), chưa
      từng dùng `original_path` (đường dẫn tương đối đầy đủ, có cột riêng
      trong `image_aliases`) — "khớp full path" trong docstring cũ thực ra
      chưa bao giờ đúng nghĩa. Giờ ưu tiên path trước (không mơ hồ thì dùng
      luôn, không rơi xuống basename), path không tìm thấy mới thử basename
      rồi stem. Áp dụng cho cả `/v1/annotations/validate` (`ambiguous_count`/
      `ambiguous_references` mới trong response, `fits=false` nếu còn mơ hồ)
      và commit.
      (2) **relabel MỘT PHẦN ảnh xoá nhãn của phần không đổi** — `supersedes`
      hoạt động ở cấp CẢ FILE annotation_set, không cấp từng ảnh: nộp COCO
      mới chỉ chứa 2/5 ảnh với `supersedes` trỏ set cũ (ý định "chỉ sửa 2 ảnh
      này") làm 3 ảnh còn lại MẤT NHÃN HOÀN TOÀN khỏi trạng thái sống
      (`n_labeled_assets` 5→2, `readiness` ready→partial_labels) — xác nhận
      bằng test thật trước khi sửa, không phải suy đoán. Sửa: module mới
      `storage_api/coco_merge.py` — khi commit có `supersedes` VÀ
      `annotation_format="coco"`, dựng lại 1 file COCO GỘP (ảnh có trong file
      mới lấy annotation theo mới; ảnh chỉ có trong file cũ giữ nguyên
      annotation cũ; `image_id`/`annotation.id` re-index toàn bộ để tránh
      đụng độ giữa hai dải id độc lập của hai file) — file gộp trở thành nội
      dung THẬT (byte gốc) của annotation_set mới, không chỉ sửa ở tầng bảng
      quan hệ. `content_sha256`/`assets` tính lại từ nội dung ĐÃ GỘP, không
      dùng `request.assets` client khai (client chỉ validate được phần họ
      mới nộp, chưa biết sẽ gộp thêm). CHỈ áp dụng khi thật sự merge (có
      `supersedes` + format coco) — mọi trường hợp khác (nộp mới không
      supersede, hoặc supersede định dạng khác) giữ NGUYÊN hành vi cũ.
      Phạm vi CHỈ COCO (single_file) — `yolo`/`voc-xml`/`mask-png`
      (per_asset, 1 file/1 ảnh) không cần sửa vì relabel 1 ảnh vốn không đụng
      ảnh khác; `jsonl`/`csv`/`parquet` tạm giữ hành vi cũ (chưa đủ phạm vi).
      **Bug thứ hai bắt được lúc test merge** (không lộ ra khi chỉ đọc code):
      `commit_annotation()` bản đầu tính đúng `content_sha256` từ nội dung đã
      gộp, nhưng vẫn gọi `s3.copy_to_cas(request.landing_key, ...)` — hàm này
      `CopyObject` phía SERVER thẳng từ `landing_key` gốc (byte chưa gộp),
      hoàn toàn không đụng tới biến `content` đã gộp trong Python. Kết quả:
      DB nói đúng 5 ảnh nhưng file thật trên S3 vẫn chỉ có 2 ảnh — đúng kiểu
      lệch "file tải về không khớp DB" mà việc merge vốn phải tránh. Sửa:
      thêm `S3Connector.put_to_cas()` (ghi thẳng byte, không CopyObject),
      dùng nó khi `merged=True`, giữ `copy_to_cas()` cho path không merge
      (tối ưu, byte không đi qua process lần 2). Verify bằng cách TẢI LẠI
      file thật qua presigned URL sau merge — không chỉ tin field
      `asset_reference_count` trong response, đây chính là cách bắt được bug
      thứ hai (field DB đúng nhưng file thật sai).
      Kiểm chứng: relabel 1 phần đơn (2/5 ảnh) → tải file merge → đúng 5 ảnh,
      2 theo nhãn mới, 3 giữ nhãn cũ; relabel 1 phần LIÊN TIẾP 2 lần (v1 đủ 5
      → v2 sửa 2 ảnh → v3 sửa thêm 1 trong 3 ảnh "giữ nguyên" ở v2) → v3 đúng
      5 ảnh: 1 theo v3, 2 theo v2 (không đổi ở v3), 2 theo v1 gốc (chưa từng
      đổi). `n_labeled_assets` luôn giữ 5 xuyên suốt và `readiness` vẫn là
      `ready` vì relabel không làm mất độ phủ nhãn.
- [x] **Trùng tên ảnh/nhãn → cái mới THAY THẾ cái cũ**, thay vì chỉ chặn
      ambiguous (mục trên) — quyết định đơn giản hoá của người dùng thay cho
      phương án đổi tên tự động (`(1)`, `(2)`...) từng cân nhắc trước đó.
      **Ảnh**: thêm cột `image_aliases.superseded_by` (UUID, tự tham chiếu,
      NULL = active). Ảnh mới, trùng `dataset_id + original_name`, khác
      `content_sha256` VỚI ảnh cũ ĐANG active → alias cũ được đánh dấu
      `superseded_by` trỏ về alias mới, dòng cũ **vẫn còn trong bảng** (audit
      trail, không xoá). Bất biến giữ xuyên suốt: **tối đa 1 alias active cho
      mỗi `(dataset_id, original_name)`** — kể cả khi content TRÙNG (nộp lại
      đúng ảnh) vẫn supersede alias active cũ, vì mục tiêu là giữ đúng 1 bản
      ghi active mới nhất cho mỗi tên, không phải chỉ tránh trùng nội dung.
      Không phân biệt theo `source_system` — trùng tên trong cùng dataset là
      thay thế bất kể nguồn nộp nào (quyết định tường minh, đã đổi hành vi
      của 1 test cũ trong `smoke_and_benchmark.py` giả định "khác nguồn thì
      không phá nhau", nay không còn đúng). **7 nơi trong code phải lọc
      `superseded_by IS NULL`** để chỉ tính thành viên đang sống:
      `active_dataset_image_hashes`, `_member_statement` (freeze version),
      `resolve_asset_references` (2 query), `search`, `aliases_by_content`
      (ưu tiên qua `ORDER BY`, không WHERE cứng — version cũ freeze qua alias
      đã supersede vẫn phải hiển thị được, chỉ ưu tiên bản active làm đại
      diện tên), CTE `dataset_assets` và subquery `modality` trong view
      `dataset_readiness`. Cố ý **không** lọc ở `image()::alias_count` và
      `stats()::n_aliases` — đây là số liệu audit/lịch sử toàn cục, đếm mọi
      lần nộp kể cả đã supersede.
      **Nhãn**: `commit_annotation()` tự động suy ra `supersedes` khi client
      KHÔNG tự khai — tìm 1 annotation_set đang active (chưa bị set nào khác
      supersede) cùng `dataset_id + task + original_name`
      (`active_sibling_annotation_set()`, cùng điều kiện "active" đã dùng ở
      `dataset_readiness`/`_member_statement`). Nếu client ĐÃ tự khai
      `supersedes`, tôn trọng nguyên giá trị đó — suy luận chỉ lấp chỗ trống,
      không ghi đè ý định rõ ràng. Vì suy luận chạy TRƯỚC nhánh merge COCO đã
      có, một chuỗi relabel một phần liên tiếp (v1 đủ → v2 sửa vài ảnh, không
      khai supersedes → v3 sửa vài ảnh khác, cũng không khai) tự động nối
      đúng chuỗi — v3 merge với v2 (set NGAY TRƯỚC), không phải v1 gốc.
      **Bug thật bắt được lúc code/test** (không lộ khi chỉ đọc thiết kế):
      bản đầu của `active_alias_ids_by_name()` trả `dict[str, tuple[...]]`
      (1 alias/tên) — nếu DB có ≥2 alias active cùng tên (dữ liệu benchmark
      cũ nộp lại nhiều lần qua nhiều `source_system` trước khi cột này tồn
      tại), dict chỉ giữ 1 dòng ngẫu nhiên, dòng còn lại không bao giờ được
      supersede → bất biến "tối đa 1 active" không tự phục hồi được. Bắt được
      bằng test thật (chuỗi 3 lần thay thế liên tiếp, kiểm tra DB trực tiếp
      sau mỗi bước) chứ không phải đọc code. Sửa: đổi hàm trả
      `dict[str, list[UUID]]`, caller (`resolve_name_replacements`) supersede
      **toàn bộ** danh sách, không chỉ 1 phần tử. Kèm 1 lần backfill SQL
      (idempotent, trong `schema.sql`) dọn dữ liệu benchmark cũ đang vi phạm
      bất biến trước khi cột tồn tại — giữ active bản `ingested_at` mới nhất,
      supersede phần còn lại.
      Kiểm chứng: ảnh trùng tên khác nội dung 2 batch riêng → alias đúng bị
      thay; trùng tên NGAY TRONG 1 batch → vẫn phát hiện; chuỗi thay thế 3
      lần liên tiếp giữ đúng bất biến (kiểm DB trực tiếp: `count(*) FILTER
      (WHERE superseded_by IS NULL) GROUP BY dataset_id, original_name` không
      còn dòng nào > 1); freeze version rồi thay thế ảnh sau đó → đọc lại
      version cũ (`GET .../members`) vẫn thấy đúng ảnh tại thời điểm freeze,
      không lẫn ảnh mới; nhãn trùng tên cùng task tự động supersede,
      `n_labeled_assets` không cộng dồn; khác tên hoặc khác task → không tự
      supersede; client tự khai `supersedes` được tôn trọng nguyên vẹn; relabel
      một phần liên tiếp 2 lần qua auto-supersede (không khai tay) merge đúng
      chuỗi. `make smoke` + `npm run build` pass sau khi cập nhật 2 assertion
      trong `smoke_and_benchmark.py` phản ánh đúng hành vi thay thế mới.
- [x] **Tách `storage_api/database.py`** (1776 dòng, 1 class `DatabaseConnector`
      gộp 44 method trải 9 domain) thành `storage_api/db/*.py` theo domain
      (`core`, `upload_slots`, `datasets`, `tasks`, `assets`, `ingest_sources`,
      `annotations`, `ingest_batches`, `search`, `db_versioning`) — mỗi module
      hàm thuần nhận `pool: ConnectionPool` làm tham số đầu, đúng convention
      đã dùng ở `coco_merge.py`/`versioning.py`/`sources.py` (nhận `database`/
      `s3` làm tham số hàm, không có tiền lệ class OOP compose trong repo).
      `database.py` giờ chỉ còn 320 dòng — facade mỏng, mỗi method 1 dòng gọi
      thẳng hàm module tương ứng, re-export mọi dataclass — **API bên ngoài
      không đổi**, `app.py`/`ingest.py`/`annotation.py`/`coco_merge.py`/
      `versioning.py` (top-level) 0 dòng thay đổi. `delete_dataset`/
      `dataset_activity` (SQL chạm nhiều bảng khác domain, cần 1 transaction/
      1 UNION duy nhất) cố ý giữ nguyên trong `db/datasets.py`, không tách
      nhỏ hơn. Rút SQL fragment "annotation set active" (`NOT EXISTS ...
      newer.supersedes = ...`) — trùng lặp độc lập ở 3 chỗ từ trước khi tách —
      thành 1 hằng `ACTIVE_ANNOTATION_SET_CONDITION` trong `db/annotations.py`,
      dùng lại ở `db/db_versioning.py`.
      **Phát hiện thêm 1 bug thật, độc lập với việc tách** — dòng gọi
      `self.existing_hashes(...)` trong `resolve_asset_references()` (nhánh
      xử lý reference là chuỗi hex sha256 64 ký tự): hàm này chưa từng được
      định nghĩa, sẽ crash `NameError`/`AttributeError` nếu code path đó chạy.
      Giữ nguyên hành vi crash khi chuyển sang `db/assets.py` (không tự định
      nghĩa hàm để che lỗi), đánh dấu rõ bằng comment — sửa đúng ý định gốc để
      ở một lượt riêng, ngoài phạm vi việc tách này.
      Kiểm chứng: `python3 -c "from storage_api.database import
      DatabaseConnector"` import sạch; rebuild container, log khởi động không
      exception; `make smoke` pass (chạm hầu hết domain: ingest, dedup,
      replay, quarantine, annotation commit 4 format, search cursor/shard,
      freeze version, activity); chạy lại 4 test script supersede ảnh/nhãn từ
      trước — pass; `npm run build` pass; `database.py` giờ đứng thứ 5 về số
      dòng trong `storage_api/` (sau `app.py`/`models.py`/`s3.py`/`ingest.py`),
      không còn là file bất thường.

**Đã cân nhắc rồi hoãn có chủ ý — đừng đề xuất lại trừ khi điều kiện đổi**

- [ ] **Iceberg** — hoãn tới khi DuckDB đọc manifest > 10s hoặc ≥ 2 writer đồng
      thời. Cả hai chưa xảy ra ở quy mô hiện tại (freeze 1000 member: 0,05s).
      Xem "Vì sao PostgreSQL thay vì Iceberg" ở trên.
- [ ] **FiftyOne** — thử dựng thật (mongo + App + sync job), chạy được, nhưng
      bản OSS chỉ đọc file cục bộ nên buộc phải nhân bản toàn bộ lake ra một
      cache riêng, luôn trễ so với dữ liệu thật. Gỡ bỏ, thay bằng tab Viewer vì
      yêu cầu gốc ("xem layout ảnh") không cần filter sâu/similarity search mà
      FiftyOne mới thật sự đáng giá. Cân nhắc lại khi cần curation thật
      (near-duplicate, mislabeled candidate — Plan.md mục 10).

**Chưa làm — chưa bị chặn bởi gì, chỉ là chưa tới lượt**

- [ ] Authorization ở bất kỳ endpoint nào — lưu ý `datasets.visibility`/`gated`
      hiện chỉ là dữ liệu mô tả, **chưa có gì thi hành chúng**
- [ ] Xác minh nhãn khớp file: `assets` do client khai trong manifest, server
      chỉ kiểm các hash đó tồn tại và active trong dataset, **không đối chiếu
      với nội dung file nhãn**. Manifest sai → link sai, không có gì phát hiện.
      Đây là cái giá của việc giữ nguyên định dạng gốc. `record_count` vì vậy
      cũng luôn bằng 0.
- [ ] Migration có version (Alembic) — schema hiện chạy bằng
      `CREATE TABLE IF NOT EXISTS`, đổi schema trên DB có dữ liệu phải làm tay

---

## Phần 0 — Sửa lại một hiểu nhầm quan trọng

**Iceberg KHÔNG làm gì cả.** Nó không phải một service, không chạy daemon, không tự động quét S3.

Iceberg chỉ là **một quy ước về cách sắp xếp file trên S3**:

```
s3://dl-curated/warehouse/db_vision/images/
├── data/                                    ← file Parquet chứa dữ liệu thật
│   ├── ingest_date=2026-08-16/bucket=07/00000-1-abc.parquet
│   └── ingest_date=2026-08-16/bucket=23/00001-1-def.parquet
└── metadata/
    ├── v3.metadata.json                     ← "bảng hiện tại gồm những file nào"
    ├── snap-8891234567890123456.avro        ← snapshot (dùng cho time travel)
    └── 8891234567890123456-m0.avro          ← manifest: liệt kê file + thống kê min/max
```

Ai đó phải **chủ động ghi** vào đó. Người ghi là **Spark**. Iceberg chỉ đảm bảo việc ghi đó là atomic, có snapshot, có schema, và mọi engine khác (Trino, DuckDB, Athena) đọc được ngay.

Cụ thể ba việc Iceberg giúp bạn:

| Việc | Nếu không có Iceberg | Có Iceberg |
|---|---|---|
| Ghi đồng thời từ nhiều job | Job A ghi đè job B, mất dữ liệu | Optimistic concurrency, job thua sẽ retry |
| Cập nhật nhãn cũ | Phải đọc-sửa-ghi lại cả partition | `MERGE INTO` như SQL bình thường |
| Xem lại trạng thái tháng trước | Không thể | `VERSION AS OF <snapshot_id>` |
| Đổi cách partition | Rewrite toàn bộ dữ liệu | Partition evolution, dữ liệu cũ giữ nguyên |
| Query "ảnh có sha256 = X" | Quét toàn bộ Parquet | Bloom filter + min/max stats → bỏ qua 99% file |

---

## Phần 1 — Vòng đời của MỘT tấm ảnh

Theo dõi ảnh `IMG_4471.jpg` (312KB, chụp từ cam01) đi qua toàn hệ thống.

### T0 — Producer upload

```
PUT s3://dl-raw/landing/dt=2026-08-16/src=cam01/8f3a-4b21-uuid.jpg
```

**Iceberg: chưa có gì.** Bảng vẫn trống. Ảnh chỉ là một object trên S3, chưa ai biết nó tồn tại.

### T1 — S3 phát sự kiện

S3 Event Notification → SQS message:

```json
{ "bucket": "dl-raw",
  "key": "landing/dt=2026-08-16/src=cam01/8f3a-4b21-uuid.jpg",
  "size": 319488, "eventTime": "2026-08-16T09:14:22Z" }
```

**Iceberg: vẫn chưa có gì.**

### T2 — Worker xử lý (đây là nơi mọi thứ xảy ra)

Spark Streaming đọc SQS, với mỗi message làm 5 việc:

```
1. Đọc bytes từ landing/
2. Tính sha256          → a3f91b2c7d4e5f60...  (64 hex chars)
3. Kiểm tra tồn tại     → SELECT FROM images WHERE content_sha256 = 'a3f9...'
                          → KHÔNG có → đây là ảnh mới
4. Probe nội dung       → PIL.Image.open() → 1920×1080, JPEG, 3 channels
                          → EXIF: {Make: "Hikvision", DateTimeOriginal: ...}
                          → pHash: 0x8f3a2b1c4d5e6f70
5. Copy sang CAS        → CopyObject (server-side, không tải về máy)
                          s3://dl-blobs/img/sha256/a3/f9/a3f91b2c7d4e5f60...
```

### T3 — Ghi vào Iceberg ⭐

**Đây là câu trả lời cho "ghi thông tin gì vào bảng Iceberg".**

Hai dòng được ghi vào hai bảng khác nhau:

**Dòng 1 → bảng `images`** (mô tả *nội dung ảnh*, ảnh này chưa từng tồn tại):

| Cột | Giá trị | Lấy từ đâu |
|---|---|---|
| `content_sha256` | `a3f91b2c7d4e5f60...` | Bước 2 |
| `s3_bucket` | `dl-blobs` | Cố định |
| `s3_key` | `img/sha256/a3/f9/a3f91b2c7d4e5f60...` | Sinh từ hash |
| `size_bytes` | `319488` | Từ SQS event |
| `mime` | `image/jpeg` | Magic bytes (không tin đuôi file) |
| `width` / `height` | `1920` / `1080` | PIL probe |
| `channels` | `3` | PIL probe |
| `phash64` | `-8127346512930495376` | pHash (BIGINT có dấu) |
| `exif` | `{"Make":"Hikvision",...}` | PIL EXIF |
| `capture_ts` | `2026-08-16 09:12:07` | EXIF DateTimeOriginal |
| `first_seen_at` | `2026-08-16 09:14:31` | `current_timestamp()` |
| `status` | `active` | Mặc định |
| `ingest_date` | `2026-08-16` | Partition key |

**Dòng 2 → bảng `image_aliases`** (mô tả *lần nộp này*, ai nộp, path gốc là gì):

| Cột | Giá trị |
|---|---|
| `alias_id` | `01J8F3A...` (ULID) |
| `content_sha256` | `a3f91b2c7d4e5f60...` ← khoá nối sang `images` |
| `source_system` | `cam01` |
| `original_path` | `/mnt/nvr/2026/08/16/IMG_4471.jpg` |
| `original_name` | `IMG_4471.jpg` |
| `batch_id` | `stream-2026081609` |
| `ingested_at` | `2026-08-16 09:14:31` |
| `ingest_date` | `2026-08-16` |

> **Vì sao tách hai bảng?** Tuần sau đội khác export lại cùng tấm ảnh này từ NVR với tên `export_998.jpg`. Lúc đó `images` **không thêm dòng nào** (nội dung đã có), chỉ `image_aliases` thêm dòng thứ hai. Bạn giữ được đầy đủ vết truy xuất mà không tốn thêm 1 byte storage nào.

### T4 — Landing được dọn

Lifecycle rule xóa `dl-raw/landing/` sau 30 ngày. Ảnh giờ chỉ còn ở `dl-blobs/` (immutable) — và Iceberg biết chính xác nó nằm ở đâu.

### T5 — Gán nhãn (vài ngày sau)

Annotator mở CVAT, CVAT lấy ảnh qua presigned URL sinh từ `s3_key` trong bảng `images`. Gán xong → ghi vào `labels`:

| Cột | Giá trị |
|---|---|
| `label_id` | `01J8G7B...` |
| `content_sha256` | `a3f91b2c7d4e5f60...` ← gắn vào **nội dung**, không gắn vào alias |
| `task` | `detection` |
| `schema_version` | `v2` |
| `payload` | `{"boxes":[{"cls":"truck","x":120,"y":88,"w":340,"h":210}]}` |
| `class_names` | `["truck","car"]` ← denormalize để filter không phải parse JSON |
| `num_objects` | `2` |
| `annotator` | `hoa.nt` |
| `annotation_round` | `1` |
| `is_active` | `true` |
| `valid_from` | `2026-08-20 14:22:00` |
| `valid_to` | `NULL` |
| `label_date` | `2026-08-20` |

### T6 — Relabel (tháng sau, phát hiện sai)

**Không UPDATE.** Đóng bản cũ, mở bản mới:

```
Dòng cũ: annotation_round=1, is_active=false, valid_to='2026-09-15 10:00:00'
Dòng mới: annotation_round=2, is_active=true,  valid_to=NULL, num_objects=3
```

Giờ bạn trả lời được: *"model train tháng 8 dùng nhãn 2 object, model tháng 10 dùng nhãn 3 object"* — nguyên nhân chênh lệch metric nằm ở đây chứ không phải ở hyperparameter.

### T7 — Đóng gói dataset

```sql
INSERT INTO dataset_manifest ... WHERE is_active;
ALTER TABLE labels CREATE TAG `vehicle_det_v3.2.0` RETAIN 730 DAYS;
```

Ảnh của chúng ta giờ nằm trong `vehicle_det v3.2.0`, split `train`, cố định vĩnh viễn.

### Tóm tắt: ảnh xuất hiện ở đâu

```
dl-raw/landing/...              → tồn tại 30 ngày rồi biến mất
dl-blobs/img/sha256/a3/f9/...   → vĩnh viễn, immutable
images                          → 1 dòng, không bao giờ đổi (trừ status)
image_aliases                   → n dòng, mỗi lần được nộp lại thêm 1
labels                          → n dòng, mỗi lần relabel thêm 1, chỉ 1 dòng is_active
dataset_manifest                → 1 dòng cho mỗi dataset version chứa nó
shards/                         → nằm trong file .tar, tái sinh được
```

---

## Phần 2 — DDL đầy đủ

Chạy trên Spark SQL với Iceberg + Glue catalog.

```sql
CREATE DATABASE IF NOT EXISTS glue_catalog.db_vision
  LOCATION 's3://dl-curated/warehouse/db_vision';

-- ═══════════════ 1. IMAGES ═══════════════
CREATE TABLE glue_catalog.db_vision.images (
  content_sha256   STRING    NOT NULL,
  s3_bucket        STRING    NOT NULL,
  s3_key           STRING    NOT NULL,
  size_bytes       BIGINT,
  mime             STRING,
  width            INT,
  height           INT,
  channels         INT,
  phash64          BIGINT,
  exif             MAP<STRING,STRING>,
  capture_ts       TIMESTAMP,
  first_seen_at    TIMESTAMP NOT NULL,
  status           STRING    NOT NULL,     -- active|corrupt|pii_blocked|deleted
  ingest_date      DATE      NOT NULL
)
USING iceberg
PARTITIONED BY (ingest_date, bucket(64, content_sha256))
TBLPROPERTIES (
  'format-version'                = '2',
  'write.sort-order'              = 'content_sha256',
  'write.parquet.compression-codec' = 'zstd',
  'write.target-file-size-bytes'  = '134217728',
  'write.parquet.bloom-filter-enabled.column.content_sha256' = 'true',
  'write.metadata.delete-after-commit.enabled' = 'true',
  'write.metadata.previous-versions-max' = '100'
);

-- ═══════════════ 2. IMAGE_ALIASES ═══════════════
CREATE TABLE glue_catalog.db_vision.image_aliases (
  alias_id         STRING    NOT NULL,
  content_sha256   STRING    NOT NULL,
  source_system    STRING    NOT NULL,
  original_path    STRING,
  original_name    STRING,
  batch_id         STRING,
  ingested_at      TIMESTAMP NOT NULL,
  ingest_date      DATE      NOT NULL
)
USING iceberg
PARTITIONED BY (ingest_date)
TBLPROPERTIES (
  'format-version' = '2',
  'write.sort-order' = 'content_sha256',
  'write.parquet.bloom-filter-enabled.column.content_sha256' = 'true'
);

-- ═══════════════ 3. LABELS ═══════════════
CREATE TABLE glue_catalog.db_vision.labels (
  label_id         STRING    NOT NULL,
  content_sha256   STRING    NOT NULL,
  task             STRING    NOT NULL,
  schema_version   STRING    NOT NULL,
  payload          STRING,                 -- JSON
  class_names      ARRAY<STRING>,
  num_objects      INT,
  annotator        STRING,
  annotation_round INT       NOT NULL,
  confidence       DOUBLE,
  is_active        BOOLEAN   NOT NULL,
  valid_from       TIMESTAMP NOT NULL,
  valid_to         TIMESTAMP,
  label_date       DATE      NOT NULL
)
USING iceberg
PARTITIONED BY (label_date, task)
TBLPROPERTIES (
  'format-version' = '2',
  'write.sort-order' = 'content_sha256',
  'write.parquet.bloom-filter-enabled.column.content_sha256' = 'true',
  'write.delete.mode'  = 'merge-on-read',
  'write.update.mode'  = 'merge-on-read',
  'write.merge.mode'   = 'merge-on-read'
);

-- ═══════════════ 4. DATASET_MANIFEST ═══════════════
CREATE TABLE glue_catalog.db_vision.dataset_manifest (
  dataset_name       STRING    NOT NULL,
  dataset_version    STRING    NOT NULL,
  split              STRING    NOT NULL,
  content_sha256     STRING    NOT NULL,
  label_id           STRING    NOT NULL,
  images_snapshot_id BIGINT,
  labels_snapshot_id BIGINT,
  created_by         STRING,
  created_at         TIMESTAMP,
  frozen             BOOLEAN
)
USING iceberg
PARTITIONED BY (dataset_name, dataset_version);

-- ═══════════════ 5. INGEST_BATCHES (theo dõi vận hành) ═══════════════
CREATE TABLE glue_catalog.db_vision.ingest_batches (
  batch_id       STRING NOT NULL,
  source_system  STRING,
  status         STRING,                   -- running|success|failed
  n_scanned      BIGINT,
  n_new          BIGINT,
  n_dup_in_batch BIGINT,
  n_dup_in_lake  BIGINT,
  n_corrupt      BIGINT,
  started_at     TIMESTAMP,
  ended_at       TIMESTAMP,
  error_msg      STRING
)
USING iceberg;
```

### Vì sao `labels` dùng merge-on-read còn `images` không

`images` gần như chỉ INSERT (append-only) → **copy-on-write** cho file sạch, query nhanh.
`labels` bị UPDATE liên tục (đóng bản cũ khi relabel) → **merge-on-read** ghi delete-file nhỏ thay vì rewrite cả file 128MB. Đổi lại phải compact định kỳ, xem Phần 6.

---

## Phần 3 — Code backfill 10 triệu ảnh

Chạy một lần, chia lô 500k ảnh.

### Cấu hình Spark

```python
from pyspark.sql import SparkSession

spark = (SparkSession.builder
    .appName("backfill-images")
    .config("spark.sql.extensions",
            "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions")
    .config("spark.sql.catalog.glue_catalog", "org.apache.iceberg.spark.SparkCatalog")
    .config("spark.sql.catalog.glue_catalog.catalog-impl",
            "org.apache.iceberg.aws.glue.GlueCatalog")
    .config("spark.sql.catalog.glue_catalog.warehouse", "s3://dl-curated/warehouse")
    .config("spark.sql.catalog.glue_catalog.io-impl",
            "org.apache.iceberg.aws.s3.S3FileIO")
    # ảnh nặng — giới hạn partition để executor không OOM
    .config("spark.sql.files.maxPartitionBytes", "134217728")
    .config("spark.executor.memory", "8g")
    .config("spark.executor.memoryOverhead", "2g")
    .getOrCreate())
```

### Bước 1 — Đọc và hash

```python
from pyspark.sql import functions as F, Window

BATCH_ID = "backfill-001"
SOURCE   = "nvr_archive"

raw = (spark.read.format("binaryFile")
       .option("pathGlobFilter", "*.{jpg,jpeg,png,JPG,JPEG,PNG}")
       .option("recursiveFileLookup", "true")
       .load("s3://dl-raw/landing/src=nvr_archive/"))

hashed = raw.select(
    F.sha2(F.col("content"), 256).alias("content_sha256"),
    F.col("path").alias("original_path"),
    F.element_at(F.split(F.col("path"), "/"), -1).alias("original_name"),
    F.col("length").cast("bigint").alias("size_bytes"),
    F.col("content"))
```

> `sha2(content, 256)` load cả file vào memory executor. Ảnh 200KB–5MB thì ổn. Nếu có ảnh >50MB (y tế, vệ tinh) thì thay bằng pandas UDF đọc theo chunk.

### Bước 2 — Khử trùng trong lô

Nhiều file cùng nội dung trong cùng một lô — giữ 1.

```python
w = Window.partitionBy("content_sha256").orderBy("original_path")

deduped_in_batch = (hashed
    .withColumn("_rn", F.row_number().over(w))
    .filter(F.col("_rn") == 1)
    .drop("_rn"))

n_scanned = hashed.count()
n_uniq    = deduped_in_batch.count()
print(f"quét {n_scanned}, còn {n_uniq} sau khử trùng nội bộ")
```

### Bước 3 — Khử trùng với lake (anti-join)

Đây là chỗ bloom filter + sort order phát huy tác dụng.

```python
existing = spark.table("glue_catalog.db_vision.images").select("content_sha256")

truly_new = deduped_in_batch.join(existing, "content_sha256", "left_anti").cache()
n_new = truly_new.count()
print(f"{n_new} ảnh thực sự mới, {n_uniq - n_new} đã có trong lake")
```

### Bước 4 — Probe metadata + copy sang CAS

```python
from pyspark.sql.types import StructType, StructField, StringType, IntegerType, LongType, MapType
import io, boto3, imagehash
from PIL import Image

probe_schema = StructType([
    StructField("mime",     StringType()),
    StructField("width",    IntegerType()),
    StructField("height",   IntegerType()),
    StructField("channels", IntegerType()),
    StructField("phash64",  LongType()),
    StructField("exif",     MapType(StringType(), StringType())),
    StructField("ok",       StringType()),   # "ok" | "corrupt:<lý do>"
])

@F.udf(returnType=probe_schema)
def probe(content, sha):
    try:
        img = Image.open(io.BytesIO(content))
        img.verify()                          # kiểm tra toàn vẹn
        img = Image.open(io.BytesIO(content))  # verify() làm hỏng handle, mở lại
        w, h = img.size
        ph = int(str(imagehash.phash(img.convert("L"), hash_size=8)), 16)
        if ph >= 2**63: ph -= 2**64           # ép về BIGINT có dấu
        exif = {str(k): str(v)[:512] for k, v in (img.getexif() or {}).items()}
        mime = f"image/{(img.format or 'unknown').lower()}"
        ch   = len(img.getbands())
        if w < 32 or h < 32:
            return (mime, w, h, ch, ph, exif, "corrupt:too_small")
        return (mime, w, h, ch, ph, exif, "ok")
    except Exception as e:
        return (None, None, None, None, None, None, f"corrupt:{type(e).__name__}")

probed = (truly_new
    .withColumn("p", probe(F.col("content"), F.col("content_sha256")))
    .select("content_sha256", "original_path", "original_name", "size_bytes",
            "p.*"))

# Tách file hỏng ra
corrupt = probed.filter(F.col("ok") != "ok")
good    = probed.filter(F.col("ok") == "ok")
```

Copy sang CAS bằng **server-side CopyObject** — không tải bytes về Spark lần nữa:

```python
def copy_partition(rows):
    s3 = boto3.client("s3")
    out = []
    for r in rows:
        sha = r["content_sha256"]
        key = f"img/sha256/{sha[0:2]}/{sha[2:4]}/{sha}"
        src = r["original_path"].replace("s3a://", "").replace("s3://", "")
        src_bucket, src_key = src.split("/", 1)
        try:
            s3.copy_object(Bucket="dl-blobs", Key=key,
                           CopySource={"Bucket": src_bucket, "Key": src_key},
                           MetadataDirective="REPLACE",
                           ContentType=r["mime"],
                           ServerSideEncryption="aws:kms")
            out.append((sha, "dl-blobs", key, "ok"))
        except Exception as e:
            out.append((sha, None, None, f"copy_failed:{e}"))
    return iter(out)

copied = (good.rdd.mapPartitions(copy_partition)
          .toDF(["content_sha256", "s3_bucket", "s3_key", "copy_status"]))

final = (good.join(copied, "content_sha256")
         .filter(F.col("copy_status") == "ok"))
```

### Bước 5 — MERGE vào Iceberg

Dùng `MERGE INTO` chứ không `INSERT` — để chạy lại lô không sinh trùng (idempotent).

```python
rows = (final
    .withColumn("first_seen_at", F.current_timestamp())
    .withColumn("status", F.lit("active"))
    .withColumn("ingest_date", F.current_date())
    .withColumn("capture_ts",
        F.to_timestamp(F.col("exif")["DateTimeOriginal"], "yyyy:MM:dd HH:mm:ss"))
    .select("content_sha256","s3_bucket","s3_key","size_bytes","mime",
            "width","height","channels","phash64","exif","capture_ts",
            "first_seen_at","status","ingest_date"))

rows.createOrReplaceTempView("staging_images")

spark.sql("""
MERGE INTO glue_catalog.db_vision.images t
USING staging_images s
  ON t.content_sha256 = s.content_sha256
WHEN NOT MATCHED THEN INSERT *
""")
```

Alias thì luôn INSERT (mỗi lần nộp là một sự kiện độc lập):

```python
(final
 .select(
    F.expr("uuid()").alias("alias_id"),
    "content_sha256",
    F.lit(SOURCE).alias("source_system"),
    "original_path", "original_name",
    F.lit(BATCH_ID).alias("batch_id"),
    F.current_timestamp().alias("ingested_at"),
    F.current_date().alias("ingest_date"))
 .writeTo("glue_catalog.db_vision.image_aliases").append())
```

### Bước 6 — Ghi sổ lô

```python
spark.sql(f"""
INSERT INTO glue_catalog.db_vision.ingest_batches VALUES (
  '{BATCH_ID}', '{SOURCE}', 'success',
  {n_scanned}, {n_new}, {n_uniq - n_new}, {n_scanned - n_uniq},
  {corrupt.count()},
  TIMESTAMP '{started}', current_timestamp(), NULL)
""")
```

### Chạy theo lô

```bash
# Chia 10M thành 20 lô × 500k, chạy tuần tự để kiểm soát
for i in $(seq -w 001 020); do
  spark-submit backfill.py --batch-id "backfill-$i" \
    --input "s3://dl-raw/landing/part=$i/" || { echo "lô $i lỗi"; break; }
done
```

Hỏng ở lô 7 thì sửa rồi chạy tiếp từ lô 7 — `MERGE INTO` đảm bảo chạy lại không sinh trùng.

---

## Phần 4 — Code ingest liên tục

```python
sqs_df = (spark.readStream.format("aws-sqs")
    .option("sqsUrl", SQS_URL)
    .option("maxFilesPerTrigger", 5000)
    .load())

def process_batch(batch_df, batch_id):
    # y hệt bước 1–5 ở trên, chỉ khác input là danh sách key từ SQS
    ...
    spark.sql("MERGE INTO ... WHEN NOT MATCHED THEN INSERT *")

(sqs_df.writeStream
    .foreachBatch(process_batch)
    .option("checkpointLocation", "s3://dl-ops/checkpoints/ingest/")
    .trigger(processingTime="2 minutes")     # micro-batch, không cần realtime
    .start())
```

> `trigger 2 phút` chứ đừng continuous — mỗi commit Iceberg sinh một snapshot. Commit mỗi giây = 86400 snapshot/ngày = metadata phình khủng khiếp. 2 phút → 720 snapshot/ngày, vẫn nhiều nhưng compact được.

---

## Phần 5 — Ghi và cập nhật nhãn

> **Thiết kế lịch sử, không phải implementation hiện tại.** Mẫu SCD Type 2 và
> các cột detection-specific bên dưới đã được thay bằng annotation artifact
> nguyên định dạng, bất biến + `supersedes`, như trạng thái triển khai ở Phần
> 0.0. Giữ phần này
> chỉ để giải thích thiết kế Iceberg ban đầu; không dùng làm contract API.

### Nhãn mới

```python
(new_labels
 .withColumn("label_id", F.expr("uuid()"))
 .withColumn("annotation_round", F.lit(1))
 .withColumn("is_active", F.lit(True))
 .withColumn("valid_from", F.current_timestamp())
 .withColumn("valid_to", F.lit(None).cast("timestamp"))
 .withColumn("label_date", F.current_date())
 .writeTo("glue_catalog.db_vision.labels").append())
```

### Relabel — SCD Type 2 hai bước

```sql
-- Bước 1: đóng bản đang hiệu lực
MERGE INTO glue_catalog.db_vision.labels t
USING relabel_staging s
  ON  t.content_sha256 = s.content_sha256
  AND t.task = s.task
  AND t.is_active = true
WHEN MATCHED THEN UPDATE SET
  t.is_active = false,
  t.valid_to  = current_timestamp();

-- Bước 2: chèn bản mới với round tăng 1
INSERT INTO glue_catalog.db_vision.labels
SELECT uuid(), s.content_sha256, s.task, s.schema_version, s.payload,
       s.class_names, s.num_objects, s.annotator,
       COALESCE(prev.max_round, 0) + 1,
       s.confidence, 'draft', true, current_timestamp(), NULL, current_date()
FROM relabel_staging s
LEFT JOIN (
  SELECT content_sha256, task, max(annotation_round) AS max_round
  FROM glue_catalog.db_vision.labels GROUP BY 1, 2
) prev ON s.content_sha256 = prev.content_sha256 AND s.task = prev.task;
```

### Đóng gói dataset

```sql
INSERT INTO glue_catalog.db_vision.dataset_manifest
SELECT
  'vehicle_det', 'v3.2.0',
  CASE WHEN pmod(abs(hash(i.content_sha256)), 100) < 80 THEN 'train'
       WHEN pmod(abs(hash(i.content_sha256)), 100) < 90 THEN 'val'
       ELSE 'test' END,
  i.content_sha256, l.label_id,
  (SELECT max(snapshot_id) FROM glue_catalog.db_vision.images.snapshots),
  (SELECT max(snapshot_id) FROM glue_catalog.db_vision.labels.snapshots),
  'anhnv', current_timestamp(), true
FROM glue_catalog.db_vision.images i
JOIN glue_catalog.db_vision.labels l USING (content_sha256)
WHERE i.status = 'active'
  AND l.is_active AND l.task = 'detection'
  AND i.width >= 640 AND i.height >= 480;

ALTER TABLE glue_catalog.db_vision.labels
  CREATE TAG `vehicle_det_v3.2.0` RETAIN 730 DAYS;
ALTER TABLE glue_catalog.db_vision.images
  CREATE TAG `vehicle_det_v3.2.0` RETAIN 730 DAYS;
```

Chia split bằng `hash` chứ không `rand()` — cùng ảnh luôn rơi vào cùng split ở mọi lần chạy, thêm ảnh mới không xáo trộn split cũ.

---

## Phần 6 — Bảo trì (Airflow DAG hằng ngày)

```python
# 02:00 — gộp file nhỏ + gộp delete file của merge-on-read
spark.sql("""CALL glue_catalog.system.rewrite_data_files(
  table => 'db_vision.labels', strategy => 'sort',
  sort_order => 'content_sha256',
  options => map('target-file-size-bytes','134217728','min-input-files','10'))""")

spark.sql("""CALL glue_catalog.system.rewrite_position_delete_files(
  table => 'db_vision.labels')""")

# 03:00 — gộp manifest (nhiều snapshot → nhiều manifest nhỏ → query chậm)
spark.sql("CALL glue_catalog.system.rewrite_manifests('db_vision.images')")

# 04:00 — dọn snapshot cũ hơn 30 ngày, giữ tối thiểu 100 snapshot gần nhất
spark.sql("""CALL glue_catalog.system.expire_snapshots(
  table => 'db_vision.images',
  older_than => TIMESTAMP '{{ macros.ds_add(ds, -30) }} 00:00:00',
  retain_last => 100)""")

# Chủ nhật — dọn file mồ côi (CHỈ khi không có job nào đang ghi)
spark.sql("""CALL glue_catalog.system.remove_orphan_files(
  table => 'db_vision.images',
  older_than => TIMESTAMP '{{ macros.ds_add(ds, -7) }} 00:00:00')""")
```

> ⚠️ `expire_snapshots` sẽ **phá vỡ tag** trỏ vào snapshot hết hạn — dataset version của bạn sẽ không đọc lại được. Luôn `RETAIN n DAYS` khi tạo tag production, và Iceberg sẽ tự bảo vệ snapshot đó khỏi bị expire.

---

## Phần 7 — Truy vấn kiểm chứng

Chạy sau backfill để xác nhận mọi thứ đúng.

```sql
-- 1. Tổng quan
SELECT count(*) AS n_images,
       round(sum(size_bytes)/1e12, 2) AS total_tb,
       count(DISTINCT mime) AS n_formats
FROM db_vision.images WHERE status = 'active';

-- 2. Hiệu quả dedup — con số bạn báo cáo cho sếp
SELECT
  (SELECT count(*) FROM db_vision.image_aliases) AS n_submissions,
  (SELECT count(*) FROM db_vision.images)        AS n_unique,
  round(1 - (SELECT count(*) FROM db_vision.images)::double
          / (SELECT count(*) FROM db_vision.image_aliases), 4) * 100 AS dedup_pct;

-- 3. Nội dung nào bị nộp lại nhiều nhất
SELECT content_sha256, count(*) AS n,
       array_agg(DISTINCT source_system) AS sources
FROM db_vision.image_aliases GROUP BY 1 HAVING count(*) > 1
ORDER BY n DESC LIMIT 20;

-- 4. Ảnh chưa có nhãn — hàng đợi cho annotator
SELECT i.content_sha256, i.s3_key, i.width, i.height
FROM db_vision.images i
LEFT JOIN db_vision.labels l
  ON i.content_sha256 = l.content_sha256 AND l.is_active AND l.task = 'detection'
WHERE i.status = 'active' AND l.label_id IS NULL
LIMIT 1000;

-- 5. Nhãn mồ côi — dấu hiệu pipeline sai
SELECT count(*) FROM db_vision.labels l
LEFT JOIN db_vision.images i USING (content_sha256)
WHERE i.content_sha256 IS NULL;   -- phải = 0

-- 6. Nhiều bản active cùng lúc — vi phạm bất biến
SELECT content_sha256, task, count(*) FROM db_vision.labels
WHERE is_active GROUP BY 1,2 HAVING count(*) > 1;   -- phải rỗng

-- 7. Sức khoẻ bảng — file có bị vụn không?
SELECT count(*) AS n_files,
       round(avg(file_size_in_bytes)/1048576, 1) AS avg_mb,
       round(min(file_size_in_bytes)/1048576, 1) AS min_mb
FROM db_vision.images.files;
-- avg_mb nên gần 128. Nếu < 20 → cần rewrite_data_files gấp

-- 8. Lịch sử snapshot
SELECT snapshot_id, committed_at, operation, summary['added-records'] AS added
FROM db_vision.images.snapshots ORDER BY committed_at DESC LIMIT 20;

-- 9. Time travel — trạng thái lúc đóng dataset v3.2.0
SELECT count(*) FROM db_vision.labels VERSION AS OF 'vehicle_det_v3.2.0'
WHERE is_active;
```

---

## Phần 8 — Thứ tự làm

| Ngày | Việc | Xong khi |
|---|---|---|
| 1 | Tạo 4 bucket, bật versioning/KMS/lifecycle | `aws s3 ls` chạy được |
| 2 | Tạo Glue database + chạy DDL Phần 2 | `SELECT count(*)` trên bảng rỗng trả 0 |
| 3 | Dựng EMR Serverless, test Spark ghi 100 dòng giả vào `images` | Trino đọc thấy 100 dòng đó |
| 4–5 | Viết `backfill.py`, chạy thử **10.000 ảnh** | Query 1–7 Phần 7 đều hợp lý |
| 6 | Đo: tỉ lệ dedup, tỉ lệ corrupt, thời gian/1000 ảnh | Ngoại suy được thời gian cho 10M |
| 7–20 | Chạy 20 lô × 500k | 10M ảnh trong `images` |
| 21–25 | Nạp nhãn hiện có, map về `content_sha256` | Query 5 và 6 đều trả rỗng |
| 26–30 | Airflow DAG bảo trì + Trino cho team | `avg_mb` ổn định quanh 128 |
| 31+ | Ingest liên tục, dataset_manifest, WebDataset export | Ảnh mới vào lake < 5 phút |

**Đừng chạy 10M ngay.** Chạy 10k trước, nhìn số dedup và corrupt — chúng sẽ nói cho bạn biết dữ liệu thật của bạn trông ra sao, và thường khác xa dự đoán.

---

## Phần 9 — Bảy lỗi thường gặp

| Lỗi | Hậu quả | Cách tránh |
|---|---|---|
| Commit Iceberg quá thường xuyên | Hàng chục nghìn snapshot, query chậm dần rồi treo | Micro-batch ≥ 2 phút, compact hằng ngày |
| Không compact `labels` (merge-on-read) | Delete file chồng chất, `SELECT` chậm 10× sau 1 tháng | `rewrite_position_delete_files` hằng ngày |
| `INSERT` thay vì `MERGE` khi backfill | Chạy lại lô → dữ liệu trùng, phải dọn thủ công | Luôn `MERGE INTO ... WHEN NOT MATCHED` |
| `expire_snapshots` không chừa tag | Dataset version cũ không đọc lại được, mất khả năng tái lập | `RETAIN 730 DAYS` khi tạo tag |
| Ghi `payload` JSON mà không denormalize | Filter theo class phải parse JSON 10M dòng | Thêm cột `class_names ARRAY<STRING>` |
| Nhãn gắn vào `alias_id` thay vì `content_sha256` | Ảnh trùng phải gán nhãn lại từ đầu | Nhãn luôn gắn vào nội dung |
| Quên `maxPartitionBytes` | Executor OOM giữa lô 8/20 | Đặt 128MB, executor 8g + 2g overhead |

---

## Phụ lục — Cheat sheet Iceberg

```sql
-- Metadata tables (đọc như bảng thường)
SELECT * FROM db_vision.images.snapshots;    -- lịch sử commit
SELECT * FROM db_vision.images.files;        -- danh sách file + stats
SELECT * FROM db_vision.images.manifests;    -- manifest
SELECT * FROM db_vision.images.history;      -- ai commit lúc nào
SELECT * FROM db_vision.images.refs;         -- danh sách tag & branch
SELECT * FROM db_vision.images.partitions;   -- phân bố partition

-- Time travel
SELECT * FROM db_vision.labels VERSION AS OF 8891234567890123456;
SELECT * FROM db_vision.labels VERSION AS OF 'vehicle_det_v3.2.0';
SELECT * FROM db_vision.labels TIMESTAMP AS OF '2026-08-01 00:00:00';

-- Rollback khi ghi nhầm
CALL glue_catalog.system.rollback_to_snapshot('db_vision.images', 8891234567890123456);

-- Branch để thử nghiệm không ảnh hưởng production
ALTER TABLE db_vision.labels CREATE BRANCH `exp_relabel`;
-- ghi vào branch: spark.conf.set("spark.wap.branch", "exp_relabel")
ALTER TABLE db_vision.labels DROP BRANCH `exp_relabel`;

-- Thêm cột (an toàn, không rewrite dữ liệu cũ)
ALTER TABLE db_vision.images ADD COLUMN blur_score DOUBLE;

-- Đổi partition (dữ liệu cũ giữ nguyên layout, dữ liệu mới theo layout mới)
ALTER TABLE db_vision.images ADD PARTITION FIELD bucket(128, content_sha256);
```
