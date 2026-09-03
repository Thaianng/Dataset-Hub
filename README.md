# Dataset Hub storage slice

Stack lưu trữ ảnh theo [VERSIONING.md](./VERSIONING.md): landing → CAS → bảng
nội dung/alias → dataset version. Object store là **Viettel Cloud S3**
(`os-north-1.viettelcloud.vn`, bucket `vtsai-datalake`) — S3 thật, không phải
mô phỏng dev. Mọi lời gọi từ code là S3 API chuẩn nên đổi sang provider khác là
đổi cấu hình, không đổi dòng code nào — xem "Đổi sang S3 khác" bên dưới.

[FLOWS.md](./FLOWS.md) liệt kê đầy đủ các luồng đang chạy — bốn đường ingest,
bốn đường nhãn, version, vòng đời — và ánh xạ chúng sang tab giao diện.

- Apache NiFi điều phối ingest từ nhiều nguồn, quản lý retry và backpressure.
- Viettel Cloud S3 giữ byte qua S3 API — một bucket dùng chung với hệ khác
  trong tổ chức, tách bằng prefix `dataset-hub/` (xem "Bố cục object store").
- PostgreSQL giữ nội dung, lần nộp, sổ lô và header của version.
- Storage API hash, probe, khử trùng, copy vào CAS và trả lời truy vấn.
- Giao diện web React duyệt bộ dữ liệu, ảnh, nhãn và phiên bản — tab **Viewer**
  ở màn chi tiết gọi thẳng `/v1/assets/search`, không cache riêng.
- Label Studio là nơi gán nhãn; **Keycloak chỉ làm OIDC cho Label Studio**, nó
  KHÔNG xác thực cho Dataset Hub. Danh tính của Dataset Hub là `X-API-Key` —
  `storage_api/` không có một dòng OIDC/JWT nào.

NiFi chạy từ image chính thức `apache/nifi:2.10.0`; không cần clone source code
NiFi. Chỉ cần clone khi sửa NiFi core hoặc tự viết processor/NAR riêng.

## Chạy

```bash
make up
make smoke
```

`make up` dựng stack (Postgres → Keycloak → Label Studio → Storage API → NiFi),
bootstrap user service của Label Studio và flow NiFi (đều idempotent — chạy được
cả trên cụm đang chạy). Các endpoint:

- Storage API và OpenAPI: `http://127.0.0.1:8001/docs`
- Giao diện web: `http://localhost:5173` (xem "Giao diện web")
- Label Studio: `http://127.0.0.1:8085`
- NiFi: `https://127.0.0.1:8443/nifi/` (`dataset-hub` / `dataset-hub-dev-password`)

Credential NiFi trong `compose.yaml` là của môi trường development, không dùng
cho production. **Credential Viettel Cloud S3 hardcode thẳng trong
`compose.yaml` và `Makefile`** (`S3_ACCESS_KEY_ID`/`S3_SECRET_ACCESS_KEY`,
`S3_ACCESS_KEY`/`S3_SECRET_KEY`) — đây là secret thật, có quyền ghi vào bucket
dùng chung với hệ khác trong tổ chức (Gitea backup, Loki...). Không commit hai
file này lên remote công khai hay chia sẻ ngoài team. Đổi key: sửa trực tiếp ở
hai chỗ đó, không có biến môi trường hay `.env` trung gian nào nữa.

**Một access key duy nhất, chỉ thao tác được trên `vtsai-datalake`.** Khác với
thiết kế MinIO trước đây (root riêng, IAM user riêng chỉ có quyền đọc/ghi
object), key Viettel Cloud ở đây được whitelist theo đúng tên bucket
`vtsai-datalake` — không phải theo owner. Đã kiểm chứng: `create_bucket` với
tên khác đi qua được (hành động được phép rộng), nhưng mọi thao tác sau đó trên
bucket mới đó — kể cả `head_bucket`, đọc ACL, `delete_bucket` — đều bị từ chối,
kể cả bởi đúng key vừa tạo ra nó. Không có API tạo IAM user phạm vi hẹp hơn hay
whitelist thêm bucket khác. Storage API và NiFi dùng chung key này, và **không
bao giờ được gọi `create_bucket`/`delete_bucket`** trong code — chỉ HEAD/PUT/GET
trên `vtsai-datalake` mới hoạt động.

## Vòng đời một tấm ảnh

```
T0  client/NiFi PUT byte vào  dataset-hub/raw/landing/dt=…/src=…/<uuid>.<ext>
T1  gọi POST /v1/ingest/commit kèm danh sách landing key
T2  server đọc byte một lần: SHA-256 + probe (mime, kích thước, channels,
    pHash, EXIF). Ảnh hỏng đi vào quarantine, không im lặng biến mất
T3  khử trùng trong lô rồi khử trùng với lake bằng probe index, CopyObject
    server-side sang dataset-hub/blobs/img/sha256/ab/cd/<hex>, ghi một
    transaction:
      blobs          một dòng cho mỗi BYTE mới (mọi loại nội dung)
      images         thuộc tính chỉ ảnh mới có: width/height/channels/pHash/EXIF
      image_aliases  một dòng cho mỗi LẦN NỘP
      ingest_batches sổ lô: scanned / new / dup_in_batch / dup_in_lake / corrupt
T4  landing hết hạn sau 30 ngày (Lifecycle Rule); bản vĩnh viễn nằm trong CAS
```

`blobs` tách khỏi `images` vì nhãn nguyên bản, video, tài liệu đi qua đúng
sáu bước trên — **chỉ khác bước probe**. Gộp chung thì `width`/`height`/`phash64`
phải cho nullable, tức mất lưới an toàn đang bắt lỗi probe. Mỗi loại nội dung
mới là một bảng mở rộng, không phải vài cột rỗng.

Hai hệ quả đáng nhớ:

**SHA-256 do server tính từ byte thật.** Client không khai hash, không cần hash.
Đây là điều kiện để "đường dẫn chính là checksum" còn đúng — verify một object
là hash lại nó.

**Nộp lại cùng một tấm ảnh tốn thêm 0 byte.** Bảng `images` không thêm dòng, chỉ
`image_aliases` thêm một dòng. Vết truy xuất đầy đủ mà không nhân đôi storage.

## Bố cục object store

`vtsai-datalake` **không phải bucket riêng của Dataset Hub** — nó có prefix của
hệ khác trong tổ chức (`backups/` sao lưu Gitea, `coder-backup/`, `loki/`). Ba
vùng logic trước đây là ba bucket tách biệt (MinIO) giờ là ba prefix dưới
`dataset-hub/` để không đụng dữ liệu hệ khác:

```
dataset-hub/raw/landing/dt=2026-08-17/src=cam01/<uuid>.jpg   30 ngày rồi bị xoá
                quarantine/<batch_id>/<landing_key>          giữ để điều tra
dataset-hub/blobs/img/sha256/ab/cd/<hex>                     ảnh — bất biến
dataset-hub/blobs/ann/sha256/ab/cd/<hex>                     nhãn — cùng luật
dataset-hub/curated/warehouse/<dataset>/<version>/manifest.json
dataset-hub/curated/iceberg/dataset_hub/members/              bảng Iceberg —
                                                   member của MỌI version,
                                                   phân vùng theo
                                                   (dataset_name, dataset_version)
```

Segment sau `blobs/` là `blobs.kind` trong PostgreSQL (`image` → `img/`,
`annotation` → `ann/`) — bảng ánh xạ nằm ở `CAS_SEGMENTS` trong
`storage_api/s3.py`. Chỉ dùng để **sinh** key lúc ghi lần đầu; mọi lần đọc lấy
`blobs.s3_key` đã lưu chứ không tính lại từ hash.

`ab/cd` là fan-out hai cấp: 65.536 thư mục, ~150 file mỗi thư mục ở 10M ảnh.
Đổi `S3_KEY_PREFIX=""` nếu sau này có bucket riêng — code không đổi, chỉ mất
phần fan-out theo prefix mà cũng không cần nữa. Xem `storage_api/s3.py`.

**⚠️ `PutBucketLifecycleConfiguration` ghi đè toàn bộ danh sách rule của
bucket, không phải thêm-vào.** Không bao giờ gọi thẳng trên bucket dùng chung —
dùng `make apply-lifecycle` (GET rule hiện có → giữ nguyên rule không phải của
mình → chỉ thay/thêm rule `dataset-hub-landing-expiry` → PUT lại). Xem
`infra/viettel/apply_lifecycle.py`. Không chạy tự động trong `make up`.

