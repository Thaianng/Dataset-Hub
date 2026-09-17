# Hướng dẫn Dataset Hub CLI

Dataset Hub CLI hiện tại là phiên bản **0.1.6**. CLI chạy được từ máy khác và
không cần tải source code của Dataset Hub.

## 1. Yêu cầu

- Python 3.11 trở lên.
- Máy người dùng truy cập được địa chỉ Dataset Hub.
- Tài khoản User Hub hoặc Admin Hub có API key.
- Annotator không có API key và không sử dụng CLI.

API key được cấp trong **Tài khoản → Dataset Hub User → API key**. Key chỉ hiển
thị một lần; nếu mất, admin cần cấp key mới.

```bash
export DATASET_HUB_URL="http://10.0.12.222:8086"
export DATASET_HUB_API_KEY="dh_xxxxxxxxxxxxxxxxx"
```

API key dùng cho CLI độc lập với mật khẩu Viettel SSO. Đổi mật khẩu SSO không
làm API key mất hiệu lực.

## 2. Cài đặt CLI

Tạo môi trường Python riêng:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

Có thể tải wheel bằng nút **Profile → Tải CLI** trên giao diện, hoặc tải bằng
API key:

```bash
curl -fL \
  -H "X-API-Key: ${DATASET_HUB_API_KEY}" \
  -o dataset_hub_cli-0.1.6-py3-none-any.whl \
  "${DATASET_HUB_URL}/v1/client/python"
```

Cài wheel và kiểm tra hai command:

```bash
python -m pip install ./dataset_hub_cli-0.1.6-py3-none-any.whl
dataset-hub --help
dataset-hub-register --help
```

## 3. Tạo dataset

Sinh một UUID:

```bash
export DATASET_ID="$(python -c 'import uuid; print(uuid.uuid4())')"
```

Đăng ký dataset:

```bash
dataset-hub-register \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  --slug "team/custom-samples" \
  --pretty-name "Custom Samples" \
  --max-attempts 5
```

`slug` là định danh bền và duy nhất. Nên dùng dạng `<đơn-vị>/<tên-dataset>`, ví
dụ `ocr/hoa-don`, `kie/agribank-forms` hoặc `document/layout-v1`. Không dùng
cùng một slug cho hai dataset khác nhau.

Lệnh đăng ký có thể chạy lại khi UUID, slug và tên vẫn trùng khớp. Nếu dataset
được tạo trên UI, lấy UUID của dataset đó và bỏ qua bước đăng ký.

## 4. Upload chỉ có ảnh

Cấu trúc ví dụ:

```text
images/
├── image_0001.jpg
├── image_0002.png
└── nested/
    └── image_0003.webp
```

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  update \
  --images ./images
```

CLI mặc định dùng 500 file mỗi batch, 8 upload song song, tối đa 5 lần thử và
buffer 8 MiB. Checkpoint SQLite nằm cạnh thư mục ảnh. Khi mất mạng, chạy lại
cùng command và đường dẫn để tiếp tục. Backend khử trùng nội dung bằng SHA-256.

## 5. Upload ảnh và COCO JSON

Cấu trúc:

```text
dataset/
├── images/
│   ├── image_0001.jpg
│   └── image_0002.jpg
└── instances.json
```

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  update \
  --images ./dataset/images \
  --labels ./dataset/instances.json \
  --label-format coco \
  --task object-detection
```

Ví dụ COCO tối thiểu:

```json
{
  "images": [
    {
      "id": 1,
      "file_name": "image_0001.jpg",
      "width": 1920,
      "height": 1080
    }
  ],
  "categories": [
    {
      "id": 1,
      "name": "table"
    }
  ],
  "annotations": [
    {
      "id": 1,
      "image_id": 1,
      "category_id": 1,
      "bbox": [100, 120, 500, 300],
      "area": 150000,
      "iscrowd": 0
    }
  ]
}
```

Trong COCO, `bbox` dùng tọa độ pixel theo dạng `[x, y, width, height]`.

## 6. Custom với hai thư mục images và labels

Cấu trúc:

```text
dataset/
├── images/
│   ├── document_001.jpg
│   └── document_002.jpg
└── labels/
    ├── document_001.labels.json
    └── document_002.labels.json
```

Tên tương đối của ảnh và nhãn phải trùng phần stem:

```text
images/folder/a.jpg
labels/folder/a.labels.json
```

Nhãn Custom có dạng:

```json
{
  "pages": {
    "0": {
      "boxes": [
        {
          "bbox": [100, 200, 900, 950],
          "label": "table",
          "content": "<table><tr><td>Nội dung</td></tr></table>"
        }
      ]
    }
  }
}
```

`bbox` Custom dùng `[left, top, right, bottom]`, chuẩn hóa trong khoảng
`0–1000`.

Kiểm tra toàn bộ đầu vào mà chưa upload:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --dataset-id "${DATASET_ID}" \
  update \
  --images ./dataset/images \
  --labels ./dataset/labels \
  --label-format custom \
  --dry-run
```

Upload thật:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  update \
  --images ./dataset/images \
  --labels ./dataset/labels \
  --label-format custom
```

Nếu một JSON chứa nhiều page nhưng chỉ ứng với một ảnh, chọn rõ page:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  update \
  --images ./dataset/images \
  --labels ./dataset/labels \
  --label-format custom \
  --custom-page 0
