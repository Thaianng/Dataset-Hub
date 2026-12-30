# Hướng dẫn Dataset Hub CLI

Dataset Hub CLI hiện tại là phiên bản **0.1.18**. CLI chạy được từ máy khác và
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
  -o dataset_hub_cli-0.1.18-py3-none-any.whl \
  "${DATASET_HUB_URL}/v1/client/python"
```

Cài wheel và kiểm tra hai command:

```bash
python -m pip install ./dataset_hub_cli-0.1.18-py3-none-any.whl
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

Thông tin riêng cho từng trang: đặt file `<tên ảnh>.attrs.json` (một JSON
object) cạnh ảnh trang, ví dụ `document_page_0001.attrs.json`. Nội dung được
gộp vào `attrs` của ảnh đó (tìm được bằng `attrs_contains`), không đưa vào nhãn
COCO. Các khóa `relative_path` và `custom_source` do CLI ghi và luôn được ưu
tiên. Dataset synthetic dùng cơ chế này qua `dataset_hub_tools.push_synthetic`:
đáp án KIE của mẫu (`fields`) và lược đồ dạng kie-result (`schema`: khóa, kiểu,
mô tả) nằm trong `attrs.synthetic` của trang đầu; lược đồ lấy từ
`kie-result/<form>__<sample>.json` nếu dataset có, không thì dựng từ
`fields.json` với mô tả trong `scripts/lift/templates/<form>/schema.descriptions.json`
của data-synthetic (`--templates`, mặc định tìm phía trên `--root`). Mỗi trang
còn có `kie_boxes` (JSON Pointer của trường → các box `[x0, y0, x1, y1]` theo
0-1000, lấy từ `locations` của `fields.json`). Trong trang "Danh sách datasets",
panel KIE hiện đáp án dạng cây (công tắc Schema hiện bảng tên, kiểu, mô tả) và vẽ các
box của trường lên ảnh thay cho box parsing; trường không có vị trí thì không vẽ.

## 7b. Dữ liệu giọng nói (ASR)

Từ CLI 0.1.16, Hub nhận dữ liệu ghi âm kèm transcript cho cả file. Một dataset
chỉ chứa một loại dữ liệu: dataset âm thanh không nhận ảnh và ngược lại.

Đăng ký dataset âm thanh. Khi có `--dataset-task automatic-speech-recognition`,
CLI tự đăng ký dataset với `media_kind=audio`:

```bash
dataset-hub-register \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  --slug "speech/tong-dai" \
  --pretty-name "Ghi âm tổng đài" \
  --max-attempts 5 \
  --dataset-task automatic-speech-recognition
```

Cấu trúc ví dụ:

```text
recordings/
├── call_001.wav
├── calls/
│   └── call_002.mp3
└── transcripts.jsonl
```

`transcripts.jsonl`, mỗi dòng một file ghi âm. `file_name` là đường dẫn tương
đối trong thư mục ghi âm hoặc tên file:

```json
{"file_name": "call_001.wav", "text": "Xin chào, tôi cần hỗ trợ."}
{"file_name": "calls/call_002.mp3", "text": "Cảm ơn bạn."}
```

Có thể dùng CSV với đúng hai cột `file_name,text`. Để `text` rỗng cho file
không có lời.

Kiểm tra file transcript trên máy, chưa gửi gì lên server:

```bash
dataset-hub --api-url "${DATASET_HUB_URL}" --dataset-id "${DATASET_ID}" \
  update --audio ./recordings --labels ./recordings/transcripts.jsonl --dry-run
```

Upload ghi âm và transcript:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  update \
  --audio ./recordings \
  --labels ./recordings/transcripts.jsonl