## Luồng ingest bằng NiFi

`make bootstrap-nifi` tạo flow `Dataset Hub Ingestion`:

- `Pull Sources`: nhịp `GenerateFlowFile` 30 giây → `POST /v1/ingest/sources/claim`
  → `SplitJson` → `EvaluateJsonPath` → kiểm dataset còn tồn tại → `InvokeHTTP GET`
  theo `fetch_url`. Một group cho **mọi** `kind` (`s3`/`http`/`huggingface*`):
  `fetch_url` trong claim response đã là URL tải sẵn sàng dùng, nên một
  `InvokeHTTP` duy nhất đủ cho tất cả — không có nhánh HTTP riêng;
- `Landing to Object Store`: bung archive (zip/tar/gz, đệ quy) → dựng landing key
  → `PutS3Object` → thay content bằng một item JSON → `MergeContent` gom tối đa
  128 item (bin theo `dataset.id|source.system`, tuổi bin tối đa 10 giây) → bọc
  envelope → `POST /v1/ingest/commit`. Nhãn và Parquet rẽ riêng sang
  `commit-label`/`commit-parquet`, mỗi file một lần gọi;
- mọi relationship lỗi đi vào queue `quarantine`, không bị bỏ qua âm thầm.

NiFi **không** hash, **không** probe, **không** dựng CAS key — nó đưa byte vào
landing rồi báo chỗ. Đó là lý do một FlowFile chỉ mang content đúng một chặng.

⚠️ **`schedulingPeriod` phải là `0 sec`, không phải `1 sec`.** Một trigger của
`UpdateAttribute`/`EvaluateJsonPath`/`InvokeHTTP` xử lý **đúng một** FlowFile,
nên chu kỳ 1 giây khoá cứng toàn chuỗi ở ~1 item/giây — bất kể nâng
concurrency bao nhiêu. Đo thật, 40 ảnh nhỏ từ nguồn S3 cùng vùng:

| `schedulingPeriod` | concurrency | thời gian | throughput |
|---|---|---|---|
| `1 sec` | 1 | 43,2s | 0,9 item/s |
| `1 sec` | 4 | 41,2s | 1,0 item/s |
| `0 sec` | 1 | 3,1s | 13,1 item/s |
| `0 sec` | 4 | **1,5s** | **26,0 item/s** |

Hai bài học nằm trong bảng này. Thứ nhất, `0 sec` một mình đã nhanh gấp **14
lần**. Thứ hai — quan trọng hơn — **nâng concurrency khi chu kỳ còn 1 giây
trông như vô dụng** (43,2s → 41,2s, đúng bằng nhiễu): nó bị chính chu kỳ đó
che mất. Chỉ sau khi bỏ chu kỳ, concurrency mới lộ ra giá trị thật (3,1s →
1,5s). Đo một biến trong lúc một biến khác đang là nút thắt thì kết luận sẽ
sai.

`NETWORK_BOUND_CONCURRENCY = 4` chỉ áp cho ba bước **chờ mạng** — kiểm dataset,
tải byte nguồn, PUT lên S3 — và không bước nào phụ thuộc thứ tự FlowFile. Mọi
processor còn lại giữ 1. Từ 1 lên 4 chỉ được ~2× chứ không phải 4×: host dev
có 4 core thật, và các bước còn lại vẫn tuần tự.

`Poll tick` giữ `30 sec` — nó là nhịp đi hỏi việc, không phải bước xử lý. Đây
là độ trễ cố định lớn nhất còn lại: một nguồn vừa đăng ký chờ trung bình 15
giây mới được nhận. Hạ xuống nếu cần phản hồi nhanh hơn, đổi lại là poll
Storage API dày hơn.

**Không có nhánh folder cục bộ.** NiFi chạy trong container nên chỉ đọc được
thư mục của chính container đó; đưa file của người dùng vào đấy cần một tiến
trình bridge `docker cp` chạy trên máy họ — mà tiến trình đó đã đụng được vào
file rồi, gọi thẳng `scripts/upload_images.py` là xong. Nhánh này từng tồn tại
và đã bị gỡ; `make bootstrap-nifi` tự xoá nó khỏi cụm đã bootstrap trước đó.

**Mọi item nguồn đều kết thúc ở một trạng thái, không có đường rơi im lặng.**
Ba lớp, từ chính xác nhất tới tổng quát nhất:

1. **Lỗi có nguyên nhân rõ được báo ngay kèm lý do thật.** `Fetch source
   object` nối cả `No Retry` (4xx) lẫn `Retry` (5xx đã cạn retry) vào
   quarantine kèm status code (`fetch_failed_http_404`); `Check dataset still
   exists` phân biệt `dataset_deleted` (404 — đã xoá thật) với
   `dataset_check_failed_http_5xx` (chỉ là không kiểm được); nhánh landing
   hỏng trước bước gộp lô báo `landing_pipeline_failed`.
2. **Retry có trần, không có vòng lặp vô hạn.** Mọi `InvokeHTTP` dùng retry
   cấp processor của NiFi (`retriedRelationships` + `retryCount=3`) thay vì
   self-loop connection. Self-loop không có trần: lỗi vĩnh viễn thì FlowFile
   quay vòng mãi mà vẫn không báo được gì cho `ingest_sources`.
3. **Lưới an toàn ở Storage API.** Item được giao lại quá `MAX_CLAIMS_PER_ITEM`
   lần mà chưa lần nào báo kết quả sẽ tự bị quarantine
   (`abandoned_after_N_claims`) — xem `storage_api/db/ingest_sources.py`. Lớp
   này phủ cả những đường rơi chưa biết, kể cả lỗi sau bước `MergeContent`
   (nơi attribute của từng item đã biến mất nên NiFi không báo riêng được).

Không có ba lớp này, một link chết khiến nguồn kẹt `status='ready'` vĩnh viễn
và bị kéo lại mỗi 5 phút.

⚠️ **`Use Chunked Encoding` phải `false` trên `PutS3Object`.** AWS SDK v2
(Java, dùng trong NiFi) mặc định PUT bằng aws-chunked streaming signature;
Viettel Cloud trả `400` rỗng với kiểu PUT đó. Cùng lý do phía Python
(`storage_api/s3.py`) phải tắt `payload_signing_enabled` và đặt
`request_checksum_calculation`/`response_checksum_validation` thành
`"when_required"` — provider S3-compatible không phải AWS thường không hỗ trợ
đầy đủ các phần mở rộng ký/checksum mới nhất của AWS SDK.

### Duyệt file trước khi kéo

Đăng ký nguồn với `auto_start: false` thì nguồn dừng ở `status='pending'`:
danh sách file đã ghi đủ vào `ingest_source_items` nhưng `claim_source_items()`
chưa giao việc nào cho NiFi. Wizard `/datasets/new` dùng đường này — sau khi
dán link, bước **"Duyệt file"** hiện danh sách để bỏ bớt, rồi mới bấm bắt đầu.

```
POST   /v1/datasets/{id}/sources              auto_start:false -> status='pending'
GET    /v1/datasets/{id}/sources/{sid}/items  ?only=&limit=&offset=
PATCH  /v1/datasets/{id}/sources/{sid}/items  {excluded, item_indexes | match_glob}
POST   /v1/datasets/{id}/sources/{sid}/start  -> status='ready', NiFi nhận việc
DELETE /v1/datasets/{id}/sources/{sid}        bỏ hẳn nguồn chưa chạy
```

`DELETE` khác `/cancel`: nguồn `'pending'` chưa kéo byte nào — không alias,
không object trên S3, không flowfile đang bay — nên xoá hẳn dòng thay vì để
lại một dòng `'failed'` trông như đã có chuyện gì hỏng. Nguồn ĐÃ chạy chỉ
dừng được bằng `/cancel`, và dòng `'failed'` ở đó là dấu vết cố ý giữ.

