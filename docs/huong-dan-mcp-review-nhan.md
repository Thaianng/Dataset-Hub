# Nhờ Claude hoặc Codex rà nhãn Dataset Hub qua MCP

Dataset Hub có sẵn một MCP server tại `https://datahub.vts-ai.space/v1/mcp`. Khi gắn vào Claude,
Claude xem được ảnh và nhãn của các job CVAT, rồi trả lại danh sách lỗi kèm link mở đúng frame để sửa.
Khi bạn yêu cầu, Claude còn **nhận** hoặc **trả** job đang chờ nghiệm thu, và **gán hoặc sửa nhãn** của một
frame thay bạn.

Claude chỉ ghi nhãn khi bạn bảo, và chỉ trong phạm vi tài khoản CVAT của bạn được sửa (xem mục 4).

**Codex** của OpenAI dùng được cùng MCP server này, với cùng công cụ và cùng quyền. Cách cài ở bước 4 của
mục 1. Các mục sau viết "Claude" thì Codex cũng vậy, trừ chỗ ghi rõ là của Claude Code.

## 1. Cài đặt (làm một lần)

Admin có thể gửi phần cài đặt này cho cả nhóm nghiệm thu: ở tab **Nghiệm thu**, bấm **Gửi hướng dẫn**,
chọn người nhận rồi gửi. Mỗi người nhận một email riêng, gồm link mở đúng bàn nghiệm thu, số job họ đang giữ,
lệnh cài MCP và câu lệnh mẫu lấy số của chính job họ giữ. Email không chứa API key. Mỗi người nhận tính một
email vào hạn mức gửi mail hằng ngày của Hub.

1. Lấy một trong hai loại key:
   - **Token MCP tạm thời (khuyên dùng).** Mở **Hồ sơ → Mật khẩu & API key**, ở thẻ **Token MCP tạm thời**
     đặt tên gợi nhớ rồi bấm **Tạo token**. Trang hiện sẵn lệnh cài ở bước 2 (và đoạn cấu hình ở bước 3, 4), chép là xong. Token có dạng
     `dhmcp_...`, chỉ hiện một lần, hết hạn sau 7 ngày, chỉ mở được MCP và thu hồi được ngay trên trang đó.
     Mỗi người giữ tối đa 5 token. Thẻ này chỉ hiện với admin Hub, chủ dataset và người có quyền sửa ít nhất
     một dataset; tài khoản annotator không có.
   - **API key cá nhân** `dh_...` do admin Hub cấp, dùng lâu dài.

   Claude hay Codex chỉ thấy những dataset mà key của bạn được quyền xem.
2. Gắn vào **Claude Code** (thay `dhmcp_xxx` bằng token hoặc key của bạn):

   ```bash
   claude mcp add --scope user --transport http dataset-hub https://datahub.vts-ai.space/v1/mcp \
     --header "X-API-Key: dhmcp_xxx"
   ```

   `--scope user` để dùng được ở mọi thư mục. Thiếu nó, server chỉ có trong đúng thư mục nơi bạn chạy lệnh,
   mở Claude Code ở chỗ khác sẽ không thấy `dataset-hub`.

   Mở **phiên Claude Code mới**, rồi kiểm tra bằng `claude mcp list`. Dòng `dataset-hub` phải báo `✔ Connected`.

