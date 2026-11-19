"""Exercise canonical conversion and real training-file consumption without API mocks."""

import io
import json
from pathlib import Path
from uuid import uuid4

import pyarrow.parquet as parquet
import pytest
from PIL import Image

from storage_api.annotation_normalize import normalize_annotation
from storage_api.cvat_revert import image_label_document
from storage_api.errors import AnnotationValidationError
from storage_api.normalization_models import NormalizationImage
from storage_api.training_convert import source_documents, split_documents
from storage_api.workspace_models import ImageLabels
from datetime import UTC, datetime

HASH = "a" * 64
IMAGE = NormalizationImage(content_sha256=HASH, width=160, height=100, mime="image/png")


def test_coco_dimensions_must_match_the_image_coordinate_space() -> None:
    content = json.dumps({"images": [{"id": 1, "file_name": "page.png", "width": 100, "height": 160}],
        "categories": [], "annotations": []}).encode()
    with pytest.raises(AnnotationValidationError, match="COCO dimensions differ"):
        normalize_annotation(content, uuid4(), "object-detection", "coco", "labels.json", {},
            {"page.png": HASH}, {HASH: IMAGE})


def test_spatial_sources_keep_coordinates_and_custom_coco_fields() -> None:
    yolo = normalize_annotation(
        b"0 0.5 0.5 0.5 0.4\n",
        uuid4(),
        "object-detection",
        "yolo",
        "page.txt",
        {"class_names": ["text"]},
        {"page": HASH},
        {HASH: IMAGE},
    )
    document = json.loads(yolo.content)
    assert document["images"][0]["file_name"] == f"images/{HASH}.png"
    assert document["annotations"][0]["bbox"] == [40, 30, 80, 40]
    document["annotations"][0]["text"] = "<table><tr><td>Tiếng Việt</td></tr></table>"
    document["images"][0]["document_id"] = "document-1"
    document["license"] = {"name": "internal"}
    converted = normalize_annotation(
        json.dumps(document).encode(),
        uuid4(),
        "object-detection",
        "coco",
        "labels.json",
        {},
        {f"images/{HASH}.png": HASH},
        {HASH: IMAGE},
    )
    assert json.loads(converted.content) == document
    xml = b"<annotation><filename>page.png</filename><size><width>160</width><height>100</height></size><object><name>text</name><bndbox><xmin>40</xmin><ymin>30</ymin><xmax>120</xmax><ymax>70</ymax></bndbox></object></annotation>"
    voc = normalize_annotation(
        xml,
        uuid4(),
        "object-detection",
        "voc-xml",
        "page.xml",
        {},
        {"page.png": HASH},
        {HASH: IMAGE},
    )
    assert json.loads(voc.content)["annotations"][0]["bbox"] == [40, 30, 80, 40]
    with pytest.raises(AnnotationValidationError, match="class_names"):
        normalize_annotation(
            b"0 0.5 0.5 0.5 0.4\n",
            uuid4(),
            "object-detection",
            "yolo",
            "page.txt",
            {},
            {"page": HASH},
            {HASH: IMAGE},
        )


def test_record_normalization_remains_editable_in_cvat() -> None:
    content = {
        "images": [{"id": 1, "file_name": "line.png"}],
        "categories": [{"id": 1, "name": "QA"}],
        "annotations": [
            {
                "id": 1,
                "image_id": 1,
                "category_id": 1,
                "text": "Tiếng Việt\n<table>42</table>",
                "document_annotation": {"kind": "qa", "key": "Câu hỏi?"},
            }
        ],
    }
    result = normalize_annotation(
        json.dumps(content).encode(),
        uuid4(),
        "visual-question-answering",
        "coco",
        "labels.json",
        {},
        {"line.png": HASH},
        {HASH: IMAGE},
    )
    row = json.loads(result.content)
    assert row == {
        "file_name": f"images/{HASH}.png",
        "question": "Câu hỏi?",
        "answer": "Tiếng Việt\n<table>42</table>",
    }
    entry = ImageLabels(
        annotation_set_id=uuid4(),
        task="visual-question-answering",
        source_system="test",
        created_by="test",
        created_at=datetime.now(UTC),
        review_status="accepted",
        annotation_format="jsonl",
        label=row,
    )
    restored = image_label_document(entry, HASH)
    assert restored.annotations[0].text == row["answer"]
    assert restored.annotations[0].document_annotation.key == row["question"]
    csv = b'file_name,labels\nline.png,"[""cat"",""dog""]"\n'
    classification = normalize_annotation(
        csv,
        uuid4(),
        "image-classification",
        "csv",
        "labels.csv",
        {},
        {"line.png": HASH},
        {HASH: IMAGE},
    )
    assert json.loads(classification.content)["labels"] == ["cat", "dog"]


def test_mask_and_depth_conversion_preserve_pixels() -> None:
    image = NormalizationImage(content_sha256=HASH, width=3, height=2, mime="image/png")
    mask = Image.new("L", (3, 2))
    mask.putdata([0, 1, 1, 0, 1, 0])
    output = io.BytesIO()
    mask.save(output, format="PNG")
    normalized = normalize_annotation(
        output.getvalue(),
        uuid4(),
        "image-segmentation",
        "mask-png",
        "page.png",
        {"class_names": ["background", "text"], "background_id": 0},
        {"page": HASH},
        {HASH: image},
    )
    annotation = json.loads(normalized.content)["annotations"][0]
    assert annotation["area"] == 3
    assert annotation["bbox"] == [1, 0, 2, 2]
    assert annotation["segmentation"]["counts"] == [2, 3, 1]
    depth = Image.new("I;16", (3, 2), 1000)
    output = io.BytesIO()
    depth.save(output, format="PNG")
    normalized = normalize_annotation(
        output.getvalue(),
        uuid4(),
        "depth-estimation",
        "mask-png",
        "page.png",
        {"unit": "millimeter", "invalid_value": 0},
        {"page": HASH},
        {HASH: image},
    )
    row = parquet.read_table(io.BytesIO(normalized.content)).to_pylist()[0]
    assert row["depth_map"] == [[1000] * 3] * 2
    assert row["unit"] == "millimeter" and row["file_name"] == f"images/{HASH}.png"