**Nhãn thừa hưởng chính sách duyệt của ảnh.** Pha 2 của nguồn Hugging Face tự
đăng ký một nguồn NHÃN sau khi nguồn ảnh kéo xong. Nguồn con đó đọc
`ingest_sources.needs_review` của nguồn cha: bộ nào người dùng đã ngồi duyệt
từng file ảnh thì nhãn cũng dừng ở `'pending'` chờ duyệt, còn nguồn chạy không
người (CLI, smoke, `auto_start` mặc định) thì nhãn vẫn tự về như trước. Không
thừa hưởng thì mâu thuẫn: `commit-label` đoán task/format từ *tên file* rồi
commit thẳng, nên đoán sai là bộ nhãn sai đã nằm trong dataset của người vừa
bỏ công duyệt từng tấm ảnh.

**Nguồn chờ duyệt phải nhìn thấy được.** Tab **Nguồn** ở màn chi tiết mang huy
hiệu đếm số nguồn `'pending'`. Đây là thứ duy nhất báo "có dữ liệu đang nằm im
chờ bạn" — nguồn `pending` không tự kéo, nên nếu không hiện ở đâu cả thì một bộ
vừa dán link xong trông y hệt một bộ rỗng. Cần nhất cho nguồn nhãn pha 2, vốn
sinh ra rất lâu sau khi người dùng đã rời wizard.

**Không phải quét lại nguồn.** `expand_source()` đã liệt kê đồng bộ ngay lúc
đăng ký (S3 list, HF tree API, crawl autoindex) và ghi thẳng vào DB, nên màn
duyệt chỉ đọc PostgreSQL — mở lại bao nhiêu lần cũng rẻ. `GET .../items` cũng
dùng được SAU khi nguồn chạy xong (`?only=quarantined`) để xem file nào hỏng
vì lý do gì; trước đây `ingest_source_items` không có route đọc nào.

`match_glob` (`*.txt`, `train/*`) áp server-side vì một nguồn có thể tới 100k
item — lọc phía client chỉ áp được cho trang đang hiển thị. Glob được escape
trước khi thành `LIKE`: `train_*` chỉ khớp `train_00001.jpg` chứ không nuốt cả
`train/a.jpg`.

**NiFi không đổi một dòng nào.** Flow chỉ hỏi `claim`, nên "bỏ file này" và
"chưa được phép bắt đầu" đều chỉ là hai điều kiện thêm vào `WHERE` của
`claim_source_items()`. Không cần chạy lại `make bootstrap-nifi`.

**Ghi sổ tiến độ là cộng dồn, không đếm lại.** `_bump_source_progress()` cộng
đúng số item vừa đổi trạng thái vào `n_fetched`/`n_quarantined`. Đường cũ đếm
lại toàn bộ item của nguồn sau MỖI item hoàn tất — O(n²). Đo thật trên
PostgreSQL, báo kết quả cho toàn bộ item của một nguồn:

| n item | đếm lại (cũ) | cộng dồn (mới) |
|---|---|---|
| 500 | 0,81s — 1,63 ms/item | 0,65s — 1,30 ms/item |
| 2000 | 3,58s — 1,79 ms/item | 2,18s — 1,09 ms/item |
| 8000 | **31,8s — 3,97 ms/item** | **9,0s — 1,12 ms/item** |

Điều đáng nhìn không phải con số tổng mà là cột bên phải: giá mỗi item ở đường
cũ tăng theo n, ở đường mới thì không. `_recompute_source_progress()` vẫn còn
nhưng chỉ `cancel_source()` gọi — nó xoá thẳng dòng nên bộ đếm không còn tin
được, và nó chạy một lần cho mỗi lần huỷ chứ không phải mỗi item.

Delta PHẢI lấy từ kết quả thật của câu UPDATE, không phải giả định `+1`: mọi
đường ghi đều có guard nên NiFi gọi lại không đổi gì, và
`mark_source_item_landed()` còn XOÁ một quarantine cũ — trường hợp đó là
`(+1, −1)`. Lý do phổ biến nhất (`error_msg`) chỉ tính đúng một lần trong đời
một nguồn, lúc nó vừa rơi vào `'failed'`; trước đây `GROUP BY` đó chạy lại sau
mỗi item.

**`cancelled_at` phân biệt "người huỷ" với "chạy xong mà không được gì".** Cả
hai đọng lại ở `status='failed'` nên không có cột này thì không tách được, và
cả hai đều cần hành vi riêng: nguồn bị huỷ chỉ còn dòng đã resolved nên phép
so "đã xong chưa" sẽ lật nó thành `'done'` ở lần báo muộn tiếp theo; nhưng nếu
chặn bằng cách giữ nguyên MỌI `'failed'` thì kẹt một đường phục hồi thật — một
`.zip` mà NiFi báo quarantine (file rác trong archive) trước rồi báo landed
(ảnh thật) sau, cùng `item_index` vì NiFi giữ nguyên index gốc cho mọi thứ
tách ra, sẽ kẹt `'failed'` vĩnh viễn dù nguồn có ảnh hợp lệ. Đã tái tạo được
cả hai chiều.

Hai chỗ dễ sai, đã chốt bằng test (`tests/test_ingest_source_review.py`):

1. **Mẫu số của "nguồn xong chưa"** phải là số item còn lại, không phải
   `n_items` đọc lúc tạo. Bỏ 300/1000 file mà vẫn so với 1000 thì
   `landed + quarantined` không bao giờ chạm mẫu số, nguồn kẹt `'ready'` vĩnh
   viễn và NiFi poll lại mỗi 30 giây mãi mãi. `_recompute_source_progress()`
   đếm lại và ghi luôn `n_items = tổng item chưa bị bỏ`.
2. **`'pending'` và `'failed'` được giữ nguyên vô điều kiện** trong cùng hàm
   đó. `'pending'` chưa có item nào landed nên `landed = 0` sẽ bị đọc thành
   `'failed'`; còn sau `cancel_source()` chỉ còn lại dòng đã resolved nên
   `landed >= total` sẽ lật ngược một nguồn bị huỷ thành `'done'`.

Sửa lựa chọn chỉ được phép khi nguồn còn `'pending'`, và điều kiện đó nằm
trong chính câu `UPDATE` chứ không chỉ ở router: sau khi start, item có thể đã
nằm trong flowfile đang bay: "bỏ" nó lúc đó là lời hứa không giữ được. Dừng
một nguồn đang chạy vẫn là việc của `/cancel`.

`auto_start` mặc định `true`, nên CLI, smoke test và pha 2 (tự đăng ký nguồn
nhãn Hugging Face) giữ nguyên hành vi cũ — chúng không có ai ngồi bấm nút.

**Một archive là một dataset.** Với `.zip`, `.tar`, `.tar.gz`, `.tgz`,
`.tar.zst` hoặc `.tzst`, bước duyệt chỉ cho bắt đầu khi đang chọn đúng một
archive và không trộn thêm file khác. Archive luôn đi qua worker unpack của
Storage API, không phụ thuộc ngưỡng 5 GB. Ảnh được giữ nguyên đường dẫn bên
trong archive; nhãn nhận diện được tạo với `review_status='pending'`.

Sau khi unpack, tab **Nhãn & lịch sử** hiển thị nội dung và hai quyết định:
**Sử dụng** chuyển nhãn thành `accepted`; **Bỏ qua** chuyển thành `rejected`.
Chỉ nhãn `accepted` được tính vào coverage/readiness và được đóng vào version.
Artifact bị bỏ qua vẫn được giữ để truy vết và có thể chọn sử dụng lại.

`Pull Sources` và `Landing to Object Store` được start tự động và không cần cấu
hình tay: `dataset.id`/`source.system` tới từ response claim theo từng item chứ
không phải config tĩnh, còn byte tải bằng presigned URL do Storage API sinh nên
NiFi không giữ credential của nguồn. Đăng ký nguồn bằng
`POST /v1/datasets/{id}/sources` (hoặc dán link ở wizard `/datasets/new`) là đủ.

**Kéo xong KHÔNG tự tạo version.** Trước đây, khi mọi nguồn của một bộ resolve
xong thì hệ thống tự đóng băng `v1` để người dán link rồi rời trang không phải
quay lại bấm. Đường đó đã bỏ: nó gọi thẳng `freeze_version` nên không giữ
dataset-version lock, không chốt draft Label Studio và không chờ prelabel dừng —
tức là bỏ qua đúng ba hàng rào mà `POST /v1/versions` dựng lên. Giờ mọi version
đều do người bấm **"Đồng bộ và đóng băng"** (tab Phiên bản) hoặc gọi
`POST /v1/versions`, và luôn đi qua checkpoint đầy đủ. Bộ vừa ingest xong sẽ ở
trạng thái chưa có snapshot nào cho tới lúc đó — đúng như tab Phiên bản hiển thị.