3. Hoặc gắn vào app **Claude Desktop** (Windows, macOS). `claude mcp add` không cài vào Desktop, và Desktop
   không gửi được header cho server từ xa, nên phải đi qua cầu nối `mcp-remote`:

   - Cài [Node.js](https://nodejs.org) (bản LTS).
   - Trong Claude Desktop mở **Settings → Developer → Edit Config**. File là
     `%APPDATA%\Claude\claude_desktop_config.json` trên Windows,
     `~/Library/Application Support/Claude/claude_desktop_config.json` trên macOS.
   - Dán đoạn sau (nếu file đã có `mcpServers` thì thêm mục `dataset-hub` vào đó):

     ```json
     {
       "mcpServers": {
         "dataset-hub": {
           "command": "npx",
           "args": ["-y", "mcp-remote", "https://datahub.vts-ai.space/v1/mcp", "--header", "X-API-Key:dhmcp_xxx"]
         }
       }
     }
     ```

     Viết `X-API-Key:dhmcp_xxx` liền, không dấu cách: trên Windows dấu cách làm tách sai tham số và mất header.
     Khi tạo token, trang Hồ sơ hiện sẵn đoạn này với token của bạn trong mục "Dùng app Claude Desktop".
   - Thoát hẳn Claude Desktop (cả biểu tượng ở khay hệ thống) rồi mở lại. Biểu tượng công cụ trong ô chat
     phải có `dataset-hub`.

   **claude.ai bản web** cần đăng nhập OAuth nên hiện chưa gắn được.

4. Hoặc gắn vào **Codex** (bản dòng lệnh, extension trong IDE và app ChatGPT trên máy tính dùng chung một file cấu hình):

   - Mở file `~/.codex/config.toml` (Windows: `%USERPROFILE%\.codex\config.toml`). Chưa có thì tạo mới.
   - Dán đoạn sau vào cuối file. Khi tạo token, trang Hồ sơ hiện sẵn đoạn này với token của bạn trong mục "Dùng Codex?".

     ```toml
     [mcp_servers.dataset-hub]
     url = "https://datahub.vts-ai.space/v1/mcp"
     http_headers = { "X-API-Key" = "dhmcp_xxx" }
     ```

   - Mở phiên Codex mới, gõ `/mcp`: phải thấy `dataset-hub` kèm danh sách tool.

   Khi đổi token, sửa ngay trong đoạn cũ. Hai đoạn `[mcp_servers.dataset-hub]` trong một file làm Codex báo lỗi
   cấu hình và không chạy.

   Đừng dùng `codex mcp add`: lệnh đó chỉ gửi token kiểu Bearer, còn Hub đọc header `X-API-Key`, nên sẽ báo 401.

   Chỉ muốn Codex xem, không ghi, thì thêm dòng này vào cuối đoạn trên:

   ```toml
   disabled_tools = ["save_labels", "accept_job", "return_job"]
   ```

### Không thấy dataset-hub hoặc Claude báo không tìm được

| Dấu hiệu | Nguyên nhân thường gặp | Cách sửa |
|---|---|---|
| `claude mcp list` không có `dataset-hub` | Cài ở thư mục khác, không có `--scope user` | `claude mcp remove dataset-hub` rồi cài lại có `--scope user` |
| Đã cài nhưng Claude không có tool | Phiên Claude cũ, chưa nạp server mới | Mở phiên Claude Code mới, hoặc thoát hẳn rồi mở lại Desktop |
| Dùng claude.ai trên trình duyệt hoặc Desktop mà đã chạy `claude mcp add` | Lệnh đó chỉ cài cho Claude Code | Desktop: làm theo bước 3. Web: chưa hỗ trợ |
| `dataset-hub` báo lỗi kết nối hoặc 401 | Token gõ thiếu, đã hết hạn 7 ngày hoặc đã bị thu hồi | Tạo token mới ở trang Hồ sơ rồi cài lại |
| Codex báo lỗi `config.toml` ngay khi mở | File có hai đoạn `[mcp_servers.dataset-hub]` | Xoá đoạn cũ, giữ đoạn có token mới |
| Codex không thấy tool, báo 401 | Cài bằng `codex mcp add`, hoặc token đã hết hạn | Làm theo bước 4 với token còn hạn |
| Desktop báo `npx` không tồn tại | Chưa cài Node.js | Cài Node.js rồi mở lại Desktop |
| Tìm được dataset nhưng không thấy job hay dataset cần | Tài khoản không có quyền xem dataset đó | Nhờ admin hoặc chủ dataset thêm quyền |

Vẫn không được thì gửi admin Hub kết quả `claude mcp list` (che token) và giờ thử. Server ghi lại mọi lần
gọi, nên admin biết được request có tới Hub hay không.

## 2. Cách dùng

Nói với Claude bằng lời thường, ví dụ:

- `Review job 12345`
- `Rà job 12345 và 12346, chỉ liệt kê ảnh có lỗi`
- `Job 12345 frame 7: số hoá đơn đã nhập đúng chưa?`
- `Trong dataset label-30k, tìm ảnh có nhãn "Số tiền", rà 20 ảnh đầu`
- `Label-30k còn những ảnh nào cần sửa, đang chờ ai?`
- `Đang có bao nhiêu ảnh chờ nghiệm thu, tôi còn bao nhiêu?`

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
- **Trả job:** đưa job về bước **Chờ đối tác duyệt**. Mỗi frame có lỗi được đánh dấu "Không đạt", kèm ghi chú bắt
  đầu bằng "Nghiệm thu: ". Reviewer của đối tác nhận thông báo, giống khi trả job từ bàn nghiệm thu.
- **Ai được làm:** giống bàn nghiệm thu. Bạn phải là admin Hub, hoặc người có quyền sửa dataset đó và
  đã được admin thêm vào nhóm nghiệm thu, và đang giữ job đó. Nếu job đang ở chỗ người khác, nhờ họ
  chuyển job cho bạn trước. Tài khoản của API key cũng phải gắn với tài khoản CVAT. Nếu bị gỡ quyền sửa
  dataset, bạn mất quyền nghiệm thu ngay.
- **Xác nhận trước khi làm:** mỗi lần Claude định nhận hoặc trả job, Claude Code hỏi bạn có cho phép
  không. Đọc ghi chú lỗi rồi mới đồng ý. Đừng bật cho phép luôn với hai tool này. Codex cũng hỏi trước khi gọi
  tool ghi, trừ khi bạn đã đặt chế độ tự duyệt.
- **Truy vết:** mọi lần nhận hoặc trả đều được ghi vào nhật ký hệ thống, kèm tên bạn và dấu `via: mcp`.
  Mỗi lần mở ảnh, đọc nhãn hay mở job qua MCP cũng được ghi lại (`mcp.view_image`, `mcp.get_labels`…). Danh sách job
  đã nghiệm thu có cột "Đã xem": số ảnh của job mà người nghiệm thu đã mở qua MCP trước khi nhận.

## 4. Gán hoặc sửa nhãn

Claude dùng hai tool: `get_frame` xem ảnh và nhãn hiện có của một frame (mỗi khung có `id`), rồi `save_labels`
thêm khung mới, sửa khung theo `id` (đổi loại nhãn, toạ độ, thuộc tính) hoặc xoá khung theo `id`. Ví dụ:

- `Job 12345 frame 7: thêm khung "Số tiền" quanh dòng tổng cộng, nhập đúng chữ trong ảnh`
- `Job 12345 frame 7: khung số 3 bị cắt mất chữ, nới ra cho ôm đủ`
- `Job 12345 frame 7: xoá khung số 5 vì trùng với khung số 4`

- **Chỉ khi bạn bảo.** Claude được dặn chỉ ghi đúng những gì bạn yêu cầu và báo lại đã sửa gì. Xoá khung
  phải có lời bảo rõ ràng. Claude Code hỏi bạn trước mỗi lần lưu, giống nhận và trả job.
- **Đúng quyền của bạn trong CVAT.** Việc lưu đi qua đúng đường lưu của trình sửa CVAT, dưới tên tài khoản
  CVAT của bạn. Job của nhóm gán nhãn thì phải là người đang giữ job (hoặc reviewer ở bước chờ đối tác duyệt);
  job đã khoá sprint hay đã phát hành thì không sửa được; tiến độ và trạng thái duyệt frame cập nhật như khi
  sửa tay. Claude không vượt được quyền nào mà bạn không có.
- **Nhãn Claude thêm** được đánh dấu nguồn `auto` trong CVAT. Mỗi lần lưu được ghi nhật ký hệ thống
  (`labels.saved_via_mcp`) kèm số khung thêm, sửa, xoá.
- **Mỗi lần lưu tối đa 200 khung** mỗi loại thao tác, chỉ khung chữ nhật và đa giác.

## 5. Lưu ý

- **Claude vẫn có thể sai.** Chỗ nào không chắc, Claude được dặn ghi "uncertain". Coi kết quả là
  gợi ý để người kiểm lại. Người bấm đồng ý nhận hay trả job vẫn chịu trách nhiệm về quyết định đó.
- **Chi phí.** Mỗi ảnh tốn khoảng 1.500–2.500 token, cộng thêm mỗi lần phóng to. Một job vài chục ảnh
  thì ổn. Không nên giao hàng nghìn ảnh trong một cuộc trò chuyện; chia theo job.
- **Dữ liệu.** Ảnh sẽ được gửi lên Anthropic để Claude xem, hoặc lên OpenAI nếu bạn dùng Codex. Không dùng với dữ liệu mà hợp đồng hoặc
  quy định cấm đưa ra ngoài. Với tài khoản cá nhân, nên tắt tuỳ chọn cho phép dùng dữ liệu để cải thiện mô hình.
- **Dùng key của chính mình.** Không chia sẻ API key hay token và không dùng admin key. Lỡ để lộ token
  thì thu hồi ngay ở trang Hồ sơ.

## 6. Danh sách tool (dành cho người tích hợp)

| Tool | Việc làm |
|---|---|
| `get_job` | Thông tin job CVAT và mọi ảnh trong job: frame, `content_sha256`, link CVAT |
| `view_image` | Ảnh đã xoay đúng chiều, có vẽ khung đánh số; `crop_annotation=n` để phóng to một khung |
| `get_labels` | Nhãn của một ảnh, đánh số khớp với `view_image`, kèm người lưu và trạng thái duyệt |
| `find_datasets` | Tìm dataset theo tên |
| `list_images` | Liệt kê ảnh của dataset |
| `search_labels` | Tìm ảnh theo loại nhãn hoặc theo chữ trong nhãn |
| `list_rework` | Các ảnh "Cần sửa" của dataset (khớp số trên trang đối tác), nhóm theo job: đang chờ annotator, reviewer hay nghiệm thu, ai cần làm, lý do |
| `count_acceptance` | Đếm ảnh đang chờ nghiệm thu và đã nghiệm thu theo dataset (khớp tab Nghiệm thu): mỗi người giữ bao nhiêu job/ảnh, phần chưa giao, phần của bạn (`mine`); bỏ `dataset_id` để đếm mọi dataset bạn đọc được |
| `get_frame` | Ảnh một frame của job với khung đánh số, `id` từng khung, nhãn, toạ độ, thuộc tính, và danh sách nhãn/giá trị thuộc tính job cho phép |
| `save_labels` | Thêm (`add`), sửa theo `id` (`update`) hoặc xoá theo `id` (`delete`) khung của một frame, qua đường lưu của CVAT |
| `accept_job` | Nhận một job đang nghiệm thu; cần `labels_version` lấy từ `get_job` |
| `return_job` | Trả một job về cho đối tác duyệt lại; `problems` là danh sách `{frame, note}` |

Giao thức: MCP Streamable HTTP ở dạng stateless. Mỗi JSON-RPC request là một `POST /v1/mcp` và nhận
về một JSON. Xác thực và phân quyền giống hệt REST API `/v1`; token `dhmcp_` chỉ được gọi `/v1/mcp`.
Code nằm ở `cvat/cvat/apps/dataset_hub/storage_api/routers/mcp.py`, phần ghi nhãn ở
`cvat/cvat/apps/dataset_hub/mcp_labels.py`, token ở `storage_api/mcp_tokens.py`.