def test_training_keeps_multimodal_records_and_pages_in_same_split(
    tmp_path: Path,
) -> None:
    images = tmp_path / "images"
    images.mkdir()
    paths = []
    for index in range(2):
        path = images / f"{index}.png"
        Image.new("RGB", (160, 100), (index, 0, 0)).save(path)
        paths.append(path)
    annotations = tmp_path / "annotations" / "visual-question-answering"
    annotations.mkdir(parents=True)
    conversation = {
        "images": ["images/0.png", "images/1.png"],
        "messages": [
            {"role": "user", "content": "<image><image>Tổng tiền?"},
            {"role": "assistant", "content": "100"},
        ],
    }
    qa = {"file_name": "images/1.png", "question": "Ngày nào?", "answer": "9/10"}
    (annotations / "labels.jsonl").write_text(
        "\n".join(json.dumps(row) for row in [conversation, qa]), encoding="utf-8"
    )
    documents = source_documents(tmp_path, None)
    assert len(documents) == 1
    samples = next(iter(documents.values()))
    assert samples[0]["images"] == [str(path) for path in paths]
    assert samples[0]["messages"] == conversation["messages"]
    assert samples[1]["messages"][1]["content"] == "9/10"
    split = split_documents(
        list(documents),
        {
            "dataset_id": "test",
            "version": "v1",
            "take_percent": 100,
            "train": 100,
            "val": 0,
            "test": 0,
        },
        42,
    )
    assert len(split["train"]) == 1 and not split["test"] and not split["val"]


def test_legacy_conversations_are_normalized_without_changing_messages() -> None:
    record = {
        "file_name": "line.png",
        "images": ["line.png"],
        "conversations": [
            {"role": "user", "content": "<image>Đọc chữ"},
            {"role": "assistant", "content": "Tiếng Việt"},
        ],
        "source_files": ["original-label.json"],
    }
    normalized = normalize_annotation(
        json.dumps(record, ensure_ascii=False).encode(),
        uuid4(),
        "image-text-to-text",
        "jsonl",
        "labels.jsonl",
        {},
        {"line.png": HASH},
        {HASH: IMAGE},
    )
    canonical = json.loads(normalized.content)
    assert "conversations" not in canonical
    assert canonical["messages"] == record["conversations"]
    assert canonical["source_files"] == record["source_files"]


QUALITY = {"name": "quality", "input_type": "select", "mutable": True, "default_value": "clear", "values": ["clear", "blurry"]}


def coco_with(category: dict, annotation: dict) -> bytes:
    return json.dumps({"images": [{"id": 1, "file_name": "page.png", "width": 160, "height": 100}],
        "categories": [category], "annotations": [{"id": 7, "image_id": 1, "category_id": 1, "bbox": [1, 1, 10, 10], **annotation}]}).encode()


def test_coco_attributes_keep_their_definitions_and_reject_wrong_values() -> None:
    normalized = normalize_annotation(coco_with({"id": 1, "name": "paragraph", "attributes": [QUALITY]}, {"attributes": {"quality": "blurry"}}),
        uuid4(), "object-detection", "coco", "labels.json", {}, {"page.png": HASH}, {HASH: IMAGE})
    assert normalized.metadata["attribute_definitions"] == {"paragraph": [QUALITY]}
    with pytest.raises(AnnotationValidationError, match=r"Annotation 7: Attribute 'quality': 'sharp' is not one of"):
        normalize_annotation(coco_with({"id": 1, "name": "paragraph", "attributes": [QUALITY]}, {"attributes": {"quality": "sharp"}}),
            uuid4(), "object-detection", "coco", "labels.json", {}, {"page.png": HASH}, {HASH: IMAGE})


@pytest.mark.parametrize(("annotation_format", "content"), [
    ("jsonl", b'{"file_name": "page.png", "labels": ["invoice"], "attributes": {"invoice": {"language": "en"}}}\n'),
    ("csv", b'file_name,labels,attributes\npage.png,"[""invoice""]","{""invoice"": {""language"": ""en""}}"\n'),
])
def test_record_uploads_cannot_carry_attributes_without_definitions(annotation_format: str, content: bytes) -> None:
    with pytest.raises(AnnotationValidationError, match=r"row 1 has attributes.*categories\[\]\.attributes"):
        normalize_annotation(content, uuid4(), "image-classification", annotation_format, "labels." + annotation_format, {},
            {"page.png": HASH}, {HASH: IMAGE})


def test_record_uploads_with_an_empty_attributes_column_still_work() -> None:
    normalized = normalize_annotation(b'file_name,labels,attributes\npage.png,"[""invoice""]",\n', uuid4(), "image-classification", "csv",
        "labels.csv", {}, {"page.png": HASH}, {HASH: IMAGE})
    assert json.loads(normalized.content)["labels"] == ["invoice"]