Dataset development dùng cho ví dụ CLI bên dưới có ID
`00000000-0000-4000-8000-000000000001`, tạo bằng `make register-local-dataset`.

## Đường ingest thứ hai: file rất lớn

`expand_source()` biết kích thước từng file ngay lúc liệt kê, nên đó là chỗ rẽ
nhánh — không cần đo gì thêm:

```
                    ┌── size < 5 GB ──→ NiFi  (claim_source_items)
ingest_source_items ┤
                    └── size ≥ 5 GB ──→ large_file_worker  (claim_large_file_items)
```

Hai câu `WHERE` là phủ định chính xác của nhau (`< %s` và `>= %s` trên cùng
`coalesce(size_bytes, 0)`) — chồng nghĩa là cả hai cùng tải một file, hở nghĩa
là item nằm im không ai nhận. `coalesce(…, 0)` cho item không biết kích thước
về NiFi: không biết thì không được đoán là lớn.

**5 GB không phải con số tuỳ ý** — đó đúng là giới hạn PUT một lần của S3, tức
ranh giới mà "tải rồi đẩy nguyên khối" ngừng khả thi về mặt giao thức.

**Vì sao phải tách chứ không nới NiFi.** Mô hình FlowFile là "một processor
nhận TRỌN một FlowFile rồi mới bàn giao", nên byte phải nằm đủ trên đĩa trước
khi bước sau chạy. Đo thật trên cụm dev: một file 89 GB nằm nguyên trong
`content_repository`, `bytesRead/bytesWritten = 0`, chưa một byte nào lên S3 —
rồi bung archive lại cộng thêm phần giải nén lên trên. NiFi không có chỗ để
streaming xuyên bước; muốn vậy phải tự viết processor (NAR).

Điều này NGƯỢC với nguyên tắc "bắt byte đi qua API thì API thành nút thắt", và
ngược có chủ đích: nguyên tắc đó viết cho 100k ảnh nhỏ, nơi mỗi request là một
lần API xếp hàng. Một file 89 GB là MỘT luồng nền — nó không cạnh tranh
request với ai, mà lại là chỗ duy nhất streaming được.

**Tải song song theo dải byte.** Đo trên CDN ModelScope, cùng file cùng máy:

| | thông lượng | ETA 95,6 GB |
|---|---|---|
| 1 luồng | 1,8 MB/s | 13,9 giờ |
| 4 luồng Range | **5,0 MB/s** | **5,1 giờ** |

CDN cho burst vài GB rồi bóp **mỗi kết nối** xuống ~2 MB/s; giới hạn là
per-connection chứ không phải per-IP, nên chia dải là cách duy nhất đi nhanh
hơn. Nguồn không hỗ trợ Range rơi về một luồng tuần tự — vẫn streaming vào S3,
chỉ mất phần song song.

**Không chạm đĩa.** Mỗi dải tải xong được đẩy ngay thành một phần multipart
rồi giải phóng, nên bộ nhớ đỉnh là `workers × part_size` (mặc định 4 × 64 MiB
= 256 MiB), độc lập với kích thước file. Thất bại thì `abort_multipart` bắt
buộc phải chạy: phần đã upload vẫn tính tiền lưu trữ nhưng không hiện ra trong
danh sách object nên không ai thấy để dọn tay.

**Nhịp tim.** `record_large_file_progress()` ghi `bytes_downloaded` VÀ làm mới
`claimed_at` sau mỗi phần. Ngưỡng stale có trần 12 giờ, mà một file rất lớn
trên mạng chậm vẫn vượt được — nhịp tim khiến "đã quá hạn" có nghĩa là "thật
sự không còn tiến triển", chứ không phải "chưa xong".

**Bung archive không giải nén ra đĩa** (`storage_api/archive_stream.py`). ZIP
được đọc bằng ranged GET; TAR/TAR.GZ/TAR.ZST được đọc tuần tự. Một
dòng byte duy nhất chảy qua ba tầng, không tầng nào giữ quá một buffer nhỏ:

```
S3 ranged GET ──> giải nén zstd ──> đọc tar tuần tự ──> land + commit
(8 MiB/lần)       (streaming)       (từng entry)        (lô 128)
```

Bộ nhớ đỉnh là (buffer đọc + entry lớn nhất), không phải kích thước archive.
Khác nhánh `UnpackContent` của NiFi, vốn vật chất hoá TOÀN BỘ entry thành
FlowFile trước khi bước sau chạy.

`mode='r|'` là bắt buộc — dạng có `|` là chế độ stream, không bao giờ seek;
dạng không `|` sẽ cố nhảy tới cuối file đọc mục lục và thất bại ngay trên một
dòng không seek được. Cùng lý do đó, tar là định dạng tuần tự nên **không thể**
xử lý song song nhiều entry; song song chỉ nằm ở tầng land+commit, đúng chỗ mà
`parquet_split.py` cũng đặt nó.

Split gốc (`train/`, `val/`, `test/`) khôi phục từ đường dẫn bên trong archive
qua `detect_split_from_path()` — mất nó thì `freeze_version()` phải random-hash
và bộ dữ liệu mất đúng cấu trúc tác giả đã chia.

⚠️ **Landing key của mỗi entry phải TẤT ĐỊNH, không được `uuid4()`.** `batch_id`
ổn định là chưa đủ: `run_batch()::_replay_if_successful()` so cả *danh sách
item* của batch đã commit với danh sách gửi lên, mà `landing_key` nằm trong
item. Token ngẫu nhiên khiến lần bung thứ hai gửi key khác và nổ
`ConflictError` thay vì phát lại kết quả cũ — đã gặp thật trong test đầu-cuối.
Vì cùng lý do, ngày trong landing key lấy từ `dt=` của chính archive chứ không
phải `now()`, nếu không bung lại vào hôm sau lại sinh key khác.

## Luồng upload trực tiếp

Đường recovery khi không muốn qua NiFi:

Dataset phải được đăng ký trước khi upload. Lệnh này idempotent: chạy lại với
cùng ID và identity fields sẽ trả registry row hiện có; nếu metadata định danh
khác, nó dừng với lỗi rõ ràng thay vì ghi đè.

```bash
python -m scripts.register_dataset \
  --dataset-id 00000000-0000-4000-8000-000000000001 \
  --slug local/development \
  --pretty-name "Local Development" \
  --owner local \
  --api-url http://127.0.0.1:8001 \
  --max-attempts 5
```

```bash
mkdir -p .state
python -m scripts.upload_images \
  --source /path/to/images \
  --dataset-id 00000000-0000-4000-8000-000000000001 \
  --source-system manual-upload \
  --checkpoint .state/images.sqlite3 \
  --api-url http://127.0.0.1:8001 \
  --batch-size 250 \
  --concurrency 32 \
  --max-attempts 5 \
  --chunk-size-mib 1
```

Uploader đọc mỗi file **một lần** và gửi thẳng lên landing. Checkpoint SQLite
ghi hai trạng thái: `landed` (byte đã lên) và `committed` (đã vào lake). Ngắt
giữa chừng rồi chạy lại thì file đã `landed` giữ nguyên landing key và chỉ cần
commit, không upload lại. Không xoá checkpoint sau khi chạy.

Kết quả có `content_hashes`, map từ relative path sang SHA-256 do server tính.
Map này là đầu vào để liên kết file nhãn với ảnh; file bị lỗi nằm trong
`failed_files` và không bị đánh dấu committed trong checkpoint.

## Lưu nhãn

Nhãn là artifact bất biến và được giữ **nguyên byte, nguyên định dạng** như user
upload: COCO JSON, YOLO TXT, Pascal VOC XML, VLM JSON/JSONL, mask PNG/TIFF,
Parquet hoặc định dạng riêng đều dùng cùng luồng. Server không convert và không
parse payload.

```bash
python -m scripts.upload_annotation \
  --file /path/to/instances.json \
  --dataset-id 00000000-0000-4000-8000-000000000001 \
  --task object-detection \
  --format coco \
  --media-type application/json \
  --source-system manual-upload \
  --created-by anhnv \
  --asset-sha256 '<sha256 ảnh 1>' \
  --asset-sha256 '<sha256 ảnh 2>' \
  --metadata '{"project":"vehicle"}' \
  --api-url http://127.0.0.1:8001 \
  --max-attempts 5 \
  --chunk-size-mib 1
```

