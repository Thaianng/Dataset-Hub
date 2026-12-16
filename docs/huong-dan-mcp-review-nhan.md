# Nhờ Claude rà nhãn Dataset Hub qua MCP

Dataset Hub có sẵn một MCP server tại `https://datahub.vts-ai.space/v1/mcp`. Khi gắn vào Claude,
Claude xem được ảnh và nhãn của các job CVAT, rồi trả lại danh sách lỗi kèm link mở đúng frame để sửa.
Khi bạn yêu cầu, Claude còn **nhận** hoặc **trả** job đang chờ nghiệm thu thay bạn.

Claude không sửa nhãn và không xoá gì. Việc sửa nhãn vẫn do người làm trong CVAT.

## 1. Cài đặt (làm một lần)

Admin có thể gửi phần cài đặt này cho cả nhóm nghiệm thu: ở tab **Nghiệm thu**, bấm **Gửi hướng dẫn**,
chọn người nhận rồi gửi. Mỗi người nhận một email riêng, gồm link mở đúng bàn nghiệm thu, số job họ đang giữ,
lệnh cài MCP và câu lệnh mẫu lấy số của chính job họ giữ. Email không chứa API key. Mỗi người nhận tính một
email vào hạn mức gửi mail hằng ngày của Hub.

1. Xin admin Hub cấp API key cá nhân (trang **Hồ sơ → Mật khẩu & API key** cũng ghi như vậy). Key có dạng `dh_...`.
   Claude chỉ thấy những dataset mà key của bạn được quyền xem.
2. Gắn vào Claude Code:

   ```bash
   claude mcp add --transport http dataset-hub https://datahub.vts-ai.space/v1/mcp \
     --header "X-API-Key: dh_xxx"
   ```

   Kiểm tra bằng `claude mcp list`. Dòng `dataset-hub` phải báo `✔ Connected`.

   Claude Desktop cũng dùng được: khai báo server dùng HTTP với URL và header `X-API-Key` như trên.
   Riêng connector của claude.ai bản web cần đăng nhập OAuth, nên hiện chưa gắn được.

## 2. Cách dùng

Nói với Claude bằng lời thường, ví dụ:

- `Review job 12345`
- `Rà job 12345 và 12346, chỉ liệt kê ảnh có lỗi`
- `Job 12345 frame 7: số hoá đơn đã nhập đúng chưa?`
- `Trong dataset label-30k, tìm ảnh có nhãn "Số tiền", rà 20 ảnh đầu`
- `Label-30k còn những ảnh nào cần sửa, đang chờ ai?`

Trong Claude Code còn có lệnh dựng sẵn `/mcp__dataset-hub__review_job`. Lệnh này hỏi số job, sau đó
rà lần lượt từng ảnh theo checklist.

Claude sẽ:

1. Lấy danh sách ảnh của job: frame, tên ảnh, annotator, người đang giữ job nghiệm thu.
2. Với từng ảnh, xem ảnh đã xoay đúng chiều như trong CVAT, có vẽ khung đánh số 1..n. Mỗi số ứng với
   một nhãn, gồm loại nhãn, toạ độ khung và thuộc tính chữ.
3. Phóng to từng khung khi cần đọc chữ nhỏ.
4. Trả một bảng lỗi gồm frame, số nhãn, loại nhãn, lỗi và link CVAT. Bấm link là mở đúng frame để sửa.

Claude kiểm tra:

- nhãn có đúng loại không;
- khung có ôm sát đối tượng không (không bị cắt, không quá rộng);
- chữ trong thuộc tính có khớp ảnh từng ký tự không (dấu, số, khoảng trắng);
- có đối tượng nào bị bỏ sót hoặc khung nào bị trùng không.

## 3. Nhận hoặc trả job

Claude chỉ nhận hay trả job khi bạn nói rõ, ví dụ:

- `Review job 12345, nếu không có lỗi thì nhận job`
- `Review job 12345 rồi trả job kèm các lỗi tìm được`
- `Review job 12345 và 12346; job nào sạch thì nhận, job nào có lỗi thì trả`