```

## 7. Custom với mỗi folder là một tài liệu nhiều trang

Đây là cấu trúc phù hợp với thư mục `example` hiện tại:

```text
example/
├── sample_000001/
│   ├── document.labels.json
│   ├── document_page_0001.png
│   ├── document_page_0002.png
│   └── document_page_0003.png
└── sample_000002/
    ├── invoice.labels.json
    ├── invoice_page_0001.jpg
    └── invoice_page_0002.jpg
```

Quy tắc ghép trang:

```text
JSON page "0" → document_page_0001.png
JSON page "1" → document_page_0002.png
JSON page "2" → document_page_0003.png
```

Kiểm tra trước:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --dataset-id "${DATASET_ID}" \
  update \
  --label-format custom \
  --samples ./example \
  --dry-run
```

Upload thật:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  update \
  --label-format custom \
  --samples ./example
```

CLI sẽ:

- Quét đệ quy toàn bộ folder.
- Giữ cấu trúc thư mục, document ID, đường dẫn nhãn và thứ tự trang.
- Chuyển tọa độ `0–1000` sang pixel.
- Chuyển Custom sang COCO canonical.
- Chia nhãn mặc định thành các shard 1.000 ảnh.
- Upload tối đa 4 shard nhãn song song.
- Chặn trước khi upload nếu thiếu hoặc ghép nhầm trang.

Không cần truyền `--annotation-shard-size` trong trường hợp thông thường.

## 8. Dataset lớn

Các giá trị mặc định:

```text
--batch-size 500
--concurrency 8
--max-attempts 5
--chunk-size-mib 8
--annotation-shard-size 1000
```

Ví dụ tăng mức song song:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  update \
  --label-format custom \
  --samples ./example \
  --batch-size 1000 \
  --concurrency 16
```

Không nên tăng concurrency quá cao nếu máy upload hoặc đường truyền yếu.

## 9. Cập nhật bản đang làm

Upload thêm hoặc thay ảnh:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  update \
  --images ./new-images
```

Nếu tên logic đã tồn tại, ảnh mới thay nội dung ảnh trong bản đang làm. Các
phiên bản đã đóng băng không bị sửa.

Xóa ảnh khỏi bản đang làm bằng SHA-256:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  update \
  --remove "<content-sha256>"
```

Có thể truyền `--remove` nhiều lần. Upload chỉ cập nhật **Bản đang làm**. Muốn
tạo phiên bản bất biến, vào tab **Phiên bản** trên UI và đóng băng phiên bản.

## 10. Tiếp tục update bị gián đoạn

Nếu backend trả về `update_id`:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  resume \
  --update-id "<UPDATE_ID>"
```

## 11. So sánh phiên bản

So sánh hai phiên bản:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  diff \
  --before "v1.0.0" \
  --after "v2.0.0"
```

So sánh một phiên bản với bản đang làm:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  diff \
  --before "v1.0.0"
```

## 12. Định dạng nhãn

| Định dạng | Backend lưu | High-level CLI | Sang CVAT hiện tại |
| --- | ---: | ---: | ---: |
| COCO JSON | Có | Có | Có |
| Custom JSON `pages/boxes` | Có, chuyển thành COCO | Có | Có |
| YOLO TXT | Có | Chưa có trong `dataset-hub update` | Qua import archive rồi chuyển đổi |
| Pascal VOC XML | Có | Qua API/manifest tầng thấp | Cần chuyển thành COCO |
| Mask PNG | Có | Qua API/manifest tầng thấp | Chưa dùng trực tiếp trong bridge |
| JSONL/NDJSON | Có | Qua API/manifest tầng thấp | Không phải shape CVAT |
| CSV | Có | Qua API/manifest tầng thấp | Không phải shape CVAT |
| Parquet | Có | Có luồng ingest riêng | Tách ảnh/nhãn trước khi sang CVAT |

Với luồng sử dụng hiện tại:

- Dùng COCO cho detection hoặc segmentation chuẩn.
- Dùng Custom cho OCR, layout, KIE, nội dung HTML của bảng và tài liệu nhiều trang.
- Dùng YOLO TXT qua wizard ingest URL/archive trên UI.

## 13. Download dataset

Tải bản đang làm về thư mục mặc định `dataset-<dataset-id>`:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  download
```

Chọn thư mục đích:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  download \
  --output ./downloaded-dataset
```

Tải đúng một phiên bản đã đóng băng:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  download \
  --version "v1.0.0" \
  --output ./dataset-v1
```

Kết quả có cấu trúc:

```text
downloaded-dataset/
├── images/
│   └── <giữ nguyên cấu trúc đường dẫn khi upload>
└── annotations/
    └── <annotation-set-id>__<tên-file-nhãn-gốc>
```

Tiền tố annotation set ID tránh ghi đè khi nhiều lần nộp nhãn dùng cùng một
tên file. Khi tải version, CLI chỉ lấy ảnh và annotation set thuộc snapshot đã
đóng băng của version đó. Khi tải bản đang làm, CLI chỉ lấy bộ nhãn đang active,
không kéo toàn bộ lịch sử nhãn đã bị thay thế.

CLI đọc dữ liệu theo từng trang, chỉ giữ một lượng tác vụ giới hạn trong bộ nhớ,
ghi file theo luồng và kiểm tra SHA-256 trước khi đổi file tạm thành file kết
quả. Vì vậy download dataset lớn không phải nạp danh sách một triệu file hoặc
toàn bộ nội dung của từng file vào RAM.

Mặc định download dùng 16 kết nối song song và thử lại tối đa 5 lần. Có thể
điều chỉnh khi cần:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  download \
  --output ./downloaded-dataset \
  --concurrency 8 \
  --max-attempts 5
```
