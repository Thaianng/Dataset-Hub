"""Upload contracts, downloadable examples and honest annotation capabilities."""

import csv
import io
import json
from typing import Annotated, Literal

import pyarrow as arrow
import pyarrow.parquet as parquet
from PIL import Image, UnidentifiedImageError
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, FiniteFloat, JsonValue, TypeAdapter, ValidationError

from storage_api.errors import AnnotationValidationError
from storage_api.normalization_contract import canonical_format

Text = Annotated[str, Field(min_length=1, max_length=60000)]


class Record(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, strict=True)


class EmptyImageCheckpoint(Record):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    file_name: Text
    annotations: list[JsonValue] = Field(max_length=0)


def is_empty_checkpoint(value: JsonValue) -> bool:
    return isinstance(value,dict) and set(value)=={"file_name","annotations"} and isinstance(value["file_name"],str) and value["annotations"]==[]


class ImageText(Record):
    file_name: Text
    text: str = Field(max_length=60000)


class Transcript(Record):
    """Một bản ghi âm, một transcript cho cả file. Chuỗi rỗng = đoạn im lặng/không lời."""
    file_name: Text
    text: str = Field(max_length=60000)


class Classification(Record):
    file_name: Text
    labels: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(min_length=1)


class VisualQA(Record):
    file_name: Text
    question: str = Field(min_length=1, max_length=4096)
    answer: str = Field(max_length=60000)


class Message(Record):
    role: Literal["system", "user", "assistant"]
    content: Text


class Conversation(Record):
    images: list[Text] = Field(min_length=1)
    messages: list[Message] = Field(min_length=2, validation_alias=AliasChoices("messages", "conversations"))


class Retrieval(Record):
    file_name: Text
    query: Text
    relevant: bool


class ImagePair(Record):
    file_name: Text
    target_image: Text


class Feature(Record):
    file_name: Text
    embedding: list[FiniteFloat] = Field(min_length=1)


class DepthMap(Record):
    file_name: Text
    depth_map: list[list[FiniteFloat]] = Field(min_length=1)
    unit: Text
    invalid_value: FiniteFloat


class TextClassification(Record):
    text: Text
    label: Text


class Tokens(Record):
    tokens: list[Text] = Field(min_length=1)
    tags: list[Text] = Field(min_length=1)


class TableQA(Record):
    table: list[list[str]] = Field(min_length=1)
    question: Text
    answer: Text


class QA(Record):
    context: Text
    question: Text
    answers: list[str] = Field(min_length=1)


class Translation(Record):
    source: Text
    target: Text


class Summary(Record):
    text: Text
    summary: Text


class Completion(Record):
    prompt: Text
    completion: Text


class MaskedText(Record):
    text: Text
    target: Text


class TaskContract(BaseModel):
    model_config = ConfigDict(frozen=True)
    description: str
    example_format: str
    canonical_format: str
    example: dict[str, JsonValue]
    schema_: dict[str, JsonValue] = Field(serialization_alias="schema")
    cvat_formats: list[str]
    limitations: str
    rules: list[str]


# The recommended example is also validated by the upload path; never maintain
# independent UI examples that drift away from server requirements.
RECORD_MODELS: dict[str, type[Record]] = {
    "text-recognition": ImageText, "image-classification": Classification,
    "video-classification": Classification,
    "automatic-speech-recognition": Transcript,
    "image-text-to-text": ImageText, "visual-question-answering": VisualQA,
    "visual-document-retrieval": Retrieval, "image-to-image": ImagePair,
    "image-feature-extraction": Feature, "depth-estimation": DepthMap, "text-classification": TextClassification,
    "zero-shot-classification": TextClassification, "token-classification": Tokens,
    "table-question-answering": TableQA, "question-answering": QA,
    "translation": Translation, "text-to-text": Translation, "summarization": Summary,
    "text-generation": Completion, "fill-mask": MaskedText,
}

CVAT_FORMATS: dict[str, list[str]] = {
    "object-detection": ["coco"], "image-segmentation": ["coco"],
    "key-information-extraction": ["coco"], "visual-question-answering": ["coco", "jsonl"],
    "text-recognition": ["coco", "jsonl"], "image-classification": ["coco", "jsonl", "csv"],
}

ATTRIBUTE_RULE = ('Thuộc tính tuỳ ý chỉ nhận qua COCO: khai ở categories[].attributes, ví dụ '
    '{"name":"quality","input_type":"select","values":["clear","blurry"],"default_value":"clear","mutable":true} '
    '(input_type: select, radio, checkbox, number, text; number dùng values=[min,max,step]); gán ở '
    'annotations[].attributes={"quality":"blurry"}. Checkbox là true/false, number là số, còn lại là chuỗi; thiếu '
    'thì lấy default_value. Không dùng tên content và kie_key. Bản ghi JSONL/CSV/Parquet có attributes bị từ chối.')

