# Thuộc tính CVAT tuỳ ý trong Dataset Hub

Mục tiêu: nhãn CVAT được có thuộc tính tuỳ ý (select, radio, checkbox, number, text). Hub đọc chúng khi sync, lưu vào version dataset, tạo lại đúng khi dựng task CVAT mới, hiển thị trong Viewer và trong so sánh version. Hai thuộc tính đặc biệt hiện có giữ nguyên ý nghĩa: `content` (ô chữ → COCO `text`) và `kie_key` (trường KIE).

## Hiện trạng (đã đọc code, 2026-11-19)

| Chặng | Hiện tại | Chỗ phải đổi |
|---|---|---|
| CVAT → COCO (sync) | Mọi thuộc tính khác `content`/`kie_key` → lỗi "Unsupported CVAT attribute" | `cvat_annotations.py:212-220, 241-250` (shape), `:259-276` (tag); `cvat_sync.py:64-87` |
| Lưu annotation set | `partition_labels` và `rewrite_coco` giữ nguyên dict gốc → khoá `attributes` **được giữ** cho task COCO | Không cần đổi |
| Task dạng bản ghi (classification/OCR/QA) | `coco_records` chuyển sang JSONL → **mất** thuộc tính của tag | Ngoài phạm vi đợt 1 |
| So sánh version | `label_semantics.py:52` và UI `labelObjects.ts:183-191` **đã tính** `attributes` | Chỉ cần hiển thị |
| COCO → CVAT (dựng task) | `cvat_revert.image_label_document` bỏ `attributes`; project chỉ tạo `{"name": label}` | `cvat_revert.py:16-64`, `cvat_projects.py:40, 89-91`, `cvat_annotations.py:124-169, 370-406`, `routers/cvat.py:76-121, 207-237`, `cvat_revert.py:141-150` |
| Viewer | Dữ liệu `attributes` đã tới client nhưng không hiển thị | `labelObjects.ts`, `ImageInspector` |
| Label Studio | Code tích hợp đã chết (router không mount, UI không gọi) | Đã gỡ hẳn khỏi code (2026-11-19) |
| Nơi lưu định nghĩa lớp | Không có bảng riêng; nguồn là nhãn của project CVAT | Lưu định nghĩa vào COCO `categories[].attributes` |

## Định dạng (giống CVAT/Datumaro export, `dataset_manager/bindings.py:2170-2184`)

```json
"categories": [
  {"id": 7, "name": "paragraph",
   "attributes": [
     {"name": "handwritten", "input_type": "checkbox", "values": ["false"], "default_value": "false", "mutable": true},
     {"name": "quality", "input_type": "select", "values": ["clear", "blurry"], "default_value": "clear", "mutable": true},
     {"name": "angle", "input_type": "number", "values": ["0", "360", "1"], "default_value": "0", "mutable": true}
   ]}
],
"annotations": [
  {"id": 1, "image_id": 0, "category_id": 7, "bbox": [10, 20, 300, 40], "text": "28/12/2015",
   "attributes": {"handwritten": true, "quality": "blurry", "angle": 90.0}}
]
```

- Giá trị: `number` → số, `checkbox` → `true`/`false`, còn lại là chuỗi. Thiếu giá trị thì lấy `default_value`.
- `content` và `kie_key` **không** nằm trong `attributes`. Chúng vẫn đi qua `text` và `document_annotation` như cũ, nên dữ liệu cũ không đổi một byte.
- Không tăng `LABEL_PARTITION_REVISION`. Job không có thuộc tính tuỳ ý cho ra đúng bytes cũ, nên prod không phải sync lại toàn bộ. Job có thuộc tính hiện đang lỗi và sẽ tự sync lại.

## Việc (lát dọc, theo thứ tự)

### 0. Hợp đồng và hàm chuyển đổi (S)
Module thuần `storage_api/cvat_attributes.py`: định nghĩa ⇄ JSON, giá trị CVAT (chuỗi) ⇄ giá trị có kiểu, kiểm tra giá trị hợp lệ (select/radio trong `values`, number trong khoảng, checkbox là bool).
- Tiêu chí: chuyển đi rồi chuyển về được đúng giá trị gốc với cả 5 kiểu; giá trị sai kiểu bị từ chối và báo rõ tên thuộc tính.
- Kiểm tra: `pytest tests/test_cvat_attributes.py`

### 1. CVAT → COCO khi sync (M)
`annotations_to_coco` ghi `annotations[].attributes` và `categories[].attributes`. Bỏ lỗi "Unsupported CVAT attribute" với shape. Nhóm polygon phải có cùng thuộc tính (đã có quy tắc này ở `:197`). Tag cả ảnh cũng mang `attributes` (bản ghi JSONL giữ thuộc tính theo từng nhãn).
- Tiêu chí: job không có thuộc tính tuỳ ý cho ra đúng bytes như trước; shape có 5 kiểu thuộc tính ra COCO đúng định dạng trên; annotation set lưu vào Hub còn nguyên `attributes`.
- Kiểm tra: `pytest tests/test_cvat_annotations.py`; mở rộng `tests/test_cvat_mixed_labels_live.py` (sync thật) trên stack thử nghiệm.