Nếu chỉ nói `Review job 12345`, Claude chỉ báo lỗi, không động vào trạng thái job.

- **Nhận job:** đánh dấu job hoàn thành, giống như bấm nhận trong CVAT. Nếu nhãn bị sửa sau lúc Claude
  xem, việc nhận job bị từ chối. Khi đó bạn bảo Claude review lại.
- **Trả job:** đưa job về bước kiểm duyệt. Mỗi frame có lỗi được đánh dấu "Không đạt", kèm ghi chú bắt
  đầu bằng "Nghiệm thu: ". Người kiểm duyệt nhận thông báo, giống khi trả job từ bàn nghiệm thu.
- **Ai được làm:** giống bàn nghiệm thu. Bạn phải là admin Hub, hoặc người có quyền sửa dataset đó và
  đã được admin thêm vào nhóm nghiệm thu, và đang giữ job đó. Nếu job đang ở chỗ người khác, nhờ họ
  chuyển job cho bạn trước. Tài khoản của API key cũng phải gắn với tài khoản CVAT. Nếu bị gỡ quyền sửa
  dataset, bạn mất quyền nghiệm thu ngay.
- **Xác nhận trước khi làm:** mỗi lần Claude định nhận hoặc trả job, Claude Code hỏi bạn có cho phép
  không. Đọc ghi chú lỗi rồi mới đồng ý. Đừng bật cho phép luôn với hai tool này.
- **Truy vết:** mọi lần nhận hoặc trả đều được ghi vào nhật ký hệ thống, kèm tên bạn và dấu `via: mcp`.

## 4. Lưu ý

- **Claude vẫn có thể sai.** Chỗ nào không chắc, Claude được dặn ghi "uncertain". Coi kết quả là
  gợi ý để người kiểm lại. Người bấm đồng ý nhận hay trả job vẫn chịu trách nhiệm về quyết định đó.
- **Chi phí.** Mỗi ảnh tốn khoảng 1.500–2.500 token, cộng thêm mỗi lần phóng to. Một job vài chục ảnh
  thì ổn. Không nên giao hàng nghìn ảnh trong một cuộc trò chuyện; chia theo job.
- **Dữ liệu.** Ảnh sẽ được gửi lên Anthropic để Claude xem. Không dùng với dữ liệu mà hợp đồng hoặc
  quy định cấm đưa ra ngoài. Với tài khoản cá nhân, nên tắt tuỳ chọn cho phép dùng dữ liệu để cải thiện mô hình.
- **Dùng key của chính mình.** Không chia sẻ API key và không dùng admin key.

## 5. Danh sách tool (dành cho người tích hợp)

| Tool | Việc làm |
|---|---|
| `get_job` | Thông tin job CVAT và mọi ảnh trong job: frame, `content_sha256`, link CVAT |
| `view_image` | Ảnh đã xoay đúng chiều, có vẽ khung đánh số; `crop_annotation=n` để phóng to một khung |
| `get_labels` | Nhãn của một ảnh, đánh số khớp với `view_image`, kèm người lưu và trạng thái duyệt |
| `find_datasets` | Tìm dataset theo tên |
| `list_images` | Liệt kê ảnh của dataset |
| `search_labels` | Tìm ảnh theo loại nhãn hoặc theo chữ trong nhãn |
| `list_rework` | Các ảnh "Cần sửa" của dataset (khớp số trên trang đối tác), nhóm theo job: đang chờ annotator, reviewer hay nghiệm thu, ai cần làm, lý do |
| `accept_job` | Nhận một job đang nghiệm thu; cần `labels_version` lấy từ `get_job` |
| `return_job` | Trả một job về kiểm duyệt; `problems` là danh sách `{frame, note}` |

Giao thức: MCP Streamable HTTP ở dạng stateless. Mỗi JSON-RPC request là một `POST /v1/mcp` và nhận
về một JSON. Xác thực và phân quyền giống hệt REST API `/v1`. Code nằm ở
`cvat/cvat/apps/dataset_hub/storage_api/routers/mcp.py`.