COCO_RULE = ("Định dạng khuyến nghị là COCO: annotation không có bbox là tag cho cả ảnh, chữ và câu trả lời đặt trong "
    "thuộc tính. Mẫu dưới đây vẫn được nhận nhưng không mang được thuộc tính.")

TEXT_TASKS = frozenset({"text-classification", "token-classification", "table-question-answering",
    "question-answering", "zero-shot-classification", "translation", "summarization",
    "text-generation", "text-to-text", "fill-mask"})

EXAMPLES: dict[str, tuple[str, dict[str, JsonValue]]] = {
    "text-recognition": ("Đọc text trên toàn ảnh line hoặc paragraph đã cắt.", {"file_name": "line.png", "text": "Tiếng Việt có dấu\nGiữ nguyên xuống dòng."}),
    "automatic-speech-recognition": ("Transcript cho toàn bộ một file ghi âm (WAV, MP3, FLAC, M4A, OGG...).", {"file_name": "calls/0001.wav", "text": "Xin chào, tôi cần hỗ trợ về hoá đơn tháng này."}),
    "image-classification": ("Gán một hoặc nhiều lớp cho toàn ảnh.", {"file_name": "image.jpg", "labels": ["cat"]}),
    "video-classification": ("Gán lớp cho một video.", {"file_name": "video.mp4", "labels": ["walking"]}),
    "image-text-to-text": ("Mô tả ảnh bằng text hoặc hội thoại ảnh–text.", {"file_name": "image.jpg", "text": "Một con mèo ngồi bên cửa sổ."}),
    "visual-question-answering": ("Câu hỏi và câu trả lời dựa trên ảnh.", {"file_name": "page.png", "question": "Tổng tiền là bao nhiêu?", "answer": "150.000 VND"}),
    "visual-document-retrieval": ("Đánh dấu tài liệu có phù hợp với truy vấn không.", {"file_name": "page.png", "query": "Hóa đơn tháng 9", "relevant": True}),
    "image-to-image": ("Ghép ảnh đầu vào với ảnh đích.", {"file_name": "input.png", "target_image": "target.png"}),
    "image-feature-extraction": ("Lưu vector đặc trưng của ảnh.", {"file_name": "image.jpg", "embedding": [0.12, 0.34, 0.56]}),
    "text-classification": ("Gán lớp cho một đoạn text.", {"text": "Sản phẩm rất tốt", "label": "positive"}),
    "zero-shot-classification": ("Phân loại text theo lớp mô tả.", {"text": "Giao hàng chậm", "label": "delivery complaint"}),
    "token-classification": ("Gán nhãn cho từng token, ví dụ NER theo BIO.", {"tokens": ["Nguyễn", "An", "ở", "Hà", "Nội"], "tags": ["B-PER", "I-PER", "O", "B-LOC", "I-LOC"]}),
    "table-question-answering": ("Hỏi đáp dựa trên dữ liệu bảng.", {"table": [["Tên", "Số lượng"], ["Bút", "3"]], "question": "Có bao nhiêu bút?", "answer": "3"}),
    "question-answering": ("Hỏi đáp dựa trên đoạn ngữ cảnh.", {"context": "Hà Nội là thủ đô Việt Nam.", "question": "Thủ đô Việt Nam?", "answers": ["Hà Nội"]}),
    "translation": ("Ghép câu nguồn với bản dịch.", {"source": "Xin chào", "target": "Hello"}),
    "text-to-text": ("Ghép text đầu vào với text đầu ra.", {"source": "xin chao", "target": "Xin chào"}),
    "summarization": ("Ghép văn bản với bản tóm tắt.", {"text": "Báo cáo mô tả kết quả kinh doanh trong quý.", "summary": "Kết quả kinh doanh quý."}),
    "text-generation": ("Ghép prompt với câu trả lời mong muốn.", {"prompt": "Viết lời chào", "completion": "Xin chào bạn!"}),
    "fill-mask": ("Điền từ vào vị trí [MASK].", {"text": "Thủ đô Việt Nam là [MASK].", "target": "Hà Nội"}),
}


