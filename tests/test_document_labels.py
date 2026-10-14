"""Exercise spatial KIE and legacy page fields through native CVAT and restore."""

import json
from pathlib import Path

from PIL import Image
import pytest
from pydantic import ValidationError

from storage_client.custom_labels import custom_to_coco, stream_custom_to_coco
from storage_api.coco_to_labelstudio import CocoDocument
from storage_api.coco_validation import validate_coco
from storage_api.cvat_annotations import CVATDataMeta, CVATFrame, annotations_to_coco, coco_to_annotations
from storage_api.cvat_label_bundle import partition_labels
from storage_api.cvat_content import CVATField
from storage_api.errors import AnnotationValidationError
from storage_client.document_labels import DocumentValue


def test_mixed_custom_roundtrip_and_streaming(tmp_path: Path) -> None:
    images, labels = tmp_path / "images", tmp_path / "labels"
    images.mkdir(); labels.mkdir()
    Image.new("RGB", (100, 200)).save(images / "page.png")
    (labels / "page.json").write_text(json.dumps({"pages": {"0": {
        "boxes": [{"bbox": [0, 0, 100, 100], "label": "Title", "content": "Invoice"},
                  {"label": "invoice_number", "content": "001"}],
        "fields": [{"kind": "kie", "key": "total", "value": "120000"},
                   {"kind": "qa", "key": "Ai là người mua?", "value": "Nguyễn An"}]
    }}}))
    original = custom_to_coco(images, labels, None)
    stream = stream_custom_to_coco(images, labels, None, tmp_path / "shards", 1000)
    assert json.loads(stream.shards[0].read_text()) == original
    stream.sources.connection.close()
    validate_coco(json.dumps(original).encode())
    document = CocoDocument.model_validate(original)
    digest = "a" * 64
    frames = [CVATFrame(name=digest, width=100, height=200)]
    mapping = {"Title": 1, "KIE": 2, "QA": 3}
    attributes = {"Title": 11, "KIE": 12, "QA": 13}
    native = coco_to_annotations([document], {"page.png": digest}, frames, mapping, "key-information-extraction", attributes, {})
    assert len(native.shapes) == 1 and len(native.tags) == 3
    assert native.shapes[0].points == [0, 0, 10, 20]
    assert {DocumentValue.model_validate_json(tag.attributes[0]["value"]).key for tag in native.tags} == {
        "invoice_number", "total", "Ai là người mua?"}
    content, hashes = annotations_to_coco(native, CVATDataMeta(frames=frames, deleted_frames=[]),
        {value: key for key, value in mapping.items()}, {digest}, {mapping[key]: value for key, value in attributes.items()}, {})
    restored = CocoDocument.model_validate_json(content)
    assert hashes == [digest]
    assert all(item.bbox is None for item in restored.annotations if item.document_annotation)
    result = coco_to_annotations([restored], {digest: digest}, frames, mapping, "key-information-extraction", attributes, {})
    assert result.tags == native.tags and result.shapes == native.shapes


def test_invalid_document_values_fail_clearly() -> None:
    with pytest.raises(ValidationError):
        DocumentValue(kind="qa", key=" ", value="answer")
    with pytest.raises(ValidationError):
        DocumentValue(kind="qa", key="question", value=123)