`assets` là danh sách SHA-256 ảnh có thứ tự, khai ngoài artifact. Một file YOLO
hoặc mask thường nối với một ảnh; COCO/VLM có thể nối nhiều ảnh; artifact
text-only được phép không có asset. Server kiểm mọi ảnh active trong đúng
`dataset_id`, hash byte thật, copy vào CAS rồi ghi `annotation_sets` và
`annotation_set_assets` trong một transaction.

Relabel không sửa artifact cũ: upload file mới và truyền `--supersedes` là UUID
của set trước. Đọc một set bằng `GET /v1/annotation-sets/{id}`; tìm theo dataset,
task, format, nguồn hoặc SHA ảnh bằng `POST /v1/annotation-sets/search`. Swagger
đầy đủ ở `http://127.0.0.1:8001/docs`.

### Upload ảnh và nhãn trong một lần chạy

Manifest chỉ mô tả quan hệ; nó không chứa hoặc chuyển đổi payload nhãn. `assets`
là relative path dưới `--images`, còn `path` là relative path dưới `--labels`:

```json
{
  "annotations": [{
    "annotation_set_id": "22222222-2222-4222-8222-222222222222",
    "path": "instances.json",
    "task": "detection",
    "annotation_format": "coco",
    "media_type": "application/json",
    "assets": ["train/a.jpg", "train/b.jpg"],
    "metadata": {"project": "vehicle"},
    "supersedes": null
  }]
}
```

```bash
python -m scripts.upload_dataset \
  --images /data/images \
  --labels /data/labels \
  --manifest /data/upload-manifest.json \
  --dataset-id 00000000-0000-4000-8000-000000000001 \
  --source-system manual-upload \
  --created-by anhnv \
  --checkpoint .state/dataset.sqlite3 \
  --api-url http://127.0.0.1:8001 \
  --batch-size 250 \
  --concurrency 32 \
  --max-attempts 5 \
  --chunk-size-mib 1
```

Uploader dừng trước pha nhãn nếu có ảnh bị quarantine. Chạy lại dùng hash trong
checkpoint và kiểm annotation set đã tồn tại; byte hoặc metadata khác cùng một
`annotation_set_id` sẽ bị từ chối rõ ràng.

## Gán nhãn trên Label Studio

Label Studio chạy như một service trong `compose.yaml` (không phải instance
ngoài) và **không giữ bản sao ảnh nào**: mỗi task trỏ tới
đường dẫn cùng origin `/dh-media/<content_sha256>`; Label Studio gọi route
`GET /v1/labelstudio/media/<content_sha256>` của storage-api và chuyển tiếp
redirect 302 sang presigned URL S3 CAS sinh mới mỗi lần tải. Label Studio là
nơi làm việc; Dataset Hub vẫn là nguồn sự thật về annotation và version.

### Mở không gian gán nhãn

```bash
curl -X POST http://127.0.0.1:8001/v1/datasets/<dataset_id>/labelstudio/provision \
  -H "X-API-Key: $ADMIN_API_KEY" -H 'Content-Type: application/json' \
  -d '{"task": "object-detection", "labels": ["car", "person"]}'
```

Wizard tạo dataset trên UI tự gọi đúng endpoint này ở bước cuối, nên tạo bộ
xong là mở Label Studio đã thấy bộ đó.

Bộ được cắt thành nhiều **phần** (`LABELSTUDIO_MAX_TASKS_PER_PROJECT`, mặc định
500 ảnh/phần), mỗi phần là một project riêng bên Label Studio. Lý do: một
project vài chục nghìn task làm grid/filter chậm thấy rõ, và chia nhỏ cho phép
nhiều annotator làm song song không giẫm chân nhau.

Endpoint **idempotent theo ảnh**: chỉ ảnh chưa thuộc phần nào mới được đẩy đi
(bảng `labelstudio_project_assets`). Thêm ảnh vào bộ rồi gọi lại sẽ đổ tiếp vào
phần cuối còn chỗ trước khi mở phần mới, nên không sinh ra một dãy project 3 ảnh.

`label_config` bỏ trống thì tự sinh: lớp nhãn lấy từ `labels` khai trong body,
hoặc từ `categories` của file COCO đang active trong bộ (bộ đã qua prelabel thì
không phải gõ lại), hoặc rơi về một nhãn mặc định.

Nếu dataset đã có annotation COCO active ở trạng thái `accepted`, provision đọc
tất cả artifact phù hợp và mang annotation theo từng ảnh sang Label Studio dưới
dạng **prediction**: bbox thành `RectangleLabels`, polygon thành
`PolygonLabels`. Người gán nhãn nhìn thấy gợi ý, sửa rồi Submit; task không bị
đánh dấu hoàn thành chỉ vì có nhãn ban đầu. Tên/path ảnh trong COCO được resolve
về `content_sha256`, nên nhãn vẫn gắn đúng ảnh khi tên trùng ở thư mục khác nhau.
Reference mơ hồ, bbox sai kích thước, category thiếu hoặc segmentation dạng RLE
đều làm provision trả `422` với nguyên nhân cụ thể thay vì bỏ nhãn âm thầm.

**Chỉ task xuất được COCO mới đi qua cầu nối này**: `object-detection`,
`zero-shot-object-detection` (RectangleLabels) và `image-segmentation`
(PolygonLabels). `image-classification` bị từ chối kèm lý do — bộ chuyển đổi
COCO của Label Studio không đọc `<Choices>`, đã kiểm chứng bằng export thật:
gán nhãn xong vẫn trả `images: []`, `annotations: []`.

### Đồng bộ nhãn tại checkpoint phiên bản dataset

```
annotator bấm Submit
  -> webhook ANNOTATION_* tới POST /v1/labelstudio/webhook (chỉ ĐÁNH DẤU, ~ms)
người dùng bấm "Đồng bộ và đóng băng" ở tab Phiên bản
  -> khoá checkpoint theo dataset
  -> export COCO một lần cho từng project có thay đổi
  -> commit annotation revision -> freeze snapshot ảnh + split + nhãn
```

Webhook handler cố tình chỉ ghi một cột rồi trả về: webhook của Label Studio
chạy **đồng bộ ngay trong request lưu annotation** (không có Redis trong compose
này), nên mọi việc nặng ở đó là thời gian annotator ngồi chờ nút Submit.

Webhook không tự tạo annotation revision và không có nút đồng bộ riêng từng
project. Vì vậy nhiều lần Submit trong một đợt gán nhãn chỉ làm project ở trạng
thái **có thay đổi chưa chốt**; version chỉ tăng tại checkpoint do người dùng
chủ động tạo.

Mỗi phần dùng `original_name = labelstudio-project-<id>.json` cố định, nên
`commit_annotation()` tự suy ra `supersedes` trỏ về lần chốt trước **của chính
phần đó**. Bộ cắt thành 5 phần thì có 5 chuỗi `v1 → v2 → v3` chạy song song,
không phải một dãy version chung. Trong một checkpoint, chỉ các phần có thay
đổi mới tăng revision; dataset version mới ghim tổ hợp revision của tất cả các
phần thành một snapshot duy nhất. Tập ảnh của các phần rời nhau nên chúng không
tranh chấp.

Prelabel chỉ tạo annotation revision ở Live và không tự freeze dataset. Nếu một
prelabel run còn hoạt động, API tạo phiên bản trả 409 để tránh snapshot giữa
chừng. Hai checkpoint đồng thời trên cùng dataset cũng bị chặn bằng advisory
lock để không thể chốt trùng revision.

### Chi tiết đã kiểm chứng, đáng biết trước

- Export dùng `download_all_tasks=false` — chỉ task đã có người đụng vào. Với
  `true`, ảnh chưa gán nhãn lọt vào `images` với `width`/`height` = `null`, và
  annotation set khai cả nghìn ảnh "có nhãn" mà thực ra rỗng.
- Xoá box vẫn lan về Hub: annotator xoá hết box rồi Submit để lại annotation
  `result: []`, ảnh đó **vẫn** nằm trong export nên merge COCO thấy nó ở file
  mới và bỏ nhãn cũ đi.