```

- CLI chỉ quét các đuôi `.wav .mp3 .flac .m4a .aac .ogg .oga .opus .wma .webm`;
  file khác trong thư mục bị bỏ qua.
- Server giải mã thử từng file và đo thời lượng, tần số lấy mẫu, số kênh. File
  không phát được bị cách ly, lý do nằm trong `quarantined`. Khi có file bị cách
  ly, CLI dừng trước bước transcript; sửa hoặc bỏ file đó rồi chạy lại.
- Mỗi file tối đa 512 MiB.
- Chạy lại cùng command thì CLI tiếp tục từ checkpoint, không upload hay nộp
  transcript trùng.

**Sửa transcript:** sửa file rồi upload lại **đúng tên cũ**. Bản mới thay thế
toàn bộ bản đã nộp trước đó với tên ấy, nên file phải chứa đủ mọi bản ghi, không
chỉ các dòng đã sửa. Nếu dataset đã có transcript từ một file khác tên, CLI từ
chối để mỗi file ghi âm không bị gắn hai transcript. Chỉ thêm
`--add-transcripts` khi file mới phủ các file ghi âm khác.

Dữ liệu âm thanh chưa đi qua CVAT, prelabel hay quét PII. Nghe thử và đọc
transcript trong tab Dữ liệu trên giao diện. Khi tải dataset về, file ghi âm
nằm trong `audio/<sha256>.<đuôi>` và transcript nằm trong
`annotations/automatic-speech-recognition/`.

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

**COCO JSON là định dạng chuẩn.** Một file COCO chứa được box, polygon, tag cho
cả ảnh (annotation không có `bbox`) và thuộc tính tuỳ ý; vào CVAT ra đúng các nhãn
và thuộc tính đó, sync ngược về cũng giữ nguyên. Các định dạng khác trong bảng dưới
vẫn được nhận để không làm gãy dữ liệu và script cũ, nhưng muốn có thuộc tính thì
phải dùng COCO.

```json
{
  "images": [{"id": 1, "file_name": "hoa-don-001.png"}],
  "categories": [
    {"id": 1, "name": "paragraph", "attributes": [
      {"name": "quality", "input_type": "select", "mutable": true, "default_value": "clear", "values": ["clear", "blurry"]}
    ]},
    {"id": 2, "name": "invoice"}
  ],
  "annotations": [
    {"id": 1, "image_id": 1, "category_id": 1, "bbox": [20, 30, 100, 150], "attributes": {"quality": "blurry"}},
    {"id": 2, "image_id": 1, "category_id": 2}
  ]
}
```

`input_type` là `select`, `radio`, `checkbox`, `number` hoặc `text`. Giá trị sai
kiểu bị từ chối ngay lúc upload. Không dùng tên thuộc tính `content` và `kie_key`
(Hub dành cho chữ OCR và khoá KIE).

Loại nhãn chung để chọn cho dataset: `object-detection` (cả vùng chữ),
`image-segmentation`, `image-classification`, `text-recognition`,
`key-information-extraction`, `visual-question-answering`, `image-text-to-text`.
Tên cũ `text-detection`, `zero-shot-object-detection` vẫn được nhận và lưu thành
`object-detection`; `zero-shot-image-classification` lưu thành
`image-classification`. Các loại ít dùng khác vẫn nhận qua API nhưng không hiện
trong danh sách chọn.

Hệ thống phân biệt **định dạng đầu vào** và **định dạng lưu để đồng bộ CVAT**.
Custom và YOLO được chuyển sang COCO khi nhập. Việc API chấp nhận lưu một định
dạng không có nghĩa định dạng đó đã có bộ chuyển đổi sang job CVAT.

| Đầu vào | Cấu trúc nhãn | Đường nhập hiện có | Đồng bộ vào CVAT |
| --- | --- | --- | --- |
| COCO JSON | Một hoặc nhiều `.json` có `images`, `categories`, `annotations`; `file_name` khớp ảnh; bbox `[x, y, width, height]` tính bằng pixel | CLI `update --label-format coco`; chọn nhãn COCO trong archive UI | Có, với hình học CVAT hỗ trợ |
| Custom JSON | `*.labels.json` có `pages`; mỗi trang có `boxes` và/hoặc `fields`; ảnh và nhãn cùng tên hoặc mỗi thư mục sample là một tài liệu | CLI `update --label-format custom`; chọn Custom trong archive UI | Có, qua COCO; bbox và trường KIE/QA không bbox |
| YOLO TXT | Mỗi ảnh một `.txt`, mỗi dòng `class_id center_x center_y width height` chuẩn hóa `0–1`; `data.yaml`/`data.yml` khai báo `names` | Archive UI với định dạng YOLO; CLI `update` chưa nhận YOLO trực tiếp | Có, qua COCO; hiện chỉ object detection |
| Pascal VOC XML | Mỗi ảnh một `.xml` chứa bounding box | API upload nhãn tầng thấp | Chưa có chuyển đổi trực tiếp sang job CVAT |
| Mask PNG | Mỗi ảnh một mask `.png` | API upload nhãn tầng thấp | Chưa có chuyển đổi trực tiếp sang job CVAT |
| JSONL/NDJSON | Một file, mỗi dòng một bản ghi JSON; không mang được thuộc tính | API upload nhãn tầng thấp hoặc nguồn ingest phù hợp | Có cho OCR, phân loại và VQA; task khác chưa |
| CSV | Một file bảng, mỗi hàng là một bản ghi | API upload nhãn tầng thấp hoặc nguồn ingest phù hợp | Chưa có chuyển đổi trực tiếp sang job CVAT |
| Transcript ASR (JSONL/CSV) | Mỗi bản ghi `{"file_name", "text"}` cho một file ghi âm | CLI `update --audio … --labels …`; bước Nhãn của wizard tạo dataset | Không; âm thanh không vào CVAT |
| Parquet | Một file bảng Parquet | API upload nhãn tầng thấp hoặc luồng ingest riêng | Chưa có chuyển đổi trực tiếp sang job CVAT |

Với **Custom**, `bbox` dùng `[left, top, right, bottom]` chuẩn hóa `0–1000`.
`boxes[].content` có thể chứa văn bản OCR hoặc HTML bảng. `fields[]` gồm
`kind` (`kie` hoặc `qa`), `key` và `value`; không cần bbox. Nhãn thuộc từng
ảnh/trang, chưa biểu diễn quan hệ IE hoặc một giá trị chung xuyên nhiều trang.
CLI hiện cho chọn task `object-detection`, `key-information-extraction` hoặc
`visual-question-answering` khi dùng Custom.

Khi chọn **loại task**, API còn kiểm tra cặp task–định dạng; danh sách trong
bảng không có nghĩa mọi định dạng dùng được cho mọi task. Để tạo job gán nhãn
trên CVAT hiện tại, dùng COCO, Custom hoặc YOLO theo đúng đường nhập ở trên.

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

Từ CLI 0.1.18, ảnh đã được sửa hướng trên Hub được xoay sẵn khi tải để khớp với
khung nhãn, ảnh khác giữ nguyên từng byte. Kết quả in ra có `rotated_images` là số
ảnh đã xoay. `images_with_conflicting_orientations` khác 0 nghĩa là có ảnh mang hai bộ
nhãn vẽ ở hai hướng khác nhau, khi đó chỉ bộ mới nhất khớp với ảnh. Dữ liệu đã tải bằng
CLI cũ cần tải lại nếu dataset có ảnh được sửa hướng.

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


## 13b. Tải thử một số ảnh kèm nhãn

Từ CLI 0.1.17, lệnh `sample` tải ngẫu nhiên một số ảnh và chỉ nhãn của các ảnh đó,
không phải chờ tải cả dataset. Tài khoản chỉ cần quyền xem dataset:

```bash
dataset-hub \
  --api-url "${DATASET_HUB_URL}" \
  --api-key "${DATASET_HUB_API_KEY}" \
  --dataset-id "${DATASET_ID}" \
  sample --count 50 --output ./sample