def task_contract(task: str) -> TaskContract:
    """Describe only the capabilities implemented in this Hub, not upstream CVAT."""
    cvat_formats = CVAT_FORMATS.get(task, [])
    if task not in EXAMPLES and task != "depth-estimation" and task not in CVAT_FORMATS:
        raise AnnotationValidationError(f"Unknown task upload contract: task={task}")
    rules = ["File UTF-8; JSONL có một JSON object trên mỗi dòng.",
             "file_name phải khớp đường dẫn ảnh trong dataset; dùng đường dẫn đầy đủ khi trùng tên.",
             f"Hub chuẩn hoá nhãn thành {canonical_format(task).upper()} và đường dẫn images/<sha256>.<extension>; giữ file nguồn để đối chiếu."]
    rules.append("Chia file nhãn theo shard tối đa 64 MiB để đối chiếu ảnh trước khi upload.")
    if task in TEXT_TASKS:
        rules = ["File UTF-8; mỗi dòng JSONL là một record có đủ trường trong schema.",
                 "Không cần ảnh hoặc file_name; có thể upload trực tiếp record text."]
    if task in EXAMPLES:
        description, example = EXAMPLES[task]
        schema = RECORD_MODELS[task].model_json_schema()
        if task in {"image-text-to-text", "visual-question-answering"}:
            schema = TypeAdapter(RECORD_MODELS[task] | Conversation).json_schema()
        example_format = "parquet" if task == "image-feature-extraction" else "jsonl"
    elif task == "depth-estimation":
        description = "Bản đồ độ sâu từng pixel; PNG grayscale 16-bit."
        example = {"file_name": "image.png", "depth_file": "image.png", "unit": "millimeter", "invalid_value": 0}
        schema = {}
        example_format = "mask-png"
        rules.append("PNG nhãn cùng kích thước và cùng stem với ảnh; khai đơn vị và giá trị invalid trong metadata.")
    else:
        category = "customer_name" if task == "key-information-extraction" else "object"
        annotation: dict[str, JsonValue] = {"id": 1, "image_id": 1, "category_id": 1}
        if task == "key-information-extraction":
            annotation.update({"bbox": [10, 20, 100, 40], "text": "Nguyễn An", "document_annotation": {"kind": "kie", "key": "customer_name"}})
            annotation["kie_schema"] = {"fields": [{"key": "customer_name", "type": "string", "description": "Họ và tên khách hàng"}]}
            description = "Khoanh vùng thông tin và gán tên trường, giá trị (KIE). Nhãn cũ không có box vẫn được giữ."
            rules.append('Đáp án chung nhiều trang: document_scope={"document_id":"doc-1","image_ids":[1,2]}, document_annotation={"kind":"kie","key":"answer"}, text chứa JSON object đáp án; không thêm bbox. Upload thành file KIE riêng với đủ ảnh của tài liệu; Hub và CVAT hiển thị đáp án chung từ mọi trang.')
            rules.append('Schema KIE lưu trong kie_schema={"fields":[{"key":"customer_name","type":"string","description":"Họ và tên"}]}, hoặc dùng Upload schema khi xem tài liệu. Schema được lưu cùng version nhãn.')
        elif task == "image-segmentation":
            annotation.update({"segmentation": [[10, 20, 110, 20, 100, 60, 10, 60]], "iscrowd": 0})
            description = "Tô vùng đối tượng bằng polygon hoặc mask COCO RLE."
        else:
            annotation["bbox"] = [10, 20, 100, 40]
            description = "Khoanh vùng đối tượng hoặc vùng chữ bằng bounding box; loại vùng nằm ở tên nhãn và thuộc tính."
        example = {"images": [{"id": 1, "file_name": "image.jpg", "width": 160, "height": 100}],
                   "categories": [{"id": 1, "name": category}], "annotations": [annotation]}
        from storage_api.coco_document import CocoDocument
        schema = CocoDocument.model_json_schema()
        example_format = "coco"
        rules.extend(["COCO bbox = [x, y, width, height] theo pixel; gốc ở góc trên trái.",
                      "ID duy nhất; image_id và category_id phải tồn tại; polygon có ít nhất 3 điểm."])
    if task in CVAT_FORMATS:
        if example_format != "coco" and "coco" in CVAT_FORMATS[task]:
            rules.insert(0, COCO_RULE)
        rules.append(ATTRIBUTE_RULE)
    limitations = "Chỉnh sửa, Save và version trong CVAT với định dạng: " + ", ".join(cvat_formats) if cvat_formats else "Nhận file và xem record; chưa có editor và luồng kiểm duyệt cho task này."
    if task == "video-classification":
        limitations = "Catalog có task này; ingest video và editor video chưa được hỗ trợ trên Hub."
    if task == "automatic-speech-recognition":
        rules[1] = "file_name phải khớp tên hoặc đường dẫn file ghi âm trong dataset audio; dùng đường dẫn đầy đủ khi trùng tên."
        rules[2] = "Hub giữ file transcript gốc và chuẩn hoá thành JSONL file_name/text."
        rules.append("CSV cần hai cột file_name và text. text rỗng nghĩa là file không có lời.")
        limitations = "Nghe file và xem transcript trên Hub; chưa có editor transcript và chưa gửi sang CVAT."
    if task in TEXT_TASKS:
        limitations = "Nhập và xem record text; chưa có editor, kiểm duyệt và version dành cho dataset chỉ có text."
    if task == "depth-estimation":
        limitations = "Chuẩn hoá độ sâu thành Parquet với file_name/depth_map/unit/invalid_value; chưa có editor độ sâu."
    if task in {"object-detection","image-segmentation"}:
        rules.append("YOLO và mask PNG cần metadata.class_names; mask cần background_id; archive YOLO cần data.yaml.")
    if task == "token-classification":
        rules.append("tokens và tags có cùng số phần tử; mỗi tag ứng với một token.")
    if task == "image-classification":
        rules.append("labels là mảng tên lớp; OCR, KIE và QA dành riêng cho nhãn tài liệu trong CVAT.")
    if task == "visual-question-answering":
        rules.append("CVAT JSONL dùng file_name/question/answer. Hội thoại images/messages chỉ hỗ trợ nhập và xem record.")
    return TaskContract(description=description, example_format=example_format, canonical_format=canonical_format(task), example=example,
        schema_=schema, cvat_formats=cvat_formats, limitations=limitations, rules=rules)


