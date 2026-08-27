# Checklist Kiến trúc Data Governance – Dataset Hub

Nguồn: `Checklist_Kien_truc_Data_Governance_DatasetHub.xlsx`

## Kiến trúc tham chiếu (luồng dữ liệu)

```
Nguồn → Quarantine (cách ly) → Bronze/Đồng → Quality Gate 1
  → Silver/Bạc → Quality Gate 2 → Gold/Vàng → Published (phát hành)

Governance Plane (Catalog, Metadata, DQ, Lineage, Security, Audit)
  áp dụng xuyên suốt tất cả các vùng ở trên.
```

## Cách sử dụng

- **Thang đánh giá**: Đạt (100%) / Đạt một phần (50%) / Không đạt (0%) / Không áp dụng (không tính điểm) / Chưa đánh giá
- **Mức ưu tiên**: 🔴 Bắt buộc (blocker trước khi nghiệm thu/phát hành) · 🟠 Cao (cần trước khi vận hành chính thức) · 🟡 Trung bình (theo lộ trình maturity)
- **Cách audit**: chọn mẫu ngẫu nhiên dataset/tài liệu, truy vết xuyên suốt Source → Quarantine/Bronze → Silver → Gold → Published
- Checklist là bộ kiểm soát kiến trúc thực hành; khi làm hồ sơ tuân thủ chính thức cần ánh xạ thêm với ISO/IEC 38505-1 và quy định pháp luật/nội bộ áp dụng.

**Tổng số tiêu chí: 118** trong **17 nhóm kiến trúc**.

## Mục lục