- URL webhook phải có hostname **có dấu chấm** — trường `url` của Webhook là
  Django URLField và URLValidator từ chối hostname không TLD. `compose.yaml` vì
  vậy đặt network alias `storage-api.internal` cho service storage-api.
- Tiêu đề project bị giới hạn 50 ký tự; slug dài bị cắt, phần " · phần N" luôn
  được giữ.
- **`Task.data.image` dùng đường dẫn cùng origin của Label Studio**:
  `/dh-media/<content_sha256>`. Frontend gán giá trị đó thẳng vào `img.src`,
  nên trình duyệt tự dùng đúng hostname/protocol hiện tại dù deployment đổi IP
  hoặc reverse proxy. Chỉ cần **một** cổng mở ra mạng: route `/dh-media/...`
  (`label_studio/core/dataset_hub.py`) gọi ngược vào storage-api qua tên service
  nội bộ rồi chuyển tiếp redirect sang presigned S3 — byte ảnh đi thẳng từ S3 về
  máy annotator, không chảy qua Django.

### Cho annotator ngồi máy khác

Cổng 8085 (Label Studio) đã bind `0.0.0.0` — đó là cổng **duy nhất** cần mở;
cổng 8001 của storage-api giữ nguyên `127.0.0.1`. Đặt trong `.env`:

```bash
LABELSTUDIO_PUBLIC_URL=http://<ip-máy-chủ>:8085
```

Giá trị này chỉ dùng cho link "Mở gán nhãn" trong UI Dataset Hub. URL ảnh trong
task là đường dẫn cùng origin, vì vậy đổi IP/proxy hoặc deploy lại **không cần
xóa dataset, project hay task**.

**Qua reverse proxy HTTPS** (deployment hiện tại đi qua
`https://p8085-….apps.uavx.vts-ai.space`): điền URL HTTPS của proxy để nút mở
Label Studio dẫn đúng nơi. Route `/dh-media/...` vẫn tự dùng origin HTTPS hiện
tại và redirect sang presigned S3 (`https://`); S3 cũng trả
`Access-Control-Allow-Origin` cho cả `Origin: null` (giá trị trình duyệt gửi
sau redirect cross-origin), nên thumbnail trong Data Manager — vốn đặt
`crossOrigin="anonymous"` — cũng tải được.

**Cảnh báo**: `AUTO_LOGIN_ENABLED=true` nghĩa là không có màn hình đăng nhập —
ai vào được cổng 8085 là có toàn quyền. Chỉ dùng trong mạng nội bộ tin cậy,
không phơi ra Internet.

## Tải dataset về máy

Kéo ảnh + nhãn gốc của một dataset xuống thư mục local. Bỏ `--dataset-version`
để lấy dữ liệu sống hiện tại; truyền vào để lấy đúng snapshot đã đóng băng:

```bash
python -m scripts.download_dataset \
  --dataset-id 00000000-0000-4000-8000-000000000001 \
  --output /data/export \
  --dataset-version v1 \
  --api-url http://127.0.0.1:8001 \
  --api-key <api-key> \
  --concurrency 16 \
  --max-attempts 5
```

Downloader chỉ đi qua `/v1/assets/search` và `/v1/annotation-sets/search` —
hai endpoint đã trả sẵn presigned URL cho từng item. Nó **không** tự tính lại
CAS key từ `content_sha256`: `blobs.s3_key` trong PostgreSQL mới là nguồn chân
lý về vị trí thật của một blob (xem `storage_api/s3.py::cas_key`). Với
`--dataset-version`, nhãn được lọc lại chỉ giữ annotation set thật sự có mặt
trong members của version đó.

## Query

`POST /v1/assets/search` — lọc theo `dataset_id`, substring tên file (GIN
trigram), `source_system`, `mime`, `attrs` (JSONB containment), `shard_prefix`
1–4 ký tự hex, phân trang bằng keyset cursor ổn định.

`GET /v1/images/{sha256}` — metadata của một nội dung kèm URL ký sẵn.
`GET /v1/stats` — số ảnh, số lần nộp, tỉ lệ khử trùng, tổng dung lượng.

## Đóng gói dataset version

```bash
curl -X POST http://127.0.0.1:8001/v1/versions \
  -H 'Content-Type: application/json' \
  -d '{"dataset_name":"vehicle_det","dataset_version":"v3.2.0",
       "dataset_id":"11111111-1111-1111-1111-111111111111",
       "created_by":"anhnv",
       "selector":{"dataset_id":"1111…","mime":"image/jpeg","min_width":640},
       "split":{"train":80,"val":10,"test":10}}'
```

Version là bất biến: đóng băng lần hai cùng tên trả 409. Split chia bằng hash
chứ không bằng random nên cùng một ảnh luôn rơi vào cùng split, và thêm ảnh mới
không xáo trộn split cũ.

Thành phần từng version **không** nằm trong PostgreSQL — 10M member × 100
version là 1 tỷ dòng rác. Bảng `dataset_versions` chỉ giữ con trỏ cùng hai hash:

| | Là gì | Dùng để |
|---|---|---|
| `manifest_sha256` | hash chuỗi member theo thứ tự `seq` | phát hiện dữ liệu bị sửa hoặc thiếu dòng |
| `content_digest` | hash của tập member, độc lập thứ tự row | danh tính ngữ nghĩa — đây là thứ log vào MLflow |

Hai hash đều KHÔNG phải hash của một file. State nằm trong bảng Iceberg
`dataset_hub.dataset_state`; mỗi version ghim một snapshot ID + tag bất biến.
`manifest_sha256` vì vậy hash chính dữ liệu member chứ không hash file.

Bảng chứa member cùng metadata alias/S3 tự đủ và phân vùng theo `dataset_id`.
Đọc state hiện tại qua catalog như sau; muốn đọc version cụ thể thì dùng
snapshot ID lưu trong `dataset_versions.members_snapshot_id`:

```sql
SELECT split, count(*)
FROM dataset_hub.dataset_state
WHERE dataset_id = '11111111-1111-1111-1111-111111111111'
GROUP BY 1;
```

## Người dùng và nguồn gốc dữ liệu

Danh tính là bảng `users` + header `X-API-Key`; không có session, không có
login thật. DB chỉ giữ `sha256(key)` — key gốc hiện ra đúng một lần lúc admin
tạo user, mất là mất hẳn. Admin đầu tiên nạp qua biến môi trường
(`BOOTSTRAP_ADMIN_DISPLAY_NAME` + `BOOTSTRAP_ADMIN_API_KEY_HASH_HEX`, xem
`storage_api/database.py::_bootstrap_admin`) chứ không qua một endpoint
`/bootstrap` mở — endpoint như thế là lỗ hổng lớn hơn thứ nó giải quyết.

Ba credential khác nhau, đừng lẫn (xem `storage_api/app.py::authenticate`):

| Header | Là ai | Dùng ở đâu |
|---|---|---|
| `X-API-Key` | một user thật trong `users` | UI, CLI, mọi route thường |
| `X-Service-Key` | tiến trình nội bộ, KHÔNG đại diện ai | NiFi: `/v1/ingest/sources/*` |
| cả hai đều được | dual-auth | `/v1/ingest/commit`, `/v1/{uploads,annotations}/presign` |
| không có | route công khai | `/health`, `/docs`, webhook + media Label Studio |

Dual-auth là chỗ CLI và NiFi gặp nhau trên cùng một route: gửi service key thì
đi đường tin cậy, gửi API key thì phải qua `require_owner` như mọi user khác.
Hai route presign TỪNG là service-only nên `make upload --api-key ...` luôn 401
ở bước xin chỗ đổ byte, trong khi `/v1/ingest/commit` ngay sau đó lại qua được —
`tests/test_api_auth_paths.py` giờ quét mọi path mà `storage_client/` gọi và bắt
đỏ nếu có cái nào rơi lại vào nhóm chỉ nhận service key.

Quyền trên từng bộ: `datasets.owner_id` (toàn quyền) + `dataset_members`
(`editor` sửa được, `viewer` chỉ đọc) + `users.is_admin` (thấy mọi bộ). Cách ly
nằm trong SQL chứ không chỉ ở route — `db/datasets.py::search_datasets` ghép
cứng điều kiện owner/member vào mệnh đề WHERE.