def validate_records(content: bytes, task: str, annotation_format: str) -> int | None:
    """Validate supported record formats for both preview and commit, with row errors."""
    if annotation_format == "mask-png":
        try:
            with Image.open(io.BytesIO(content)) as image:
                if image.format != "PNG":
                    raise AnnotationValidationError(f"Mask must be an actual PNG: task={task}, detected={image.format}")
                if task == "depth-estimation" and image.mode not in {"I", "I;16"}:
                    raise AnnotationValidationError(f"Depth PNG must be grayscale 16-bit: mode={image.mode}")
                image.verify()
        except (UnidentifiedImageError, OSError, SyntaxError) as error:
            raise AnnotationValidationError(f"Invalid PNG labels: task={task}: {error}") from error
        return None
    model = RECORD_MODELS.get(task)
    if model is None or annotation_format not in {"jsonl", "csv", "parquet"}:
        return None
    try:
        if annotation_format == "jsonl":
            records = (json.loads(line) for line in io.BytesIO(content) if line.strip())
        elif annotation_format == "csv":
            records = list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))
            # CSV cells encode lists as JSON, so multi-label and token data stay typed.
            for record in records:
                for field, value in tuple(record.items()):
                    if field in model.model_fields and model.model_fields[field].annotation not in {str, Text} and isinstance(value, str) and value.startswith("["):
                        record[field] = json.loads(value)
        else:
            records = parquet.read_table(io.BytesIO(content)).to_pylist()
        count = 0
        for index, record in enumerate(records, 1):
            count = index
            try:
                if task in CVAT_FORMATS and is_empty_checkpoint(record):
                    EmptyImageCheckpoint.model_validate(record)
                elif task in {"image-text-to-text", "visual-question-answering"} and isinstance(record, dict) and ("messages" in record or "conversations" in record):
                    Conversation.model_validate(record)
                else:
                    parsed = model.model_validate(record)
                    if isinstance(parsed, DepthMap) and (not parsed.depth_map[0] or any(len(row) != len(parsed.depth_map[0]) for row in parsed.depth_map)):
                        raise AnnotationValidationError(f"depth_map must be a nonempty rectangular matrix: row={index}")
                    if isinstance(parsed, Tokens) and len(parsed.tokens) != len(parsed.tags):
                        raise AnnotationValidationError(f"tokens/tags lengths differ: task={task}, row={index}")
            except ValidationError as error:
                raise AnnotationValidationError(f"Invalid labels: task={task}, format={annotation_format}, row={index}: {error}") from error
        if count == 0:
            raise AnnotationValidationError(f"Empty label file: task={task}, format={annotation_format}")
    except (json.JSONDecodeError, UnicodeDecodeError, arrow.ArrowInvalid) as error:
        raise AnnotationValidationError(f"Cannot parse labels: task={task}, format={annotation_format}: {error}") from error
    return count


def template_bytes(task: str) -> tuple[bytes, str, str]:
    contract = task_contract(task)
    if contract.example_format == "mask-png":
        output = io.BytesIO()
        Image.new("I;16", (160, 100), 1000).save(output, format="PNG")
        return output.getvalue(), "image.png", "image/png"
    if contract.example_format == "parquet":
        output = io.BytesIO()
        parquet.write_table(arrow.Table.from_pylist([contract.example]), output)
        return output.getvalue(), f"{task}.parquet", "application/vnd.apache.parquet"
    if contract.example_format == "coco":
        return json.dumps(contract.example, ensure_ascii=False, indent=2).encode(), f"{task}.json", "application/json"
    return (json.dumps(contract.example, ensure_ascii=False) + "\n").encode(), f"{task}.jsonl", "application/x-ndjson"