```

| Tham số | Ý nghĩa |
| --- | --- |
| `--count` | Số ảnh, mặc định 50, tối đa 1000 |
| `--output` | Thư mục mới hoặc đang trống; mặc định `./dataset-<dataset-id>-sample` |
| `--version` | Lấy từ một phiên bản đã đóng băng; bỏ qua thì lấy bản đang làm |
| `--seed` | Lấy lại đúng bộ ảnh của lần trước bằng số `seed` mà lệnh đã in ra |
| `--include-unlabeled` | Lấy cả ảnh chưa có nhãn; mặc định chỉ lấy ảnh đã có nhãn |

Kết quả:

```text
sample/
├── images/<sha256>.<đuôi file>
├── annotations/<task>/labels.json     (nhãn COCO)
├── annotations/<task>/labels.jsonl    (nhãn các định dạng khác)
└── manifest.json                      (tên gốc của từng ảnh, seed, version)
```

- Nhãn COCO nằm rải ở nhiều file trên Hub được gộp thành một `labels.json` cho mỗi
  task, `file_name` trỏ tới ảnh vừa tải nên dùng được ngay.
- Ảnh từng được sửa hướng trên Hub được xoay sẵn để khớp với khung nhãn.
- Câu trả lời KIE của tài liệu nhiều trang chỉ giữ các trang có trong mẫu;
  `partial_documents` cho biết có bao nhiêu câu trả lời bị thiếu trang.
- Cùng `seed` cho cùng bộ ảnh khi dataset chưa thay đổi. Muốn chắc chắn lặp lại được
  thì dùng thêm `--version`.
- Mỗi lần tải mẫu được ghi vào Nhật ký của dataset.

## KIE và QA không có bbox

### Schema KIE cho toàn dataset

CLI 0.1.18 có thể lưu schema ngay khi dataset chưa có ảnh hoặc nhãn:

```bash
dataset-hub --api-url "$DATASET_HUB_URL" --dataset-id "$DATASET_ID" \
  schema --file ./kie-schema.json --dry-run