- [1. Quản trị nguồn dữ liệu](#1-quản-trị-nguồn-dữ-liệu) (6 tiêu chí)
- [2. Tiếp nhận & kiểm soát đầu vào](#2-tiếp-nhận--kiểm-soát-đầu-vào) (7 tiêu chí)
- [3. Vùng cách ly](#3-vùng-cách-ly) (5 tiêu chí)
- [4. Vùng Đồng - dữ liệu gốc](#4-vùng-đồng---dữ-liệu-gốc) (7 tiêu chí)
- [5. Cổng chất lượng Đồng → Bạc](#5-cổng-chất-lượng-đồng--bạc) (5 tiêu chí)
- [6. Vùng Bạc - dữ liệu chuẩn hóa](#6-vùng-bạc---dữ-liệu-chuẩn-hóa) (10 tiêu chí)
- [7. Lớp quản trị xuyên suốt](#7-lớp-quản-trị-xuyên-suốt) (10 tiêu chí)
- [8. Quản lý chất lượng dữ liệu](#8-quản-lý-chất-lượng-dữ-liệu) (10 tiêu chí)
- [9. Truy vết & nguồn gốc](#9-truy-vết--nguồn-gốc) (7 tiêu chí)
- [10. Bảo mật & quyền riêng tư](#10-bảo-mật--quyền-riêng-tư) (9 tiêu chí)
- [11. Cổng chất lượng Bạc → Vàng](#11-cổng-chất-lượng-bạc--vàng) (5 tiêu chí)
- [12. Vùng Vàng - dữ liệu tin cậy](#12-vùng-vàng---dữ-liệu-tin-cậy) (5 tiêu chí)
- [13. Quản trị dataset AI](#13-quản-trị-dataset-ai) (10 tiêu chí)
- [14. Quản trị dữ liệu tổng hợp](#14-quản-trị-dữ-liệu-tổng-hợp) (5 tiêu chí)
- [15. Phát hành & sản phẩm dữ liệu](#15-phát-hành--sản-phẩm-dữ-liệu) (5 tiêu chí)
- [16. Vòng đời & thay đổi](#16-vòng-đời--thay-đổi) (6 tiêu chí)
- [17. Audit & giám sát](#17-audit--giám-sát) (6 tiêu chí)

---

## 1. Quản trị nguồn dữ liệu

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `SRC-01` | Nguồn dữ liệu | Đăng ký nguồn dữ liệu | Mỗi nguồn dữ liệu phải được đăng ký với mã định danh, tên nguồn, loại nguồn và mô tả rõ ràng. | 🔴 Bắt buộc | Kiểm tra danh mục nguồn dữ liệu và metadata của dataset. |
| ☐ | `SRC-02` | Nguồn dữ liệu | Xác định chủ sở hữu nguồn | Mỗi nguồn dữ liệu phải xác định đơn vị/người chịu trách nhiệm về quyền sử dụng và độ tin cậy. | 🔴 Bắt buộc | Kiểm tra trường Chủ sở hữu dữ liệu và hồ sơ phân công. |
| ☐ | `SRC-03` | Nguồn dữ liệu | Phân loại nguồn | Phân biệt rõ dữ liệu nội bộ, khách hàng, công khai, mua ngoài, dữ liệu tổng hợp/synthetic. | 🟠 Cao | Kiểm tra taxonomy nguồn dữ liệu. |
| ☐ | `SRC-04` | Pháp lý & bản quyền | Quyền sử dụng dữ liệu | Phải lưu thông tin giấy phép, bản quyền, điều khoản sử dụng hoặc căn cứ được phép khai thác. | 🔴 Bắt buộc | Kiểm tra license, hợp đồng, điều khoản sử dụng hoặc văn bản phê duyệt. |
| ☐ | `SRC-05` | Pháp lý & bản quyền | Giới hạn mục đích sử dụng | Ghi rõ dữ liệu được phép dùng cho huấn luyện AI, kiểm thử, nghiên cứu, chia sẻ hay thương mại hóa hay không. | 🔴 Bắt buộc | Đối chiếu metadata mục đích sử dụng với giấy phép. |
| ☐ | `SRC-06` | Phân loại dữ liệu | Mức độ nhạy cảm | Nguồn/dataset phải được phân loại Công khai/Nội bộ/Mật/Hạn chế/Dữ liệu cá nhân... | 🔴 Bắt buộc | Kiểm tra nhãn phân loại và chính sách tương ứng. |

## 2. Tiếp nhận & kiểm soát đầu vào

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `ING-01` | Tiếp nhận | Mã lô tiếp nhận | Mỗi lần tiếp nhận dữ liệu phải có mã lô để truy vết toàn bộ file/tài liệu trong lô. | 🟠 Cao | Kiểm tra lịch sử ingest và mã lô. |
| ☐ | `ING-02` | Tiếp nhận | Nhật ký tiếp nhận | Ghi nhận ai tải lên, thời gian, nguồn, số lượng, dung lượng, trạng thái và lỗi. | 🔴 Bắt buộc | Kiểm tra nhật ký hệ thống. |
| ☐ | `ING-03` | Kiểm tra kỹ thuật | Kiểm tra định dạng | Chỉ chấp nhận định dạng được hỗ trợ; file lỗi/không đúng định dạng phải bị chặn hoặc cách ly. | 🟠 Cao | Thử tải file lỗi, file đổi đuôi, file không hỗ trợ. |
| ☐ | `ING-04` | Kiểm tra kỹ thuật | Kiểm tra toàn vẹn | Sinh checksum/hash để phát hiện file bị thay đổi và xác minh dữ liệu gốc. | 🔴 Bắt buộc | Kiểm tra hash của file trước/sau lưu trữ. |
| ☐ | `ING-05` | Kiểm tra kỹ thuật | Phát hiện trùng lặp | Có cơ chế phát hiện tài liệu/file trùng hoặc gần trùng. | 🟠 Cao | Tải lại cùng file và kiểm tra cảnh báo. |
| ☐ | `ING-06` | Kiểm tra an toàn | Quét mã độc | File đầu vào phải được kiểm tra mã độc hoặc nội dung nguy hiểm trước khi xử lý. | 🟠 Cao | Kiểm tra quy trình/quét malware. |
| ☐ | `ING-07` | Metadata | Trích xuất metadata tự động | Tự động ghi nhận loại file, kích thước, số trang, ngôn ngữ, thời gian tạo... khi có thể. | 🟡 Trung bình | Kiểm tra metadata sau ingest. |

## 3. Vùng cách ly

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `QUA-01` | Vùng cách ly | Tách biệt dữ liệu lỗi | Dữ liệu không đạt điều kiện đầu vào phải vào vùng cách ly, không trộn với dữ liệu hợp lệ. | 🔴 Bắt buộc | Kiểm tra cấu trúc lưu trữ và trạng thái dữ liệu lỗi. |
| ☐ | `QUA-02` | Vùng cách ly | Lý do cách ly | Mỗi đối tượng cách ly phải có mã lỗi, mô tả lỗi, mức độ nghiêm trọng. | 🟠 Cao | Kiểm tra hồ sơ lỗi. |
| ☐ | `QUA-03` | Vùng cách ly | Luồng xử lý lại | Có quy trình sửa, bổ sung, duyệt lại và tái xử lý dữ liệu cách ly. | 🟠 Cao | Demo sửa lỗi và đưa lại vào pipeline. |
| ☐ | `QUA-04` | Vùng cách ly | Phân công xử lý | Lỗi phải có người/đơn vị chịu trách nhiệm và trạng thái xử lý. | 🟡 Trung bình | Kiểm tra danh sách lỗi và người phụ trách. |
| ☐ | `QUA-05` | Vùng cách ly | Không tự động phát hành | Dữ liệu cách ly không được phép đi thẳng sang vùng Đồng/Bạc/Vàng nếu chưa qua kiểm tra lại. | 🔴 Bắt buộc | Kiểm tra rule chuyển trạng thái. |

## 4. Vùng Đồng - dữ liệu gốc

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `BRZ-01` | Lưu trữ gốc | Bất biến dữ liệu gốc | Dữ liệu gốc sau khi tiếp nhận phải được lưu bất biến; không ghi đè trực tiếp. | 🔴 Bắt buộc | Thử chỉnh sửa/ghi đè file gốc. |
| ☐ | `BRZ-02` | Lưu trữ gốc | Giữ nguyên bản gốc | Lưu nguyên file/tài liệu ban đầu để có thể đối chiếu và tái xử lý. | 🔴 Bắt buộc | Đối chiếu file nguồn với bản lưu. |
| ☐ | `BRZ-03` | Định danh | Mã định danh ổn định | Dataset, tài liệu, trang và lô dữ liệu phải có ID ổn định, duy nhất. | 🔴 Bắt buộc | Kiểm tra ID xuyên các bước xử lý. |
| ☐ | `BRZ-04` | Phiên bản | Phiên bản dữ liệu gốc | Khi dữ liệu nguồn thay đổi phải tạo phiên bản mới thay vì sửa bản cũ. | 🟠 Cao | Kiểm tra lịch sử phiên bản. |
| ☐ | `BRZ-05` | Nguồn gốc | Gắn thông tin nguồn | Mỗi file/tài liệu phải truy được về nguồn, lô tiếp nhận, chủ sở hữu và giấy phép. | 🔴 Bắt buộc | Chọn ngẫu nhiên tài liệu để truy vết. |
| ☐ | `BRZ-06` | Bảo mật | Kiểm soát truy cập chặt | Quyền tải/xem dữ liệu gốc phải hạn chế theo phân loại dữ liệu. | 🔴 Bắt buộc | Kiểm thử tài khoản nhiều vai trò. |
| ☐ | `BRZ-07` | Vòng đời | Chính sách lưu giữ | Quy định rõ thời gian lưu, lưu trữ lâu dài và tiêu hủy dữ liệu gốc. | 🟠 Cao | Kiểm tra retention policy. |

## 5. Cổng chất lượng Đồng → Bạc

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `G1-01` | Cổng chất lượng 1 | Đủ metadata bắt buộc | Chỉ cho phép lên vùng Bạc khi đủ metadata bắt buộc. | 🔴 Bắt buộc | Thử chuyển dữ liệu thiếu metadata. |
| ☐ | `G1-02` | Cổng chất lượng 1 | File đọc được | File phải mở/đọc/xử lý được, không hỏng. | 🔴 Bắt buộc | Kiểm tra mẫu lỗi. |
| ☐ | `G1-03` | Cổng chất lượng 1 | Kiểm tra chất lượng ảnh/trang | Có kiểm tra mờ, lệch, xoay, độ phân giải, trang trắng khi áp dụng. | 🟠 Cao | Kiểm tra báo cáo chất lượng trang. |
| ☐ | `G1-04` | Cổng chất lượng 1 | Không mất/trùng trang bất thường | Phải phát hiện mất trang hoặc lặp trang bất thường. | 🟠 Cao | Kiểm tra rule và mẫu thử. |
| ☐ | `G1-05` | Cổng chất lượng 1 | Ghi nhận kết quả kiểm tra | Mọi rule phải có kết quả Pass/Fail/Cảnh báo và lưu bằng chứng. | 🔴 Bắt buộc | Kiểm tra báo cáo quality gate. |

## 6. Vùng Bạc - dữ liệu chuẩn hóa

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `SLV-01` | Chuẩn hóa | Mô hình dữ liệu chuẩn | Có mô hình dữ liệu tài liệu chuẩn dùng chung cho Document/Page/Region/Text/Table/Figure/Annotation. | 🔴 Bắt buộc | Kiểm tra schema/canonical model. |
| ☐ | `SLV-02` | Chuẩn hóa | Chuẩn hóa định dạng | Chuyển các định dạng nguồn về biểu diễn chuẩn phục vụ xử lý. | 🟠 Cao | Kiểm tra output sau preprocessing. |
| ☐ | `SLV-03` | Chuẩn hóa | Tách trang có kiểm soát | Tài liệu nhiều trang phải lưu liên kết rõ giữa tài liệu gốc và từng trang. | 🔴 Bắt buộc | Truy vết document → page. |
| ☐ | `SLV-04` | Chuẩn hóa | Chuẩn hóa ảnh | Thao tác deskew, rotate, resize, denoise... phải có cấu hình và phiên bản. | 🟠 Cao | Kiểm tra pipeline metadata. |
| ☐ | `SLV-05` | OCR | Lưu kết quả OCR có cấu trúc | OCR phải liên kết tới trang/region nguồn và lưu model, phiên bản, confidence khi có. | 🟠 Cao | Kiểm tra OCR JSON/metadata. |
| ☐ | `SLV-06` | Bố cục | Lưu bố cục tài liệu | Bảng, hình, đoạn văn, tiêu đề... phải liên kết được tới vùng tọa độ nguồn. | 🟠 Cao | Kiểm tra bbox và page ID. |
| ☐ | `SLV-07` | Riêng tư | Che/mã hóa dữ liệu nhạy cảm | Thực hiện masking/anonymization/pseudonymization khi policy yêu cầu. | 🔴 Bắt buộc | Kiểm tra trước/sau xử lý. |
| ☐ | `SLV-08` | Metadata | Metadata chuẩn hóa | Tên trường, kiểu dữ liệu, ngày giờ, ngôn ngữ, đơn vị... theo quy ước thống nhất. | 🟠 Cao | Kiểm tra schema và dữ liệu mẫu. |
| ☐ | `SLV-09` | Truy vết | Truy vết bước biến đổi | Mỗi output phải biết input, pipeline, phiên bản, tham số và thời gian tạo. | 🔴 Bắt buộc | Trace một mẫu từ Bronze sang Silver. |
| ☐ | `SLV-10` | Tái lập | Có thể tái xử lý | Có khả năng chạy lại cùng dữ liệu với cùng cấu hình để tái tạo kết quả. | 🟠 Cao | Thử tái xử lý một lô. |

## 7. Lớp quản trị xuyên suốt

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `GOV-01` | Danh mục dữ liệu | Danh mục dataset tập trung | Mọi dataset được đăng ký trong một danh mục tập trung với ID, trạng thái và thông tin chủ sở hữu. | 🔴 Bắt buộc | Kiểm tra Data Catalog/Dataset Registry. |
| ☐ | `GOV-02` | Danh mục dữ liệu | Tìm kiếm và khám phá | Cho phép tìm kiếm/lọc theo tên, domain, nguồn, nhãn, owner, phiên bản, mức bảo mật, trạng thái. | 🟠 Cao | Demo chức năng tìm kiếm. |
| ☐ | `GOV-03` | Metadata | Metadata nghiệp vụ | Có tên, mô tả, mục đích sử dụng, domain, chủ sở hữu, quản trị viên dữ liệu. | 🟠 Cao | Kiểm tra Dataset Detail. |
| ☐ | `GOV-04` | Metadata | Metadata kỹ thuật | Có schema, format, dung lượng, số file/trang, loại tài liệu, ngôn ngữ... | 🟠 Cao | Kiểm tra metadata kỹ thuật. |
| ☐ | `GOV-05` | Metadata | Metadata vận hành | Có trạng thái xử lý, pipeline, thời gian tạo/cập nhật, job/lô xử lý. | 🟠 Cao | Kiểm tra history. |
| ☐ | `GOV-06` | Từ điển dữ liệu | Từ điển dữ liệu | Có định nghĩa field, nhãn, loại tài liệu và thuật ngữ dùng chung. | 🟠 Cao | Kiểm tra Data Dictionary/Glossary. |
| ☐ | `GOV-07` | Chủ sở hữu | Data Owner | Dataset/domain quan trọng phải có chủ sở hữu dữ liệu. | 🔴 Bắt buộc | Kiểm tra owner registry. |
| ☐ | `GOV-08` | Chủ sở hữu | Data Steward | Có người chịu trách nhiệm vận hành chất lượng, metadata và quy tắc dữ liệu. | 🟠 Cao | Kiểm tra steward registry. |
| ☐ | `GOV-09` | Chính sách | Chính sách dữ liệu | Hệ thống cho phép liên kết dataset với policy/quy định áp dụng. | 🟠 Cao | Kiểm tra policy reference. |
| ☐ | `GOV-10` | Chính sách | Quy trình phê duyệt | Các thao tác publish, cấp quyền, xóa dữ liệu quan trọng phải có phê duyệt. | 🔴 Bắt buộc | Demo workflow approval. |

## 8. Quản lý chất lượng dữ liệu

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `DQL-01` | Quy tắc chất lượng | Bộ quy tắc chất lượng | Có nơi quản lý rule chất lượng, ngưỡng, mức độ lỗi và phiên bản rule. | 🔴 Bắt buộc | Kiểm tra DQ Rule Registry. |
| ☐ | `DQL-02` | Quy tắc chất lượng | Tính đầy đủ | Đo dữ liệu/metadata/nhãn còn thiếu. | 🟠 Cao | Kiểm tra completeness report. |
| ☐ | `DQL-03` | Quy tắc chất lượng | Tính hợp lệ | Kiểm tra schema, kiểu dữ liệu, enum, range, format. | 🔴 Bắt buộc | Test dữ liệu không hợp lệ. |
| ☐ | `DQL-04` | Quy tắc chất lượng | Tính nhất quán | Kiểm tra nhất quán giữa tài liệu, metadata, OCR, layout và nhãn. | 🟠 Cao | Kiểm tra consistency rules. |
| ☐ | `DQL-05` | Quy tắc chất lượng | Tính duy nhất | Kiểm soát ID và dữ liệu trùng lặp. | 🟠 Cao | Kiểm tra uniqueness rule. |
| ☐ | `DQL-06` | Chất lượng tài liệu | Chất lượng ảnh/trang | Theo dõi blur, skew, DPI/resolution, orientation, blank page. | 🟠 Cao | Kiểm tra dashboard. |
| ☐ | `DQL-07` | Chất lượng OCR | Chỉ số OCR | Với dữ liệu có ground truth, hỗ trợ CER/WER hoặc chỉ số tương đương. | 🟠 Cao | Kiểm tra benchmark report. |
| ☐ | `DQL-08` | Điểm chất lượng | Điểm chất lượng dataset | Có điểm/tình trạng chất lượng tổng hợp và ngưỡng đạt. | 🟠 Cao | Kiểm tra quality score. |
| ☐ | `DQL-09` | Xử lý lỗi | Danh sách lỗi và khắc phục | Lỗi chất lượng phải có severity, owner, trạng thái, action và lịch sử. | 🟠 Cao | Kiểm tra issue tracker. |
| ☐ | `DQL-10` | Giám sát | Xu hướng chất lượng | Theo dõi chất lượng theo thời gian và theo phiên bản dataset. | 🟡 Trung bình | Kiểm tra dashboard lịch sử. |

## 9. Truy vết & nguồn gốc

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `LIN-01` | Lineage | Truy vết cấp dataset | Thể hiện quan hệ dataset nguồn → dataset dẫn xuất → dataset phát hành. | 🔴 Bắt buộc | Kiểm tra lineage graph. |
| ☐ | `LIN-02` | Lineage | Truy vết cấp tài liệu | Truy từ tài liệu nguồn tới các bản xử lý/chuẩn hóa. | 🔴 Bắt buộc | Trace document. |
| ☐ | `LIN-03` | Lineage | Truy vết cấp trang/vùng | Page/region/bbox phải biết được tài liệu và trang nguồn. | 🟠 Cao | Trace annotation. |
| ☐ | `LIN-04` | Provenance | Nguồn gốc giá trị/nhãn | Nhãn hoặc giá trị trích xuất quan trọng phải chỉ ra vị trí nguồn và tác nhân tạo. | 🟠 Cao | Kiểm tra provenance record. |
| ☐ | `LIN-05` | Lineage | Phiên bản pipeline/model | Ghi phiên bản pipeline, mô hình AI, rule và tham số đã tạo output. | 🔴 Bắt buộc | Kiểm tra processing metadata. |
| ☐ | `LIN-06` | Lineage | Tác nhân thực hiện | Biết thao tác do người dùng hay dịch vụ/model nào thực hiện. | 🟠 Cao | Kiểm tra audit/provenance. |
| ☐ | `LIN-07` | Tái lập | Tái tạo dữ liệu dẫn xuất | Có đủ thông tin để tái tạo dataset/version quan trọng. | 🟠 Cao | Test reproducibility. |

## 10. Bảo mật & quyền riêng tư

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `SEC-01` | Xác thực | Xác thực người dùng/dịch vụ | Mọi truy cập phải xác thực; tài khoản dịch vụ được quản lý riêng. | 🔴 Bắt buộc | Kiểm tra IAM. |
| ☐ | `SEC-02` | Phân quyền | Phân quyền theo vai trò | Quyền xem/sửa/download/publish/delete theo vai trò. | 🔴 Bắt buộc | Test RBAC. |
| ☐ | `SEC-03` | Phân quyền | Phân quyền theo thuộc tính | Với dữ liệu nhạy cảm cần hỗ trợ policy theo đơn vị, domain, classification, purpose... khi cần. | 🟠 Cao | Kiểm tra ABAC/policy. |
| ☐ | `SEC-04` | Phân quyền | Quyền tải xuống/xuất dữ liệu | Tải và xuất dataset phải được kiểm soát riêng. | 🔴 Bắt buộc | Test download/export. |
| ☐ | `SEC-05` | Mã hóa | Mã hóa khi truyền | Kênh truyền dữ liệu được mã hóa. | 🔴 Bắt buộc | Kiểm tra TLS. |
| ☐ | `SEC-06` | Mã hóa | Mã hóa khi lưu | Dữ liệu nhạy cảm được mã hóa khi lưu. | 🔴 Bắt buộc | Kiểm tra cấu hình storage. |
| ☐ | `SEC-07` | Dữ liệu cá nhân | Nhận diện PII | Có cơ chế nhận diện/đánh dấu dữ liệu cá nhân, nhạy cảm khi phù hợp. | 🟠 Cao | Test tài liệu có PII. |
| ☐ | `SEC-08` | Kiểm tra quyền | Rà soát quyền định kỳ | Quyền truy cập dữ liệu quan trọng được review và thu hồi định kỳ. | 🟠 Cao | Kiểm tra access review. |
| ☐ | `SEC-09` | Nhật ký | Nhật ký truy cập | Lưu ai đã xem, tải, sửa, publish, xóa dữ liệu quan trọng. | 🔴 Bắt buộc | Kiểm tra audit log. |

## 11. Cổng chất lượng Bạc → Vàng

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `G2-01` | Cổng chất lượng 2 | Đạt ngưỡng chất lượng | Dataset chỉ lên Vàng khi đáp ứng ngưỡng DQ đã cấu hình. | 🔴 Bắt buộc | Thử dataset không đạt ngưỡng. |
| ☐ | `G2-02` | Cổng chất lượng 2 | Schema hợp lệ | Toàn bộ dữ liệu/nhãn phải phù hợp schema phiên bản được phê duyệt. | 🔴 Bắt buộc | Kiểm tra validation report. |
| ☐ | `G2-03` | Cổng chất lượng 2 | Đã review nhãn | Dữ liệu có nhãn phải đạt yêu cầu review/HITL theo chính sách. | 🟠 Cao | Kiểm tra approval statistics. |
| ☐ | `G2-04` | Cổng chất lượng 2 | Không còn lỗi nghiêm trọng | Không còn lỗi Critical/Blocker chưa xử lý. | 🔴 Bắt buộc | Kiểm tra issue list. |
| ☐ | `G2-05` | Cổng chất lượng 2 | Chủ sở hữu phê duyệt | Dataset Vàng cần owner/steward phê duyệt hoặc quy trình tương đương. | 🟠 Cao | Kiểm tra approval log. |

## 12. Vùng Vàng - dữ liệu tin cậy

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `GLD-01` | Dataset tin cậy | Trạng thái được phê duyệt | Dataset Vàng phải có trạng thái rõ: Đã duyệt/Đạt chuẩn/Tin cậy. | 🔴 Bắt buộc | Kiểm tra status. |
| ☐ | `GLD-02` | Dataset tin cậy | Phiên bản bất biến | Version đã duyệt không bị sửa trực tiếp; thay đổi tạo version mới. | 🔴 Bắt buộc | Thử chỉnh sửa version published. |
| ☐ | `GLD-03` | Dataset tin cậy | Hồ sơ chất lượng đi kèm | Có quality score, report, rule version và thời điểm đánh giá. | 🟠 Cao | Kiểm tra hồ sơ quality. |
| ☐ | `GLD-04` | Dataset tin cậy | Lineage đầy đủ | Có thể truy về Silver/Bronze và nguồn ban đầu. | 🔴 Bắt buộc | Trace ngược dataset. |
| ☐ | `GLD-05` | Dataset tin cậy | Mức bảo mật độc lập | Vàng chỉ thể hiện độ tin cậy; quyền truy cập vẫn phụ thuộc classification/policy. | 🔴 Bắt buộc | Kiểm tra dataset Gold Restricted. |

## 13. Quản trị dataset AI

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `AI-01` | Gán nhãn | Schema nhãn | Có taxonomy/schema rõ cho phân loại tài liệu, OCR, layout, KIE... | 🔴 Bắt buộc | Kiểm tra label schema. |
| ☐ | `AI-02` | Gán nhãn | Hướng dẫn gán nhãn | Có guideline, ví dụ và quy tắc xử lý trường hợp biên. | 🟠 Cao | Kiểm tra annotation guideline. |
| ☐ | `AI-03` | Gán nhãn | Theo dõi người/model gán nhãn | Mỗi annotation biết ai/model nào tạo và ai review. | 🟠 Cao | Kiểm tra annotation metadata. |
| ☐ | `AI-04` | Gán nhãn | Lịch sử sửa nhãn | Lưu old/new, người sửa, thời gian và lý do. | 🟠 Cao | Kiểm tra audit annotation. |
| ☐ | `AI-05` | Chia tập | Quản lý Train/Validation/Test | Dataset hỗ trợ split có phiên bản và metadata rõ. | 🔴 Bắt buộc | Kiểm tra split. |
| ☐ | `AI-06` | Chia tập | Có thể tái tạo phép chia | Lưu seed/rule/version để tái tạo split. | 🟠 Cao | Tạo lại split. |
| ☐ | `AI-07` | Chia tập | Ngăn rò rỉ dữ liệu | Ngăn cùng tài liệu/trang/template hoặc dữ liệu quá tương đồng xuất hiện ở nhiều split. | 🔴 Bắt buộc | Kiểm tra leakage rule. |
| ☐ | `AI-08` | Phân bố dữ liệu | Theo dõi phân bố | Theo dõi class/domain/language/template/source và cảnh báo mất cân bằng. | 🟠 Cao | Kiểm tra statistics. |
| ☐ | `AI-09` | Liên kết mô hình | Dataset → Model | Biết model/training run nào sử dụng dataset/version nào. | 🟠 Cao | Kiểm tra experiment/model lineage. |
| ☐ | `AI-10` | Liên kết mô hình | Model → Dataset | Từ model có thể truy ngược dataset, split, schema, pipeline đã dùng. | 🟠 Cao | Trace model provenance. |

## 14. Quản trị dữ liệu tổng hợp

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `SYN-01` | Dữ liệu tổng hợp | Đánh dấu nguồn tổng hợp | Synthetic/Augmented phải được phân biệt rõ với dữ liệu thật. | 🔴 Bắt buộc | Kiểm tra origin metadata. |
| ☐ | `SYN-02` | Dữ liệu tổng hợp | Truy vết bộ sinh | Lưu phiên bản bộ sinh, template, model, prompt/cấu hình và seed khi áp dụng. | 🟠 Cao | Trace một mẫu synthetic. |
| ☐ | `SYN-03` | Dữ liệu tổng hợp | Độ đúng ground truth | Ground truth phải đồng bộ với nội dung/layout thực tế được sinh ra. | 🔴 Bắt buộc | Sampling kiểm tra. |
| ☐ | `SYN-04` | Dữ liệu tổng hợp | Cổng chất lượng riêng | Synthetic phải qua quality gate trước khi nhập dataset Vàng/training. | 🟠 Cao | Kiểm tra workflow. |
| ☐ | `SYN-05` | Dữ liệu tổng hợp | Theo dõi tỷ lệ thật/tổng hợp | Theo dõi tỷ lệ synthetic/real theo dataset và split. | 🟡 Trung bình | Kiểm tra thống kê. |

## 15. Phát hành & sản phẩm dữ liệu

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `PUB-01` | Phát hành | Quy trình phát hành | Dataset chỉ được phát hành khi đã qua cổng phê duyệt. | 🔴 Bắt buộc | Kiểm tra publish workflow. |
| ☐ | `PUB-02` | Sản phẩm dữ liệu | Gói sản phẩm dữ liệu | Bản phát hành gồm dữ liệu + metadata + schema + hướng dẫn + quality + license + lineage + policy. | 🟠 Cao | Kiểm tra một dataset published. |
| ☐ | `PUB-03` | Hợp đồng dữ liệu | Quy ước sử dụng dữ liệu | Có mô tả schema, SLA/chất lượng, giới hạn sử dụng và kỳ vọng tương thích. | 🟠 Cao | Kiểm tra data contract. |
| ☐ | `PUB-04` | API/Export | Xuất dữ liệu có kiểm soát | API/export có authentication, authorization, log và phiên bản. | 🔴 Bắt buộc | Kiểm tra API/export. |
| ☐ | `PUB-05` | Phát hành | Khả năng thu hồi/deprecate | Có cơ chế ngừng dùng hoặc thay thế version không còn phù hợp. | 🟠 Cao | Kiểm tra deprecated workflow. |

## 16. Vòng đời & thay đổi

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `LIF-01` | Vòng đời | Trạng thái vòng đời | Có trạng thái Dự thảo → Tiếp nhận → Xử lý → Kiểm tra → Duyệt → Phát hành → Ngừng dùng → Lưu trữ. | 🟠 Cao | Kiểm tra state machine. |
| ☐ | `LIF-02` | Phiên bản | Phiên bản dataset | Mọi thay đổi quan trọng tạo version mới và có changelog. | 🔴 Bắt buộc | Kiểm tra version history. |
| ☐ | `LIF-03` | Phiên bản | Phiên bản schema/rule | Schema, label schema, DQ rule, pipeline có version độc lập. | 🟠 Cao | Kiểm tra registry. |
| ☐ | `LIF-04` | Ảnh hưởng | Phân tích phụ thuộc | Khi sửa/xóa dataset phải biết downstream model/API/dataset nào bị ảnh hưởng. | 🟠 Cao | Kiểm tra dependency graph. |
| ☐ | `LIF-05` | Xóa dữ liệu | Xóa có kiểm soát | Xóa dữ liệu quan trọng phải có quyền, phê duyệt, dependency check và audit. | 🔴 Bắt buộc | Thử delete dataset có dependency. |
| ☐ | `LIF-06` | Sao lưu | Sao lưu và phục hồi | Metadata, lineage và dữ liệu quan trọng có backup/restore được kiểm thử. | 🟠 Cao | Kiểm tra restore test. |

## 17. Audit & giám sát

| ☐ | Mã | Phân hệ | Tiêu chí | Yêu cầu cần đáp ứng | Ưu tiên | Cách kiểm tra / Bằng chứng |
|---|---|---|---|---|---|---|
| ☐ | `AUD-01` | Nhật ký | Audit trail không dễ sửa | Nhật ký thao tác quan trọng phải chống sửa/xóa trái phép hoặc có kiểm soát nghiêm ngặt. | 🔴 Bắt buộc | Kiểm tra quyền và cơ chế lưu log. |
| ☐ | `AUD-02` | Nhật ký | Nội dung audit đầy đủ | Log tối thiểu có ai, làm gì, đối tượng nào, lúc nào, kết quả, old/new khi áp dụng. | 🔴 Bắt buộc | Kiểm tra mẫu audit log. |
| ☐ | `AUD-03` | Giám sát | Dashboard quản trị | Có dashboard owner, trạng thái, chất lượng, mức bảo mật, lỗi, dataset phát hành. | 🟠 Cao | Kiểm tra dashboard. |
| ☐ | `AUD-04` | Giám sát | Cảnh báo sự cố | Có cảnh báo ingest fail, quality fail, unauthorized access, storage/job bất thường. | 🟠 Cao | Kiểm tra alert. |
| ☐ | `AUD-05` | Bằng chứng | Lưu bằng chứng audit | Giữ approval, DQ report, license, access review và log theo thời hạn quy định. | 🟠 Cao | Kiểm tra retention evidence. |
| ☐ | `AUD-06` | Báo cáo | Xuất báo cáo audit | Có thể xuất báo cáo phục vụ kiểm tra định kỳ/nội bộ. | 🟡 Trung bình | Kiểm tra export. |
