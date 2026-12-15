# Dataset Hub MCP server

MCP server giúp Claude xem ảnh và nhãn trên Dataset Hub để rà soát nhãn.
Server **chỉ đọc**: không sửa nhãn, không đổi trạng thái job, không xoá gì.
Khi phát hiện nhãn sai, người dùng tự sửa trong CVAT theo link mà server trả về.

## Tool

| Tool | Việc làm |
|---|---|
| `find_datasets` | Tìm dataset theo tên, trả `dataset_id` |
| `list_images` | Liệt kê ảnh trong dataset, lọc theo tên file, có phân trang |
| `search_labels` | Tìm ảnh theo loại nhãn hoặc nội dung chữ trong nhãn |
| `get_labels` | Nhãn của một ảnh, đánh số 1..n; người lưu, trạng thái duyệt, link CVAT để sửa |
| `view_image` | Ảnh đã xoay đúng chiều, có vẽ khung đánh số khớp với `get_labels`; `crop_annotation=n` phóng to một khung để đọc chữ nhỏ |

Prompt có sẵn: `review_image_labels`, là checklist rà một ảnh.

## Cài đặt

Cần [uv](https://docs.astral.sh/uv/). Lần chạy đầu, uv tự cài `mcp`, `httpx` và `pillow`.

Lấy API key cá nhân trong **Tài khoản → Dataset Hub User → API key**. Không dùng admin key.

**Claude Code:**

```bash
claude mcp add dataset-hub \
  -e DATASET_HUB_URL=https://datahub.vts-ai.space \
  -e DATASET_HUB_API_KEY=dh_xxx \
  -- uv run --quiet --script /đường/dẫn/tới/tools/dataset-hub-mcp/server.py
```

**Claude Desktop** (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "dataset-hub": {
      "command": "uv",
      "args": ["run", "--quiet", "--script", "/đường/dẫn/tới/tools/dataset-hub-mcp/server.py"],
      "env": {"DATASET_HUB_URL": "https://datahub.vts-ai.space", "DATASET_HUB_API_KEY": "dh_xxx"}
    }
  }
}
```

## Cách dùng

Ví dụ câu lệnh:

> Rà nhãn 20 ảnh đầu của dataset label-30k. Ảnh nào sai thì lập bảng: ảnh, số thứ tự nhãn, lỗi, link CVAT.

Claude chỉ thấy những dataset mà API key của bạn được quyền xem.

## Lưu ý

- **Ảnh gốc hay thumbnail:** server tải ảnh gốc qua presigned URL. Nếu máy không truy cập được kho ảnh, server dùng thumbnail của Hub và ghi rõ `LOW-RES THUMBNAIL`. Khi đó không nên dựa vào thumbnail để chấm chữ nhỏ.
- **Đúng chiều với CVAT:** ảnh được xoay theo EXIF, sau đó theo `image_orientation` của Hub, giống cách Hub và CVAT hiển thị. Vì vậy toạ độ khung khớp với nhãn.
- **Chi phí:** mỗi ảnh tốn token đọc ảnh. Rà vài trăm ảnh thì nên chia đợt.