dataset-hub --api-url "$DATASET_HUB_URL" --dataset-id "$DATASET_ID" \
  schema --file ./kie-schema.json
```

Schema dùng chung (`kie-schema.json`):

```json
{"fields":[{"key":"ho_ten","type":"string","description":"Họ và tên"}]}
```

Dataset có nhiều biểu mẫu có thể dùng danh mục:

```json
{"schemas":{"tt32-form-a":{"fields":[{"key":"ho_ten","type":"string"}]}}}
```

Nhãn tài liệu khai báo `source_record.schema_id` để chọn schema; có thể thêm
`default` chứa schema dùng chung cho tài liệu không có mã tương ứng. Thiếu cả
schema khớp lẫn `default` thì thao tác báo lỗi, không xuất bản kết quả một phần.
Các kiểu trường: `string`, `boolean`, `list`, `object`, `table`; trường lồng nhau
đặt trong `fields`.

Lệnh `schema` cập nhật schema của nhãn KIE cấp tài liệu hiện có và lưu cấu hình
cho lần upload sau. Nhãn upload đã có `kie_schema` riêng giữ schema riêng đó.
Version mới lưu cả cấu hình; revert khôi phục cấu hình đúng thời điểm chốt.
Tải qua CLI hoặc ZIP có thêm `kie-schemas.json`. Trên giao diện: **Dữ liệu → Schema KIE**.

Schema được upload theo bộ dữ liệu. Có thể dùng schema chung ở cấp dataset, hoặc
đặt `kie_schema` riêng trong từng đáp án KIE của file COCO được upload theo bộ.
Với mỗi ảnh là một mẫu độc lập, `document_scope.image_ids` chỉ chứa ID ảnh đó;
với tài liệu nhiều trang, danh sách này chứa toàn bộ trang của tài liệu. Schema
riêng có ưu tiên hơn schema mặc định khi upload nhãn. Chi tiết ảnh chỉ dùng để
xem đáp án và schema, không có thao tác upload schema riêng lẻ.

### Trường KIE và QA của từng trang

Trong Custom, `boxes` cũ vẫn giữ nguyên. Một box thiếu `bbox` được hiểu là trường KIE:
`label` là tên trường, `content` là giá trị. Có thể dùng `fields` để khai báo rõ KIE/QA:

```json
{"pages":{"0":{"boxes":[],"fields":[
  {"kind":"kie","key":"invoice_number","value":"000123"},
  {"kind":"qa","key":"Tổng tiền là bao nhiêu?","value":"1.200.000 đồng"}
]}}}
```

Các mục này thuộc trang ảnh tương ứng, không có bbox giả. Cùng một trang có thể chứa
cả `boxes` có bbox và `fields`. Đáp án KIE dùng chung nhiều trang được khai báo bằng
`document_scope` trong COCO; không sao chép đáp án thành box của từng trang.

```bash
dataset-hub --api-url "$DATASET_HUB_URL" --api-key "$DATASET_HUB_API_KEY" \
  --dataset-id "$DATASET_ID" update --images "$SOURCE/images" --labels "$SOURCE/labels" \
  --label-format custom --task key-information-extraction
```

Để dùng task QA, thay `--task key-information-extraction` bằng
`--task visual-question-answering`. Trên CVAT, trường KIE nằm trong **Objects**,
câu hỏi nằm trong **QA**. Nhấn **Save** để lưu job và đồng bộ Hub.

Khi tạo job KIE cho ảnh chưa có nhãn, ô **Trường KIE** nhận tên các trường (ví dụ
`so_tien`, `ngay_cap`). Mỗi trường thành một nhãn CVAT có ô nhập giá trị; Hub không tự
tạo nhãn chung `KIE` nữa. Nhãn `OCR` chỉ được tạo cho task text-recognition, nhãn `QA`
chỉ cho task visual-question-answering.
