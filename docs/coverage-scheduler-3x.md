# Đo bộ lập lịch chỉ mục Working trên dữ liệu tổng hợp

Mốc gốc `ef288f94365389c62b03b9cc9b0dda419f83b803`. Đây là thử nghiệm cục bộ, chưa đạt điều kiện phát hành.

## Phạm vi

- Bộ lập lịch chọn revision số lớn nhất được yêu cầu trong generation đang hoạt động. Nếu revision mới nhất lỗi thì giữ lỗi để caller thử lại. Việc đang chạy vẫn có thể hoàn thành khi nội dung tiến lên.
- Thời gian chờ áp dụng từ lúc công bố thành công. Các bản cũ chưa có `completed_at` dùng `created_at`. Lấy kích thước từ readiness và ước lượng request, dự phòng bằng kích thước lần thành công trước rồi ngưỡng tối đa. Khi readiness chậm cập nhật, số ảnh này vẫn chỉ là ước lượng.
- Cùng ticket đã tồn tại thì chỉ đọc. Mỗi revision mới có thể tạo một dòng để giữ hợp đồng API, kể cả qua catalog. Chỉ gom việc được chọn chạy. Chưa giới hạn số dòng lưu theo revision.
- Kiểm tra generation lúc bắt đầu và ngay trước công bố (đọc thường, không khóa dòng `datasets` vì mỗi lần lưu nhãn đều cập nhật dòng này). Bản đã xong nhưng lệch revision chỉ dùng làm số gần nhất cùng generation. Working chưa có snapshot MVCC bao trùm tất cả bước đọc. Compare, Studio và Search vẫn yêu cầu key hiện hành.
- Tạo mapping hash tới reference một lần, giữ thứ tự, tên trùng và nhánh merge. Không sửa đường Save, logic chọn nhãn, khóa phiên bản, định dạng artifact hay fingerprint.

## Thiết lập

PostgreSQL 16.2, một máy chủ tạm không mở TCP, socket riêng 0700, xác thực peer, cổng socket 56138, `cluster_name=dataset_hub_synthetic`, shared buffers 16 MiB, work_mem 4 MiB, tắt JIT và parallel gather. Client và PostgreSQL cùng ghim một CPU, nice 18, I/O idle. Python 3.13.15, psycopg 3.3.4. Dùng dữ liệu giả và áp dụng schema nhánh trên cụm rỗng. Không chạm PostgreSQL của ứng dụng.

Trước khi chạy lại, tạo riêng cụm dùng một lần cùng cấu hình, xác minh thư mục dữ liệu, socket nội bộ, không lắng nghe TCP và không nạp cấu hình hay biến môi trường production. Chỉ đặt `DATABASE_URL` và `TASK_COVERAGE_TEST_DATABASE_URL` tới cụm riêng này. Đặt `HUB_SYNTHETIC_ROOT` tới thư mục 0700 chứa `data/` và `socket/`. Tắt tự nạp plugin pytest. Trong môi trường có sẵn phụ thuộc và PYTHONPATH gồm thư mục cha storage_api, tests và thư mục module gốc, dùng các lệnh sau.

```sh
python -m pytest --noconftest -p no:cacheprovider -q tests/test_comparison_artifacts.py tests/test_label_comparison.py tests/test_dataset_task_coverage.py tests/test_comparison_queue_live.py tests/test_dataset_coverage_fallback_live.py tests/test_coverage_scheduler.py tests/test_coverage_scheduler_pg.py
```

Tạo ba module chỉ để đọc bằng `git show <commit-gốc>:<đường-dẫn>` vào thư mục thử nghiệm ngoài repo. Dùng tên `baseline_builder.py`, `baseline_worker.py`, `baseline_queue.py` tương ứng với `storage_api/comparison_builder.py`, `storage_api/comparison_worker.py`, `storage_api/db/comparisons.py` dưới `cvat/cvat/apps/dataset_hub/`. Dùng mã sau trong cụm riêng.

```python
import benchmark_coverage_scheduler as bench
import baseline_builder, baseline_worker, baseline_queue
from storage_api import comparison_builder
from storage_api.comparison_scheduler import NEXT_INDEX
from storage_api.db.comparisons import queue_index

for scale in (1, 3):
    bench.replay_queue(baseline_worker.NEXT_INDEX, "baseline", scale, baseline_queue.queue_index)
    bench.replay_queue(NEXT_INDEX, "patched", scale, queue_index)
    bench.paced_tickets(baseline_queue.queue_index, "baseline", scale)
    bench.paced_tickets(queue_index, "patched", scale)

for pair in ((baseline_builder, comparison_builder), (comparison_builder, baseline_builder)):
    results = [bench.benchmark(module, module.__name__) for module in pair]
    assert results[0]["digest"] == results[1]["digest"]
```