### 2. COCO → CVAT khi dựng task (M)
Đọc `categories[].attributes` từ annotation set, tạo spec trên nhãn project CVAT (thêm spec còn thiếu, không xoá spec cũ), `coco_to_annotations` ghi lại giá trị và tự điền mặc định; giữ thuộc tính qua `image_label_document` và luồng khôi phục version (`cvat_revert`). Khi hai annotation set định nghĩa cùng một thuộc tính khác nhau → báo lỗi rõ, không tự chọn.
- Tiêu chí: dataset có thuộc tính → dựng task mới → CVAT có đúng spec và đúng giá trị trên từng shape; sync lại ngay sau đó cho ra COCO giống hệt (round-trip); dựng lại lần hai không tạo spec trùng.
- Kiểm tra: test live mới `tests/test_cvat_attributes_live.py` trên stack thử nghiệm.

**Checkpoint A:** chạy đủ test CVAT live và unit, build; dừng để bạn xem.

### 3. Hiển thị trong Viewer và so sánh version (S)
`ImageInspector` hiện thuộc tính của vùng đang chọn (tên: giá trị), so sánh version hiện "quality: clear → blurry". Có i18n vi/en.
- Tiêu chí: ảnh có thuộc tính hiện đủ trong Viewer (desktop + mobile); đổi một giá trị rồi so sánh 2 version thì thấy dòng thay đổi.
- Kiểm tra: tsc, eslint, node test cho hàm định dạng; ảnh chụp Playwright.

### 4. Hợp đồng upload (S)
Hợp đồng upload COCO (`task_contracts.py:227`) mô tả `attributes`. Upload COCO có `attributes` không khớp định nghĩa trong `categories` → báo lỗi. Bản ghi JSONL có `attributes` mà không có định nghĩa → báo lỗi lúc upload thay vì lúc dựng task CVAT.
- Tiêu chí: upload COCO có giá trị sai kiểu → 422 nêu tên thuộc tính.
- Kiểm tra: `pytest tests/test_coco_validation.py` (thêm ca mới).
- Label Studio không còn trong phạm vi: code tích hợp đã gỡ hẳn.

**Checkpoint B:** toàn bộ test, build, round-trip thật: tạo thuộc tính trong CVAT → gán → sync → version → dựng task mới → Viewer → so sánh version. Rồi mới commit/publish theo quy trình (GitHub main + nhánh dựng từ Gitea main).

## Quyết định (2026-11-19)
- Hướng chung: trong CVAT chỉ là COCO thuần (nhãn + thuộc tính tuỳ ý); loại task ở Hub (OCR, classification, KIE, …) chỉ là tag mô tả dataset. Ánh xạ nhãn/thuộc tính → dữ liệu train để sau, vì hiện chưa dùng train.
- Thuộc tính định nghĩa trong CVAT; Hub học lại qua sync và lưu trong `categories[].attributes`. Chưa làm form trong Hub.
- Tag cả ảnh cũng mang thuộc tính tuỳ ý như shape (làm trong bước 1–2, không để đợt sau). Bản ghi JSONL của tag giữ thuộc tính trong khoá `attributes` theo từng nhãn.
- Label Studio: gỡ hẳn code tích hợp (đã chết từ trước). Bảng `labelstudio_projects`, `labelstudio_project_assets` bị `DROP TABLE IF EXISTS` trong `schema.sql`, nên tự xoá khi code mới khởi động (prod lúc kiểm tra: 1 project, 1.357 dòng assets, 424 kB, project cuối tạo 2026-09-03).
- Dữ liệu cũ (`content`, `kie_key`, nhãn `OCR`/`KIE`/`QA`) vẫn đọc được và ra đúng bytes cũ.

## Đợt sau
- Bỏ nhãn dành riêng `OCR`/`KIE`/`QA` khi tạo dataset mới (bước 5 dưới, cần bạn xác nhận lại trước khi làm vì đụng luồng KIE trong Viewer).
- Màn ánh xạ nhãn/thuộc tính → task khi xuất và train.
- Thuộc tính trên track video.

## Trạng thái
- [x] 0. Hợp đồng và hàm chuyển đổi
- [x] 1. CVAT → COCO khi sync
- [x] 2. COCO → CVAT khi dựng task
- [x] Checkpoint A
- [x] 3. Viewer và so sánh version
- [x] Gỡ code Label Studio
- [x] 4. Hợp đồng upload
- [x] Checkpoint B
- [x] 5. Dataset mới không tự tạo nhãn OCR/KIE/QA (xem tasks/reserved-labels-plan.md)

