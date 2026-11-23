# Thống nhất loại nhãn và COCO làm định dạng chuẩn

## Quyết định (2026-11-23)
- COCO kèm `categories[].attributes` / `annotations[].attributes` là định dạng upload chuẩn, được tài liệu hoá. JSONL, CSV, Parquet, YOLO, VOC và mask PNG vẫn nhận (đường nhập phụ). Có thuộc tính thì bắt buộc COCO.
- Giữ tên loại hiện tại, chỉ gộp bản trùng:
  - `text-detection`, `zero-shot-object-detection` → `object-detection`
  - `zero-shot-image-classification` → `image-classification`
- KIE vẫn là loại riêng (gộp cùng bước 5 của plan thuộc tính).
- Khoảng 25 loại chưa dùng trên prod: ẩn khỏi danh sách chọn, API vẫn nhận.
- Kiểu model infer/prelabel `text-detection` vẫn giữ (đó là loại model, không phải loại nhãn); nhãn nó sinh ra ghi là `object-detection`.

## Dữ liệu prod lúc khảo sát
- `datasets.task_categories`: 2 dataset có `text-detection`. Không có `annotation_sets`, `cvat_tasks`, `infer_runs` nào dùng ba tên bị gộp.

## Việc
- [x] 1. Sửa: nhãn phân loại upload bằng COCO thay được bằng file COCO mới khi client truyền `supersedes` là id đã upload (bản gốc của nhãn đã chuẩn hoá).
- [x] 2. Gộp tên loại ở server: bảng alias một chỗ, chuẩn hoá mọi đầu vào (tạo/sửa dataset, upload nhãn, dựng task CVAT); xoá ba dòng khỏi `task_definitions` và đổi tag dataset cũ trong `schema.sql`; prelabel/infer ghi nhãn `object-detection`.
- [x] 3. Cờ `selectable` trong `task_definitions`; UI chỉ cho chọn các loại chính, vẫn hiện tag cũ đã gắn.
- [x] 4. Tài liệu và hợp đồng upload ghi COCO là chuẩn.
- [x] 5. Kiểm: unit + live test (595 qua; 6 hỏng do môi trường như trước), tsc/eslint sạch; trên prod chỉ đổi tag 2 dataset `text-detection`.
