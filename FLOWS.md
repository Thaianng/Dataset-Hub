# Bản đồ luồng

Toàn bộ chức năng đang chạy, đọc trực tiếp từ mã nguồn ngày 2026-09-02:
10 router HTTP, 3 worker nền, 6 loại nguồn ingest, 8 tab giao diện.

[README.md](./README.md) mô tả *cách dựng và vận hành* stack; file này trả lời
*hệ có những luồng nào và mỗi luồng đi qua đâu*. [VERSIONING.md](./VERSIONING.md)
là hợp đồng dữ liệu bên dưới tất cả.

Mọi con số trong file này đo trên cụm đang chạy, không phải ước lượng.

---

## Mục lục

- [A · Đưa dữ liệu vào](#a--đưa-dữ-liệu-vào)
- [B · Nhãn](#b--nhãn)
- [C · Kiểm soát chất lượng](#c--kiểm-soát-chất-lượng)
- [D · Version bất biến](#d--version-bất-biến)
- [E · Vòng đời và vận hành](#e--vòng-đời-và-vận-hành)
- [F · Giao diện](#f--giao-diện)

---

## A · Đưa dữ liệu vào

Bốn đường vào, khác nhau ở chỗ **ai giữ byte** và **byte lớn cỡ nào**. Mọi
đường đều kết thúc ở cùng một chỗ: content-addressed storage với SHA-256 do
server tự tính từ byte thật — không phải do client khai.

### A1. Upload trực tiếp

`POST /v1/uploads/presign` · `POST /v1/uploads/direct` · `POST /v1/ingest/commit`

Đường ngắn nhất. Client xin link ký sẵn rồi PUT thẳng lên S3, byte không đi
qua API.

```
presign → client PUT lên S3 → POST /v1/ingest/commit
  → đọc byte · SHA-256 · probe ảnh
  → khử trùng trong lô → khử trùng với lake
  → CopyObject sang CAS (server-side, byte không qua API lần nữa)
  → transaction: images + image_aliases + sổ lô
```

| | |
|---|---|
| Idempotent | theo `batch_id` — gọi lại phát lại kết quả cũ, không nhân đôi |
| Trùng tên | alias mới supersede alias cũ cùng `(dataset_id, original_name)` |
| Hỏng | vào `ingest_quarantine` kèm lý do, không làm chết cả lô |

### A2. Kéo từ nguồn xa

`POST /v1/datasets/{id}/sources` → `POST /v1/ingest/sources/claim`

Server **liệt kê** nguồn trước để người dùng duyệt. Ảnh rời đi qua NiFi;
archive dataset (`.zip`, `.tar`, `.tar.gz`, `.tar.zst`) đi qua worker riêng để
mọi kích thước đều có cùng hành vi unpack và duyệt nhãn.

```
đăng ký nguồn → liệt kê file → pending  (chờ người duyệt)
  → người bỏ bớt file → POST /start → ready
  → ảnh rời: NiFi POST /sources/claim → tải · commit
  → archive: large-file worker → tải · unpack ảnh · phát hiện nhãn
  → done
```

Nếu phần đang chọn có archive, `/start` chỉ chấp nhận **đúng một archive và
không kèm file khác**. Một thư mục có ba archive phải tạo ba dataset; UI khóa
nút bắt đầu cho tới khi người dùng giữ lại đúng một file.

Sáu loại nguồn, mỗi loại một hàm liệt kê riêng trong `storage_api/sources.py`:

| `kind` | nguồn | ghi chú |
|---|---|---|
| `s3` | bucket khác | liệt kê key theo prefix |
| `http` | directory listing | parse HTML, thường không biết kích thước |
| `huggingface` | repo dataset | ảnh rời |
| `huggingface-labels` | repo dataset | PHA 2 — tự đăng ký sau khi ảnh xong |
| `huggingface-parquet` | repo dataset | ảnh nhúng byte trong cột |
| `modelscope` | repo dataset | CDN Trung Quốc, có hỗ trợ HTTP Range |

| | |
|---|---|
| Duyệt file | gate nằm trong `WHERE` của `claim_source_items()` — NiFi không cần biết gì |
| Giao lại | ngưỡng stale theo **kích thước**: 5 phút + 1 phút mỗi 10 MB, trần 12 giờ |
| Bỏ cuộc | sau 5 lần claim mà chưa lần nào báo kết quả |

Ngưỡng theo kích thước không phải tinh chỉnh: một hằng số 5 phút từng khiến
file 95,6 GB bị giao lại 5 lần trong 25 phút rồi đánh dấu
`abandoned_after_5_claims` dù không có gì hỏng.

### A3. Archive hoặc file rất lớn — tuyến riêng

Tự động với mọi archive dataset, hoặc khi `size_bytes > 5 GB`.
`storage_api/large_file_worker.py`

Trên 5 GB, item **không** giao cho NiFi. Mô hình FlowFile buộc byte nằm đủ
trên đĩa trước khi bước sau chạy — đo thật: file 89 GB nằm nguyên trong
`content_repository`, chưa một byte nào lên S3.

```
claim_large_file_items()          (gương của claim NiFi, đảo đúng 1 điều kiện)
  → probe Range → tải 4 dải byte song song   (streaming, không chạm đĩa)
  → multipart lên landing
  → bung archive tuần tự → land + commit theo lô 128
  → rút file nhãn → landed
```

| | |
|---|---|
| Ngưỡng 5 GB | đúng giới hạn một lần PUT của S3 — ranh giới giao thức, không phải lựa chọn |
| Nối lại tải | hỏi S3 phần nào đã xong; đứt ở 90% không phải tải lại từ đầu |
| Nối lại bung | bỏ qua lô đã commit theo `batch_id` tất định |
| Lỗi tạm | 5xx/408/429/đứt mạng → trả về hàng đợi; 4xx → quarantine |
| Bộ nhớ đỉnh | `số luồng × kích thước phần`, độc lập với kích thước file |

**Đã chạy thật:** 68 GB → 999.999 ảnh + 1.997.975 liên kết nhãn.
Tải 6,9–13 MB/s, bung ~91 ảnh/giây.

Tại sao tải song song không phải tối ưu hoá sớm: CDN nguồn cho burst vài GB
rồi bóp **mỗi kết nối** xuống ~2 MB/s. Giới hạn là per-connection, không phải
per-IP — 4 dải song song cho gấp 4,4 lần.

### A4. Tách file gộp thành ảnh rời

Bốn nhóm định dạng chứa nhiều ảnh bên trong, mỗi tuyến có cách mở riêng:

| dạng | module | vì sao tách riêng |
|---|---|---|
| `.zip` tải trực tiếp | `archive.py` | entry đã là byte ảnh; chặn zip-bomb + path traversal |
| `.zip` / `.tar*` từ nguồn xa | `large_file_worker.py` → `archive_stream.py` | một archive = một dataset; giữ đường dẫn entry để khớp nhãn |
| `.parquet` | `parquet_split.py` | đọc theo row-group qua Range GET, không nạp cả file |
| `.pdf` | `pdf_split.py` | "ảnh của trang N" chỉ tồn tại sau khi rasterize |
| `.tar.zst` | `archive_stream.py` | streaming từ S3, dùng cho tuyến file lớn |

PDF không tách được ở client (khác `.zip`, nơi entry đã là byte ảnh sẵn có) —
mỗi trang là bản vẽ vector/raster hỗn hợp, phải render ở một độ phân giải cụ
thể mới thành ảnh.

---

## B · Nhãn

Mô hình hiện tại giữ file nhãn **nguyên định dạng gốc** trong CAS, nối tới ảnh
qua `annotation_set_assets`. Mô hình canonical-JSONL cũ (`labels`,
`label_assets`, `label_schemas`) đã bị `DROP` — xem ghi chú trong `schema.sql`.

### B1. Nộp nhãn thủ công

`POST /v1/annotations/validate` → `POST /v1/annotations/commit`

Đối chiếu trước, commit sau. Validate cho biết file nhãn khớp được bao nhiêu
ảnh **trước khi** ghi gì.

```
presign → PUT file nhãn → /validate      (đối chiếu tên ảnh)
  → /commit → kiểm task↔format → suy ra supersedes
  → gộp COCO nếu relabel một phần → ghi annotation_set
```

| | |
|---|---|
| Định dạng | COCO · YOLO · VOC-XML · JSONL · CSV · mask-PNG · Parquet |
| Khớp tên | 4 tầng: đường dẫn đầy đủ → tên trần → thân không đuôi → sha256 hex |
| Mơ hồ | một tên khớp nhiều ảnh khác nhau → báo riêng, **không** chọn đại |
| Relabel | export mới → hash mới → dòng mới với `supersedes`; không SCD Type 2 |

Gộp COCO khi relabel một phần là bắt buộc: `supersedes` vốn thay thế **cả
file**, nên không gộp thì ảnh không có trong file mới sẽ mất nhãn hoàn toàn dù
người dùng chỉ định sửa vài ảnh.

### B2. Nhãn nằm trong archive

Tự động sau khi bung ảnh. `storage_api/archive_labels.py`

Bộ OCR thường đóng gói nhãn cùng ảnh trong một archive. MonkeyDoc v2 mở đầu
bằng 2,6 GiB JSON **trước** byte ảnh đầu tiên.

```
ZIP: nhận diện COCO/YOLO/VOC/JSONL/CSV/Parquet theo tên file
  → validate với ảnh vừa bung → annotation_set(review_status=pending)
TAR: quét .json/.jsonl         (dừng sớm sau 2.000 entry không thấy nhãn)
  → đọc theo dòng              (file 1,46 GiB không nằm trọn trong RAM)
  → JSON array → JSONL → cắt tiền tố → annotation_set(pending)
```

| | |
|---|---|
| Chạy sau ảnh | muốn cắt tiền tố phải biết ảnh land theo đường dẫn nào |
| Cắt tiền tố | theo hậu tố chung, không hardcode — bộ sau có tiền tố khác |
| Lỗi nhãn | không giết phần ảnh đã commit; ảnh vẫn dùng được, chỉ thiếu ground truth |
| Dừng sớm | quét trọn 68 GB mất 26 phút; dừng sớm còn 0,4 phút, vẫn đủ nhãn |
| Chờ duyệt | `pending` không tính coverage và không được đưa vào version |
| Sử dụng | PATCH review thành `accepted`; readiness/version bắt đầu tính nhãn |
| Bỏ qua | PATCH review thành `rejected`; artifact vẫn còn để truy vết nhưng không dùng |

Không dừng ở file nhãn **đầu tiên**: bộ này có hai file liền nhau
(`html.json` rồi `otsl.json`), dừng sớm sẽ mất nửa số nhãn. Đặt
`lookahead_entries=0` để tắt hẳn khi archive có bố cục lạ.

### B3. Gán nhãn trong Label Studio

`POST /v1/datasets/{id}/labelstudio/provision`

Mỗi project là **một chuỗi version riêng**. Bộ dữ liệu cắt thành 5 phần thì 5
chuỗi chạy song song, không giẫm lên nhau — tập ảnh của chúng rời nhau
(`labelstudio_project_assets` đảm bảo điều đó).

```
provision  → đọc mọi COCO active đã accepted
  → đổi bbox/polygon thành Label Studio prediction theo từng ảnh
  → sinh label config theo task → chia project và đẩy ảnh + nhãn gợi ý
  → người gán nhãn → webhook báo về
  → chốt tại checkpoint → commit_annotation() tự suy supersedes
```

`categories` trở thành lớp nhãn trong giao diện; bbox của detection và polygon
của segmentation trở thành prediction có thể sửa/Submit. Prediction không tự
đánh dấu task hoàn thành. COCO RLE chưa biểu diễn được bằng `PolygonLabels` nên
provision trả `422` rõ ràng thay vì bỏ nhãn âm thầm.

Keycloak chỉ làm OIDC **cho Label Studio**; nó không xác thực cho Dataset Hub.

### B4. Tiền gán nhãn bằng IDP

`POST /v1/datasets/{id}/prelabel/run` · worker nền `prelabel_worker.py`

Gọi mô hình ngoài sinh COCO nháp.

```
tạo run → worker claim → gọi IDP từng ảnh
  → gộp thành 1 COCO → commit annotation_set (live)
```

Dùng thread nền poll Postgres thay vì `BackgroundTasks` (chết theo request,
không resume được sau restart) hay endpoint kiểu "step" (thừa phức tạp khi
việc chỉ là gọi HTTP).

---

## C · Kiểm soát chất lượng

### C1. Quét PII

`POST /v1/datasets/{id}/pii-scan/run` · worker nền `pii_scan_worker.py`

Vision LLM soi từng ảnh tìm thông tin cá nhân.

```
tạo run → worker claim → 1 HTTP call mỗi ảnh
  → ghi phát hiện → run kết thúc khi hết item
```

Cố ý **không** tạo annotation set hay version nào: kết quả PII là để *người*
xem quyết định, không phải nhãn để train.

### C2. Duyệt công bố

`POST /v1/datasets/{id}/publish-requests`

`draft → published` **không** đi qua `PATCH` trực tiếp — phải qua
`publish_requests` rồi admin duyệt. Các chuyển trạng thái khác
(`published → deprecated/disabled`, lùi về `draft`) không bị chặn.

---

## D · Version bất biến

`POST /v1/versions` · `storage_api/versioning.py`

Version chỉ được ghi **sau khi** cả ba thứ tồn tại: state commit, Iceberg
snapshot tag, và manifest trên S3.

```
chọn thành viên → chia split   (theo attrs, hoặc tỷ lệ người tạo khai)
  → ghi dataset state vào Iceberg → gắn snapshot tag
  → ghi manifest lên S3 → INSERT dòng version
```

| | |
|---|---|
| Nội dung | identity ảnh, split, annotation-set id, metadata alias, vị trí S3 |
| So sánh | `GET /v1/datasets/{id}/versions/compare` |
| Khôi phục | `POST .../versions/{ver}/restore` — sao chép snapshot thành version bất biến mới; không ghi đè Live |
| Tải về | manifest + link ký sẵn |

Split lấy từ `attrs["split"]` nếu ảnh có (suy từ đường dẫn trong archive:
`train/`, `val/`, `test/`), còn không thì chia theo tỷ lệ người tạo version
khai. Không phải bộ nào cũng có split trong đường dẫn — MonkeyDoc v2 không có.

---

## E · Vòng đời và vận hành

### E1. Thùng rác → xoá hẳn

`POST /v1/datasets/{id}/trash` · `POST .../restore` · `POST .../purge`

```
trash  (deleted_at, còn khôi phục được) → restore
   hoặc → purge → xoá project Label Studio → xoá registry
                 → đếm lại tham chiếu → xoá blob CAS mồ côi
```

`DELETE /v1/datasets/{id}` là đường xoá hẳn ngay lập tức dành cho owner/admin;
không đi qua thời gian chờ của Trash. Cả `purge` và `DELETE` đều dùng chung
luồng sau:

1. Liệt kê mọi project Label Studio đã ánh xạ với dataset và xoá từng project.
   `404` được coi là đã xoá để retry an toàn. Nếu còn project nào xoá lỗi, API
   trả `502` và giữ nguyên dataset trong Hub để có thể gọi lại.
2. Ghi audit rồi xoá registry/PostgreSQL và trạng thái Iceberg của dataset.
3. Đếm lại tham chiếu và chỉ dọn blob CAS đã thực sự mồ côi.

Đưa dataset vào `Trash` chưa xoá project Label Studio vì dataset vẫn còn khả
năng `restore`. Chỉ khi hard-delete hoặc purge thành công thì project mới bị
xóa. Cơ chế này chỉ áp dụng cho project có hàng ánh xạ trong bảng
`labelstudio_projects`; project tạo tay ngoài Dataset Hub không được coi là
thuộc dataset.

| | |
|---|---|
| Grace | `BLOB_GRACE_HOURS = 24 * 7` khi quét toàn kho; `--grace-hours N` ghi đè cho riêng lần chạy |
| Loại trừ | blob còn nằm trong một Iceberg snapshot thì không xoá |

### E2. Xác thực và phân quyền

Header `X-API-Key`. `storage_api/auth.py` · `deps.py`

Hai việc tách rời có chủ đích: **là ai** (middleware, dùng chung mọi route) và
**được đụng gì** (từng route tự quyết).

| | |
|---|---|
| Vai trò | owner · editor · viewer — editor làm mọi thứ trừ xoá dataset và quản thành viên |
| NiFi | phải dùng key **admin**, không phải key người dùng |
| Người tạo | server ghi đè `created_by` từ API key — client không tự khai mình là ai |

### E3. Lifecycle S3

`make apply-lifecycle LIFECYCLE_ARGS=--apply`

| rule | prefix | hạn |
|---|---|---|
| `dataset-hub-landing-expiry` | `raw/landing/` | 30 ngày |
| `dataset-hub-quarantine-expiry` | `raw/quarantine/` | 7 ngày |
| `dataset-hub-abort-incomplete-multipart` | `raw/` | 7 ngày |

Bucket dùng chung với Gitea backup và Loki.
`PutBucketLifecycleConfiguration` ghi đè **toàn bộ** danh sách rule, nên script
luôn GET trước rồi merge — chỉ thay rule có ID bắt đầu bằng `dataset-hub-`.

Rule thứ ba dọn multipart dở dang: loại rác này không hiện trong
`ListObjects` nên không ai thấy để dọn tay, mà vẫn tính tiền lưu trữ.

---

## F · Giao diện

Bảy trang, tám tab trong trang chi tiết dataset. Mỗi tab ánh xạ tới một nhóm
chức năng ở trên.

| tab | làm gì | luồng |
|---|---|---|
| Nguồn | duyệt file trước khi kéo, theo dõi tiến độ | A2 · A3 |
| Xem | duyệt ảnh, lọc theo thuộc tính | A |
| Nhãn & lịch sử | xem nhãn trong archive, chọn **Sử dụng/Bỏ qua**, chuỗi supersede | B |
| Gán nhãn | project Label Studio | B3 |
| Version | chốt, so sánh, khôi phục, tải về | D |
| Thành viên | owner / editor / viewer | E2 |
| Hoạt động | nhật ký thao tác | E |
| Thông tin | metadata, card, license | — |

Hiển thị tiến độ ở tab **Nguồn**:

- pha tải: `Đang tải  47% · 32,0 GB` — đọc `bytes_downloaded`
- pha bung: `Đang bung · 852.927 ảnh` — đọc `images_unpacked`

Hai pha đọc hai con số khác nhau vì ở pha bung `bytes_downloaded` đã đứng im ở
100%; dùng nó sẽ hiện "100%" suốt nhiều giờ.

File nhỏ qua NiFi **không hiện %** — NiFi không báo `bytes_downloaded`, hiện
0% sẽ trông như hỏng trong khi nó chạy bình thường.

Tab **Nhãn & lịch sử** có badge đếm file nhãn `pending`. Sau khi archive hoàn
tất, wizard dẫn thẳng sang tab này; lựa chọn cập nhật badge ngay và thay đổi
readiness của dataset theo dữ liệu thật.

---

## Nguồn của tài liệu này

Đọc trực tiếp ngày 2026-09-02: `storage_api/routers/` (10 router + `__init__.py`),
`storage_api/*.py` (41 module), `frontend/src/pages/` (7 trang).

Xem thêm:

- [README.md](./README.md) — dựng stack, vận hành, cấu hình S3
- [VERSIONING.md](./VERSIONING.md) — hợp đồng dữ liệu, bố cục CAS
- [docs/checklist_data_governance.md](./docs/checklist_data_governance.md) — đối chiếu quản trị dữ liệu