## Ghi chú Checkpoint A (2026-11-19)
- Test live `tests/test_cvat_attributes_live.py` qua trên stack riêng: upload COCO có định nghĩa → provision → giá trị trong CVAT đúng → sync ra đúng nhãn cũ → sửa trong CVAT → khôi phục version ghi lại giá trị cũ; dựng lại không tạo spec trùng.
- CVAT API trả `values: [""]` cho thuộc tính text rỗng; `definition_from_cvat` chuẩn hoá về `[]`.
- Mỗi phần sync từ CVAT mang định nghĩa của mọi nhãn trong project (categories đầy đủ); gộp lại khớp bản upload.
- Bản ghi JSONL upload trực tiếp có `attributes` nhưng không có định nghĩa sẽ bị từ chối khi dựng task CVAT; bước 4 sẽ kiểm tra lúc upload.
- `test_cvat_mixed_labels_live.py` (đã sửa): bước "would remove labels" gửi `assets=[]` cho file vẫn trỏ tới ảnh, nên bị chặn sớm ở kiểm tra tham chiếu; nay chạy trên dataset riêng có 2 ảnh để chốt này được kiểm tra thật. Các chỗ đếm nhãn dùng `label_content` vì task dạng bản ghi lưu JSONL.

## Bước 3 (2026-11-19)
- Viewer: thẻ nhãn hiện thuộc tính dạng `tên | giá trị` (checkbox → Có/Không, text rỗng → —); tag phân loại và VQA JSONL giữ thuộc tính theo lớp.
- So sánh version và lịch sử nhãn: dòng `tên: trước → sau` cho thuộc tính đổi. Tag cả ảnh cùng lớp được ghép thành "sửa" thay vì xoá + thêm. Màn so sánh version liệt kê thay đổi cho cả task bản ghi JSONL mà Viewer đọc được.
- `npm run test:hub-labels` (thêm hook `i18n-loader.mjs`; test này trước đó không chạy được vì import `i18n`).
- Ghi nhận, chưa sửa: bộ nhãn phân loại upload dạng COCO (lưu thành JSONL) không thay được bằng file COCO mới: "Partial COCO update requires matching canonical formats: previous=coco, new=jsonl".

## Bước 4 (2026-11-19)
- Hợp đồng upload của các task CVAT (`task_contracts.ATTRIBUTE_RULE`) mô tả `categories[].attributes` và `annotations[].attributes`.
- COCO có giá trị sai kiểu → 422 nêu annotation và tên thuộc tính (đã có từ bước 0, nay có test).
- Bản ghi JSONL/CSV/Parquet có `attributes` → 422 lúc upload, hướng dẫn dùng COCO.
- `metadata.attribute_definitions` do server đặt; client gửi lên → 422.
- Cập nhật một phần giữ định nghĩa của lớp không bị đụng; khai lại một lớp với định nghĩa khác → 422.
- Sửa lỗi có sẵn ở `merge_coco`: category gộp theo id nên lớp mới trùng id đổi nhãn của ảnh không sửa (vd. `paragraph` → `stamp`); nay gộp theo tên.

## Checkpoint B (2026-11-20)
- Round-trip thật, nay thành test live `tests/test_cvat_attribute_review_live.py`: tạo thuộc tính `quality` ngay trên nhãn CVAT → gán giá trị → version chụp trước khi duyệt không có nhãn CVAT → annotator nộp, reviewer duyệt từng ảnh, admin nghiệm thu → version có giá trị và định nghĩa (`attribute_definitions`) → gỡ phân công, dựng task mới: spec và giá trị trở lại → sửa, duyệt lại → `versions/diff` chỉ báo ảnh đã sửa, blurry → clear.
- Toàn bộ test trên stack riêng một lượt: 593 qua, 33 bỏ qua, 7 hỏng. Cả 7 đều do môi trường: annotation_concurrency (2 test, cần `CVAT_POSTGRES_APPLICATION_NAME`), assignment_recovery (`/tmp/roles-fixture.json`), dataset_delete_admin (`CVAT_DELETE_ADMIN_FIXTURE`), catalog_filters (cần 2 task đã import), partner_frame_review (server phải chạy với `S3_KEY_PREFIX=partner-release-test/`), document_cvat (cần 3 ảnh trong storage gắn CVAT; qua sau khi nạp ảnh mẫu). Quota trả về đúng trạng thái cũ sau lượt chạy.
- UI: `tsc --noEmit` và eslint trên các file đã đổi đều sạch.
- Test workforce khai báo trạng thái quota cần (`no_workforce_quota` / `active_workforce_quota` trong `tests/conftest.py`, dùng `tests/workforce_quota.py`), nên chạy được cả bộ theo thứ tự bất kỳ.
- Sửa lỗi sản phẩm: reviewer trả job về khi annotator đã đầy quota (job hoặc ảnh) bị chặn 409. Nay job trả về để trống người nhận, chờ phân bổ; gán tay cho người đã đầy vẫn 409.