**Một cửa uỷ quyền duy nhất: `deps.py::require_owner()`.** Route chỉ đọc gọi
nó với `min_role="viewer"`. Không còn kiểu kiểm "bộ này có tồn tại không" —
`/v1/uploads/direct` từng dùng kiểu đó nên bất kỳ user nào cũng đổ được byte
vào vùng landing dưới `dataset_id` của người khác (byte chưa vào bộ vì
`/v1/ingest/commit` có kiểm quyền, nhưng vẫn là một đường ghi vào S3 không ai
uỷ quyền). Helper yếu hơn đã bị xoá hẳn thay vì để lại cạnh `require_owner` cho
route sau dùng nhầm, và `tests/test_dataset_authorization.py` duyệt mọi route
chạm dataset để bắt route mới quên uỷ quyền.

`require_owner` tra `datasets` bằng khoá chính và **chỉ 6 cột** cần để quyết
định quyền (`db/datasets.py::dataset_access`), KHÔNG đi qua view
`dataset_readiness`. View đó có hai CTE bị tham chiếu hai lần nên PostgreSQL
không inline được: mỗi lần đọc là một lần DISTINCT/GROUP BY trên `image_aliases`
và `annotation_sets` của **mọi** dataset — chi phí theo kích thước cả lake, chấp
nhận được cho trang danh sách nhưng không cho một hàm chạy ở mọi route đã uỷ
quyền, kể cả vòng lặp presign/commit của CLI khi nạp hàng trăm nghìn ảnh. Route
cần metadata đầy đủ gọi `describe_dataset()` sau đó.

**Ai làm gì được ghi ở hai chỗ, và không chỗ nào tin client:**

- `audit_log` — hành động quản trị/đổi quyền (`actor_id` lấy từ API key).
- `created_by` trên chính dữ liệu — annotation set, version, prelabel run,
  nguồn ingest. Route HTTP **ghi đè** field này bằng `display_name` của API key
  (`storage_api/deps.py::stamp_creator`), giá trị client gửi lên bị bỏ qua.
  Gọi bằng `X-Service-Key` thì 403: một version không có người tạo thật thì
  vết truy xuất trông như thật mà không phải.

Sáu route đóng dấu: `POST /v1/versions`, `.../versions/{v}/restore`,
`/v1/annotations/commit`, `/v1/datasets/{id}/sources`,
`/v1/datasets/{id}/prelabel/run`, `/v1/ingest/pdf-split`. Hai route
`/v1/ingest/sources/{id}/items/{n}/commit-{label,parquet}` KHÔNG đóng dấu —
chỉ NiFi gọi được, và `created_by` của chúng đã là user đã đăng ký nguồn, chép
xuống từ `ingest_sources`. `tests/test_creator_stamping.py` duyệt mọi route
nhận `created_by` và bắt lỗi nếu có route mới quên đóng dấu.

Field `created_by` vẫn nằm trong request model (client cũ gửi lên không bị
422) nhưng OpenAPI ghi rõ nó bị ghi đè, và `--created-by` của CLI giờ chỉ còn
là tương thích ngược. Danh tính duy nhất có giá trị là cái nằm sau API key.

## Giao diện web

```bash
cd frontend && npm install && npm run dev     # proxy /v1 sang 127.0.0.1:8001
```

Vite bind IPv6 nên mở bằng `http://localhost:5173`, không phải `127.0.0.1`.

| Trang | Làm gì |
|---|---|
| `/datasets` | Danh sách + lọc theo **tình trạng** (sẵn sàng train / thiếu nhãn / chờ duyệt), modality, định dạng nhãn, size, task, license |
| `/datasets/new` | Wizard 4 bước: thông tin → chọn task & định dạng nhãn → upload ảnh → upload nhãn |
| `/datasets/{dataset_id}` | Viewer, Annotations, Versions, Dataset card |

**Task quyết định định dạng nhãn.** Chọn Object Detection thì chỉ nộp được
`coco`/`yolo`/`voc-xml`, và UI nói rõ COCO là *một file chung cho cả bộ* còn
YOLO là *một file cho mỗi ảnh*. Ràng buộc nằm ở bảng `task_definitions` +
`annotation_formats` trong PostgreSQL, không phải ở UI — `POST
/v1/annotations/commit` trả 422 nếu cặp task/format sai, kể cả khi gọi thẳng API.
Xem `GET /v1/tasks`.

**Tình trạng bộ dữ liệu là bậc thang, tính từ dữ liệu thật:**

```
empty → unlabeled → partial_labels → ready
```

Không ai đặt tay được — nó là view `dataset_readiness`, tính lại mỗi lần đọc.
Thêm một ảnh chưa nhãn thì bộ đang `ready` tự rơi về `partial_labels`. Cái
người đặt tay là `status` (nháp/phát hành/ngừng dùng/khoá), tách riêng.

**Upload từ trình duyệt đi qua API**, không PUT thẳng S3: PUT cross-origin cần
CORS trên bucket, mà `vtsai-datalake` dùng chung với hệ khác và `PutBucketCors`
ghi đè toàn bộ cấu hình CORS của bucket. Đổi lại byte đi qua tiến trình API nên
đường này chỉ hợp cỡ UI — nạp hàng loạt vẫn dùng `make upload`.

## Xem ảnh trực quan

Tab **Viewer** ở màn `/datasets/{dataset_id}` duyệt ảnh theo grid kèm layout
(kích thước, tỉ lệ, định dạng). Nó gọi thẳng `POST /v1/assets/search` — cùng
endpoint dùng để lọc theo `source_system`/`mime`/`shard_prefix`/tên file — và
phân trang bằng cursor có sẵn. Chọn một version đã đóng băng thì nó đọc member
của đúng snapshot đó thay vì dữ liệu sống.

Từng có một gallery HTML tĩnh riêng ở `/viewer` (`storage_api/viewer.py`) làm
việc này trước khi có tab Viewer. Nó đã bị gỡ: trang được phục vụ như route
công khai nhưng `fetch("/v1/assets/search")` bên trong không gửi `X-API-Key`,
nên từ lúc uỷ quyền được thêm vào, mỗi lần bấm Tìm chỉ trả 401 — một trang
hỏng nằm im, không caller nào và không test nào phủ.

**Vì sao không dùng FiftyOne:** bản mã nguồn mở của FiftyOne chỉ đọc `filepath`
trên filesystem cục bộ — đọc thẳng object storage qua presigned URL là tính
năng riêng của **FiftyOne Enterprise**. Dựng nó nghĩa là thêm MongoDB + App +
một sync job tải **toàn bộ** nội dung về một cache cục bộ, tốn dung lượng bằng
đúng lake gốc và luôn trễ so với dữ liệu thật. Tab Viewer không nhân
bản gì — mỗi lần tìm là một lượt gọi `/v1/assets/search` thật, presigned URL
sinh tại chỗ (tính HMAC cục bộ, không gọi network), nên luôn thấy đúng dữ liệu
hiện tại. Đánh đổi: không có filter sâu theo khoảng kích thước, không
similarity/embedding search — nếu sau này cần curation thật (Plan.md mục 10),
đó là lúc đáng cân nhắc lại FiftyOne hoặc công cụ tương đương.

## Đổi sang S3 khác

Không có dòng code nào phải sửa — mọi thứ đọc từ env qua `storage_api/settings.py`:

```yaml
S3_INTERNAL_ENDPOINT: ""        # bỏ trống -> boto3 tự resolve theo region (AWS S3)
S3_PUBLIC_ENDPOINT: ""
S3_ADDRESSING_STYLE: virtual    # path là để cho các provider path-style (MinIO, Viettel)
S3_REGION: ...
S3_ACCESS_KEY_ID / S3_SECRET_ACCESS_KEY: credential của provider mới
S3_BUCKET: tên bucket mới
S3_KEY_PREFIX: ""               # để trống nếu có bucket riêng, không cần fan-out prefix
```

Rồi đổi `Bucket`/`Endpoint Override URL`/`Use Chunked Encoding` của processor
`Land bytes in raw bucket` trong NiFi cho khớp. Nếu provider mới cũng không
phải AWS chính chủ, kiểm tra lại `payload_signing_enabled`/checksum config
trong `storage_api/s3.py` và `Use Chunked Encoding` trong NiFi — đây là hai chỗ
provider S3-compatible hay khác AWS nhất.

