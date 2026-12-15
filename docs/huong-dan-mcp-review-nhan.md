# Nhờ Claude rà nhãn Dataset Hub qua MCP

Dataset Hub có sẵn một MCP server tại `https://datahub.vts-ai.space/v1/mcp`. Khi gắn vào Claude,
Claude xem được ảnh và nhãn của các job CVAT, rồi trả lại danh sách lỗi kèm link mở đúng frame để sửa.

MCP server **chỉ đọc**. Claude không sửa nhãn, không chuyển trạng thái job, không xoá gì. Việc sửa
nhãn vẫn do người làm trong CVAT.

## 1. Cài đặt (làm một lần)

1. Lấy API key cá nhân trong **Tài khoản → Dataset Hub User → API key**. Key có dạng `dh_...`.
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

## 3. Lưu ý

- **Claude vẫn có thể sai.** Chỗ nào không chắc, Claude được dặn ghi "uncertain". Coi kết quả là
  gợi ý để người kiểm lại, không phải quyết định nghiệm thu.
- **Chi phí.** Mỗi ảnh tốn khoảng 1.500–2.500 token, cộng thêm mỗi lần phóng to. Một job vài chục ảnh
  thì ổn. Không nên giao hàng nghìn ảnh trong một cuộc trò chuyện; chia theo job.
- **Dữ liệu.** Ảnh sẽ được gửi lên Anthropic để Claude xem. Không dùng với dữ liệu mà hợp đồng hoặc
  quy định cấm đưa ra ngoài. Với tài khoản cá nhân, nên tắt tuỳ chọn cho phép dùng dữ liệu để cải thiện mô hình.
- **Dùng key của chính mình.** Không chia sẻ API key và không dùng admin key.

## 4. Danh sách tool (dành cho người tích hợp)

| Tool | Việc làm |
|---|---|
| `get_job` | Thông tin job CVAT và mọi ảnh trong job: frame, `content_sha256`, link CVAT |
| `view_image` | Ảnh đã xoay đúng chiều, có vẽ khung đánh số; `crop_annotation=n` để phóng to một khung |
| `get_labels` | Nhãn của một ảnh, đánh số khớp với `view_image`, kèm người lưu và trạng thái duyệt |
| `find_datasets` | Tìm dataset theo tên |
| `list_images` | Liệt kê ảnh của dataset |
| `search_labels` | Tìm ảnh theo loại nhãn hoặc theo chữ trong nhãn |

Giao thức: MCP Streamable HTTP ở dạng stateless. Mỗi JSON-RPC request là một `POST /v1/mcp` và nhận
về một JSON. Xác thực và phân quyền giống hệt REST API `/v1`. Code nằm ở
`cvat/cvat/apps/dataset_hub/storage_api/routers/mcp.py`.