## Kết quả trên máy kiểm thử

Hai cặp đo đảo thứ tự, mỗi lượt 30.000 ảnh, 600 bộ nhãn, 50 ảnh/bộ. Hash ảnh tổng hợp theo chỉ số và chuỗi cố định fixture-95. Mỗi ảnh thứ năm không có nhãn. Dùng builder thực, SQLite staging, ghép và resolve reference, PostgreSQL COPY, coverage và publish thực. Thay nguồn membership, lịch sử alias, metadata và artifact bằng fixture đã chuẩn bị. Cả hai nhánh dùng cùng schema đã thêm cột và các module hỗ trợ hiện hành. Không đo chi phí tạo artifact lạnh, đọc S3, truy vấn membership thực, Iceberg hay CVAT.

| Lượt | Thời gian (s) | CPU luồng Python (s) | WAL cụm tạm (byte) |
|---|---:|---:|---:|
| Gốc A | 17,542 | 7,103 | 47.939.928 |
| Sửa A | 15,614 | 5,392 | 55.689.840 |
| Sửa B | 16,484 | 6,032 | 55.278.576 |
| Gốc B | 17,195 | 7,087 | 55.606.080 |

Bốn lượt cùng 24.000 ảnh có nhãn và cùng digest fingerprint `23763db8546f3b1d25b03343919507d8f395bab0efa362d3b9b24e611b55d147`. Trung bình thời gian giảm 7,6%, CPU luồng giảm 19,5%. Hai mẫu mỗi nhánh không đủ để kết luận thống kê. WAL không giảm rõ rệt. Pha liên kết ngoài artifact vẫn chiếm khoảng 12 giây ở cả hai lượt bản sửa. Đây không phải phép đo CPU PostgreSQL.

Phát lại 180 phút giả lập, một revision Hub/phút, bốn caller với ước lượng lần lượt 0, 0, 0, 30.000. Mỗi phút yêu cầu một vòng ở 1× hoặc ba vòng ở 3×. Giả lập build kéo dài 12 phút. Dùng câu chọn việc thực với đồng hồ SQL thay thế. Hai mức 720 và 2.160 request đều tạo 180 ticket. Ở cả hai mức, gốc chọn 15 lượt, bản sửa chọn 3 lượt vào phút 0, 72, 144. Đây là nhánh tái hiện lỗi total=0. Không suy ra số build thực tế của incident.

Kiểm tra SQL theo thời gian thực với một client trên bảng tạm. Mỗi nhánh chạy 10 giây đều và 2 giây đỉnh, dừng khi độ trễ vượt 250 ms hoặc áp lực tài nguyên vượt ngưỡng. Mỗi thao tác là một lần lấy hoặc tạo ticket. Các tốc độ chỉ dùng để kiểm tra SQL, không thay thế Save.

| Mức | Ticket/s đều và đỉnh | p95 gốc (ms) | p95 sửa (ms) |
|---|---|---|---|
| 1× | 6,5 và 12 | 1,758 và 1,320 | 1,236 và 0,768 |
| 3× | 19,5 và 36 | 1,317 và 1,218 | 0,898 và 0,867 |

## Cổng phát hành còn thiếu

28 test chọn lọc đã qua. Đã áp dụng schema gốc, tiếp theo là schema nhánh hai lần và xác minh cột completed_at trên database tổng hợp mới. Chưa chạy CI đầy đủ hoặc tải HTTP qua web. Cần staging riêng cho CVAT, PostgreSQL, Redis, S3 và Iceberg với dữ liệu tổng hợp. Đo 200 và 500 người, 70.000 Save/3 giờ rồi 70.000 Save/giờ, tăng dần tải, xen truy cập catalog, Compare, Search và Studio, xét cả cache lạnh, nghiệm thu và restore. Dừng nếu tài nguyên chạm ngân sách hoặc xuất hiện sai lệch dữ liệu. Kiểm tra số liệu trên cùng mốc, tuổi thay đổi chưa xử lý và độ trễ đồng bộ. Cần không có sai lệch, không dựng trùng hoặc vượt cooldown, p95/p99 Save không xấu đi quá ngân sách đã thống nhất, CI xanh và diễn tập rollback.

Thay đổi schema thêm cột nullable. Trước khi rollout cần thử migration trên dữ liệu staging có tải, kiểm tra lock time, chuyển worker đồng bộ phiên bản và thử quay về mã cũ khi vẫn giữ cột. Không dùng đồng thời scheduler cũ và mới trong thời gian đánh giá chính sách. Không thay đổi khóa hay dữ liệu version hiện có.