def test_kie_box_save_partition_and_restore_preserve_fields_and_geometry() -> None:
    original = {"images": [{"id": 1, "file_name": "page.png"}], "categories": [{"id": 1, "name": "KIE"}],
        "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [10, 20, 30, 40], "text": "Nguyễn An",
            "document_annotation": {"kind": "kie", "key": "customer_name"}},
            {"id": 2, "image_id": 1, "category_id": 1, "text": "001",
            "document_annotation": {"kind": "kie", "key": "legacy_number"}}]}
    validate_coco(json.dumps(original).encode())
    digest = "b" * 64
    frames = [CVATFrame(name=digest, width=100, height=200)]
    native = coco_to_annotations([CocoDocument.model_validate(original)], {"page.png": digest}, frames,
        {"KIE": 7}, "key-information-extraction", {"KIE": 17}, {})
    assert len(native.shapes) == len(native.tags) == 1
    assert native.shapes[0].points == [10, 20, 40, 60]
    assert DocumentValue.model_validate_json(native.shapes[0].attributes[0]["value"]) == DocumentValue(
        kind="kie", key="customer_name", value="Nguyễn An")
    content, _ = annotations_to_coco(native, CVATDataMeta(frames=frames, deleted_frames=[]), {7: "KIE"}, {digest}, {7: 17}, {})
    validate_coco(content)
    parts = partition_labels(content, ["object-detection", "key-information-extraction"], "object-detection")
    assert json.loads(parts["object-detection"])["annotations"] == []
    saved = CocoDocument.model_validate_json(parts["key-information-extraction"])
    assert saved.annotations[0].bbox == [10, 20, 30, 40]
    assert saved.annotations[0].text == "Nguyễn An"
    assert saved.annotations[0].document_annotation.key == "customer_name"
    restored = coco_to_annotations([saved], {digest: digest}, frames, {"KIE": 7}, "key-information-extraction", {"KIE": 17}, {})
    assert restored.shapes == native.shapes and restored.tags == native.tags
    rotated = native.model_copy(update={"shapes": [native.shapes[0].model_copy(update={"rotation": 10})]})
    content, _ = annotations_to_coco(rotated, CVATDataMeta(frames=frames, deleted_frames=[]), {7: "KIE"}, {digest}, {7: 17}, {})
    restored = coco_to_annotations([CocoDocument.model_validate_json(content)], {digest: digest}, frames,
        {"KIE": 7}, "key-information-extraction", {"KIE": 17}, {})
    assert restored.shapes == rotated.shapes


def test_qa_geometry_is_rejected() -> None:
    content = json.dumps({"images": [{"id": 1, "file_name": "page.png"}], "categories": [{"id": 1, "name": "QA"}],
        "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [10, 20, 30, 40], "text": "42",
            "document_annotation": {"kind": "qa", "key": "Total?"}}]}).encode()
    with pytest.raises(AnnotationValidationError, match="QA.*no geometry"):
        validate_coco(content)


def test_named_fields_share_native_object_content_without_losing_full_keys() -> None:
    key = "F20/Thông tin giấy xác nhận.Số giấy xác nhận"
    digest = "c" * 64
    frames = [CVATFrame(name=digest, width=100, height=200)]
    document = CocoDocument.model_validate({"images": [{"id": 1, "file_name": digest}],
        "categories": [{"id": 1, "name": "KIE"}, {"id": 2, "name": "Table"}],
        "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [10, 20, 30, 40], "text": "GXN-01",
            "document_annotation": {"kind": "kie", "key": key}},
            {"id": 2, "image_id": 1, "category_id": 1, "text": "GXN-02", "document_annotation": {"kind": "kie", "key": key}},
            {"id": 3, "image_id": 1, "category_id": 2, "bbox": [1, 2, 30, 40], "text": "<table>value</table>"}]})
    labels = {"Số giấy xác nhận": 7, "Table": 8}
    attributes = {"Số giấy xác nhận": 17, "Table": 18}
    fields = {"Số giấy xác nhận": CVATField(key=key, attribute_id=27)}
    native = coco_to_annotations([document], {digest: digest}, frames, labels, "object-detection", attributes, fields)
    assert [shape.label_id for shape in native.shapes] == [7, 8]
    assert native.shapes[0].attributes == [{"spec_id": 17, "value": "GXN-01"}, {"spec_id": 27, "value": key}]
    assert len(native.tags) == 1 and native.tags[0].label_id == 7
    content, _ = annotations_to_coco(native, CVATDataMeta(frames=frames, deleted_frames=[]),
        {7: "Số giấy xác nhận", 8: "Table"}, {digest}, {7: 17, 8: 18}, {7: fields["Số giấy xác nhận"]})
    parts = partition_labels(content, ["object-detection", "key-information-extraction"], "object-detection")
    records = json.loads(parts["key-information-extraction"])["annotations"]
    assert len(records) == 2
    assert {record["document_annotation"]["key"] for record in records} == {key}
    assert {record["text"] for record in records} == {"GXN-01", "GXN-02"}
    restored = coco_to_annotations([CocoDocument.model_validate_json(content)], {digest: digest}, frames,
        labels, "object-detection", attributes, fields)
    assert restored.shapes == native.shapes and restored.tags == native.tags
