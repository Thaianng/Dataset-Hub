# Bỏ nhãn dành riêng tự tạo; KIE là nhãn + thuộc tính

## Quyết định (2026-11-23)
- Gộp KIE ở mức nhãn: CVAT không tự tạo nhãn chung `KIE`. Mỗi lớp nhập khi dựng task KIE là một trường KIE: nhãn mang tên trường, thuộc tính `kie_key` (cố định) và `content` (text). Tag `key-information-extraction` và dữ liệu cũ giữ nguyên (prod: ~130 dataset, 1.684 bộ nhãn, 17 task CVAT).
- `OCR`/`QA` chỉ tạo khi cần: text-recognition → `OCR`; VQA → `QA` (không kèm `KIE`); loại khác không tự sinh nhãn.
- Tên dành riêng `OCR`/`KIE`/`QA` nhập tay vẫn tạo nhãn dành riêng như cũ (dữ liệu cũ, test document labels).
- Nhãn thường đã có trong project trùng tên trường thì giữ nguyên, không tự nâng thành trường (như `ensure_native_fields`).

## Việc
- [x] 1. Server: `builtin_labels` mới; lớp yêu cầu cho task KIE tạo thành trường KIE ở mọi đường dựng (form, provision-all, worker, đối tác); `label_options` trả thêm `kie_fields`; kiểm tên lớp cho KIE tính cả trường đã có.
- [x] 2. UI: ô "Lớp nhãn" cho KIE hiện trường đã có và gợi ý "mỗi lớp là một trường"; hợp đồng upload KIE ví dụ category theo tên trường.
- [x] 3. Test: unit cho payload nhãn; live: dựng task KIE với lớp `so_tien` → nhãn có `kie_key`/`content`, không có `KIE`/`QA`; sửa assert `builtin_labels` trong partner check.

## Kiểm (2026-11-23)
- `tests/test_kie_field_labels_live.py` qua; suite đầy đủ 597 qua, 6 hỏng do môi trường như trước; tsc/eslint sạch.
- `provision-labels.spec.ts` đã sửa cho dataset KIE (nhập `so_tien`) nhưng chưa chạy: cần fixture đối tác riêng.
