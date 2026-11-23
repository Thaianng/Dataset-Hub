# Tab "Hiệu suất" trong Workforce của dataset

## Quyết định (2026-11-23)
- Một sub-tab "Hiệu suất" trong tab Workforce của từng dataset. Manager/owner/admin xem cả đội; annotator chỉ thấy dòng của mình (theo `access()` hiện có).
- Thời gian từng ảnh dựng lại từ sự kiện client trong ClickHouse, cùng quy tắc với `compute_working_time_per_ids` của CVAT: khoảng giữa hai sự kiện liên tiếp chỉ được tính khi < 100 s, cả hai đều `is_active`, cùng job; thời lượng của chính sự kiện được tính khi active. Frame đang mở lấy từ `change:frame` (`from`/`to`); đoạn trước `change:frame` đầu tiên của một lần mở job thuộc về `from` của nó.
- Đúng/sai lấy từ quyết định duyệt hiện tại `HubFrameReview` (accepted/rejected). Tỷ lệ đúng = accepted / (accepted + rejected); ảnh đã làm nhưng chưa duyệt là "chờ duyệt", không vào mẫu số.
- Người làm của một ảnh: `HubFrameReview.annotator_id` (assignee lúc duyệt), nếu trống thì `HubFrameProgress.edited_by`; thời gian thuộc về người phát sinh sự kiện.

## Việc
- [x] 1. `frame_work.py`: hàm thuần chia thời gian theo (người, job, frame) + unit test (khoảng nghỉ > 100 s, tab không focus, đổi job, đoạn trước `change:frame` đầu tiên, duration của sự kiện).
- [x] 2. API `GET /v1/datasets/{id}/workforce/performance?days=` (tổng theo annotator) và `GET .../performance/{person}/frames?days=` (từng ảnh: job, frame, tên ảnh, thời gian, lúc sửa, kết quả duyệt, lý do, người duyệt). Live test với sự kiện giả trong ClickHouse của stack riêng.
- [x] 3. UI: sub-tab "Hiệu suất": bộ lọc ngày + annotator + kết quả, dải tổng, bảng annotator mở rộng ra bảng từng ảnh (link mở đúng frame trong CVAT, thumbnail).
- [x] 4. Kiểm: unit + live test, tsc/eslint, chạy giao diện trên stack riêng và chụp màn hình.

## Follow-up (2026-11-23)

- [x] 5. Show the same view in Partners: a "Theo dõi từng ảnh" tab in each engagement (Hub admins), and engagements open inline under their row in the "Đợt giao" list instead of a side drawer.