## Thu gom rác

Hai script bảo trì, **dry-run mặc định**, chạy tay chứ không nằm trên đường
request. Thêm `--apply` mới xoá thật:

```bash
docker compose exec -T storage-api python - < scripts/collect_garbage.py
docker compose exec -T storage-api python - < scripts/maintain_iceberg.py
```

`collect_garbage.py` nhận thêm `--grace-hours N` để hạ grace **cho riêng lần
chạy đó** (dọn tồn đọng của môi trường test). Là cờ chứ không phải hằng số sửa
tay vì hạ grace là nới một điều kiện an toàn — nó phải là quyết định cho một
lần chạy cụ thể, không phải mặc định mới cho mọi lần sau.

| Script | Dọn gì |
|---|---|
| `collect_garbage.py` | nội dung CAS không còn ai tham chiếu (`blobs`/`images` + object trên `blobs/`), và con trỏ treo trong sổ quarantine |
| `maintain_iceberg.py` | snapshot cũ và data file mồ côi của bảng Iceberg |

`collect_garbage.py` chạy ba lượt: (1) blob hết tham chiếu — xoá dòng rồi xoá
object; (2) object dưới `blobs/` không còn dòng nào trỏ tới — dọn phần dở dang
của lượt 1; (3) sổ `ingest_quarantine` — `raw/quarantine/` hết hạn sau 7 ngày
theo lifecycle nhưng dòng sổ thì sống mãi, nên `quarantine_key` trỏ vào key đã
biến mất. Lượt 3 **không xoá dòng**, chỉ đưa cột đó về NULL: `reason`,
`original_name`, `batch_id` vẫn là vết điều tra có giá trị sau khi byte hết
hạn, và NULL vốn đã mang nghĩa "không giữ được byte".

**Quyền sống của một byte không thuộc về dataset nào, nó thuộc về số tham
chiếu.** Đó là hệ quả trực tiếp của dedup content-addressed: cùng một tấm ảnh
có thể được ba dataset của ba người alias tới, nên `delete_dataset()` xoá blob
theo dataset là phá dữ liệu của hai người kia. Nó dừng đúng ở ranh giới CAS, và
`collect_garbage.py` là phần đếm lại. Bốn nguồn tham chiếu, thiếu một cái là
mất dữ liệu đang dùng:

```
image_aliases.content_sha256           mỗi lần nộp một ảnh
annotation_sets.content_sha256         chính artifact nhãn
annotation_set_assets.content_sha256   ảnh mà một bộ nhãn trỏ tới
Iceberg dataset_state.content_sha256   member của version đã đóng băng
```

**Iceberg không có cơ chế nào làm hộ việc này.** `expire_snapshots` và
`remove_orphan_files` chỉ biết tới file của chính bảng Iceberg dưới
`curated/iceberg/`; blob trong `blobs/` được tham chiếu **bằng giá trị** (một
cột `s3_key` kiểu chuỗi), không phải là data file của bảng, nên Iceberg không
biết chúng tồn tại — không xoá nhầm, nhưng cũng không giữ hộ. Cái nó cho là
một nguồn sự thật đọc được theo snapshot; hỏi nó là việc của GC.

Hai luật an toàn không đổi được:

- **Xoá dòng PostgreSQL trước, object S3 sau.** Ngược lại thì một lần đứt giữa
  chừng để lại dòng `blobs` trỏ vào object không tồn tại — ảnh 404 mà không ai
  biết vì sao. Theo thứ tự này, đứt giữa chừng chỉ để lại object không ai trỏ
  tới: tốn chỗ, vô hình, và lần chạy sau dọn được.
- **Kiểm lại điều kiện mồ côi ngay trong transaction xoá**, không tin kết quả
  quét trước đó. Chống commit đang bay thì không cần khoá thủ công: FK từ
  `image_aliases`/`annotation_set_assets` về `images` khiến PostgreSQL tự xếp
  hàng — hoặc alias vào trước và blob được giữ lại, hoặc DELETE vào trước và
  INSERT kia gãy bằng lỗi FK rõ ràng (batch fail, chạy lại được).

Grace 7 ngày cho `blobs.first_seen_at` và 24 giờ cho object S3 (`copy_to_cas`
ghi S3 **trước** khi transaction commit dòng `blobs`, nên trong cửa sổ đó một
object hợp lệ nhìn từ ngoài không khác gì rác).

`delete_dataset()` gọi `iceberg.delete_dataset_state()` sau khi transaction SQL
xong — **PostgreSQL trước, Iceberg sau**, cùng lý do với thứ tự DB-trước-S3 ở
trên: hỏng ở bước sau chỉ để lại rác GC lọc được, hỏng theo thứ tự ngược lại để
lại một dataset còn sống mà `/members` trả rỗng.

## Dữ liệu và giới hạn đã biết

Postgres nằm trong named volume của Compose. `make down` giữ volume;
`docker compose down -v` xoá sạch. Byte ảnh nằm trên Viettel Cloud, không thuộc
volume Docker nào — xoá bằng `make purge-landing` (chỉ prefix landing) hoặc tay
qua console/`vts_s3_manage.py` cho `dataset-hub/blobs/` và `dataset-hub/curated/`.

- **Probe là nút thắt.** Commit đọc và giải mã từng ảnh; trên ảnh 12MP thật nó
  chậm hơn nhiều lần so với ảnh nhỏ. Cách gỡ là tăng `INGEST_WORKERS` và thêm
  instance API, không phải sửa kiến trúc.
- **Batch commit là đồng bộ.** Một request commit 1.000 ảnh giữ kết nối tới khi
  xong. NiFi bin 128 item; uploader mặc định 250.
- **Xoá dataset để lại nội dung mồ côi — dọn bằng `scripts/collect_garbage.py`.**
  `delete_dataset()` cố ý KHÔNG đụng `blobs`/`images`: CAS là content-addressed,
  một nội dung có thể đang được dataset khác alias tới, nên xoá theo dataset là
  sai. Việc đếm lại tham chiếu nằm ở GC chạy tay, xem "Thu gom rác" bên dưới.
- **Snapshot Iceberg cũ vẫn giữ row của dataset đã xoá.** `delete_dataset()`
  xoá partition khỏi snapshot HIỆN TẠI, nhưng Iceberg xoá bằng cách ghi snapshot
  mới chứ không viết lại lịch sử — snapshot cũ còn nguyên (đó chính là điều
  khiến time-travel của version cũ vẫn đúng). GC lọc chúng ra bằng
  `live_dataset_ids`; dung lượng thật thu hồi khi `maintain_iceberg.py` expire
  snapshot sau 7 ngày.
- **Uỷ quyền có, nhưng danh tính còn thô.** Mọi route chạm dataset đều qua
  `require_owner()` (xem "Người dùng và nguồn gốc dữ liệu"). Cái CHƯA có là
  phần quanh nó: API key không có hạn dùng và không có đường xoay vòng — thu
  hồi một key nghĩa là vô hiệu hoá cả user (`users.disabled_at`); không có
  session, refresh token hay SSO cho chính Dataset Hub (Keycloak trong
  `compose.yaml` chỉ phục vụ Label Studio).
- **`visibility`/`gated` chưa được enforce.** Hai cột này lưu và hiển thị đúng
  (kể cả `restricted`/`confidential` theo checklist governance SRC-06), nhưng
  quyền đọc thật vẫn chỉ quyết định bởi owner/member/admin. Đặt một bộ thành
  `public` KHÔNG mở nó ra cho user khác, và `confidential` không thêm rào nào
  ngoài rào đã có.
- **Chưa có migration.** `schema.sql` chạy bằng `CREATE TABLE IF NOT EXISTS` lúc
  khởi động, nên đổi schema trên database đã có dữ liệu phải làm tay.
- **Một access key dùng chung, whitelist theo tên bucket `vtsai-datalake`** —
  không tạo/xoá được bucket khác, xem "Chạy" ở trên.
- **Ảnh vector (SVG) không được nhận** — probe cần raster để có kích thước và
  pHash. File như vậy đi vào quarantine kèm lý do.
- **Bucket `vtsai-datalake` dùng chung** — không bao giờ thao tác ở mức bucket
  (lifecycle, policy) mà không GET-merge-PUT trước; xem cảnh báo ở "Bố cục
  object store".
