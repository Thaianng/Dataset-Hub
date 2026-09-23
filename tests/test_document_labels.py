"""Exercise Custom -> native CVAT -> checkpoint -> restore for bbox-free KIE/QA."""

import json
from pathlib import Path

from PIL import Image
import pytest
from pydantic import ValidationError

from storage_client.custom_labels import custom_to_coco, stream_custom_to_coco
from storage_api.coco_to_labelstudio import CocoDocument
from storage_api.coco_validation import validate_coco
from storage_api.cvat_annotations import CVATDataMeta, CVATFrame, annotations_to_coco, coco_to_annotations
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
    native = coco_to_annotations([document], {"page.png": digest}, frames, mapping, "key-information-extraction", attributes)
    assert len(native.shapes) == 1 and len(native.tags) == 3
    assert native.shapes[0].points == [0, 0, 10, 20]
    assert {DocumentValue.model_validate_json(tag.attributes[0]["value"]).key for tag in native.tags} == {
        "invoice_number", "total", "Ai là người mua?"}
    content, hashes = annotations_to_coco(native, CVATDataMeta(frames=frames, deleted_frames=[]),
        {value: key for key, value in mapping.items()}, {digest}, {mapping[key]: value for key, value in attributes.items()})
    restored = CocoDocument.model_validate_json(content)
    assert hashes == [digest]
    assert all(item.bbox is None for item in restored.annotations if item.document_annotation)
    result = coco_to_annotations([restored], {digest: digest}, frames, mapping, "key-information-extraction", attributes)
    assert result.tags == native.tags and result.shapes == native.shapes


def test_invalid_document_values_fail_clearly() -> None:
    with pytest.raises(ValidationError):
        DocumentValue(kind="qa", key=" ", value="answer")
    with pytest.raises(ValidationError):
        DocumentValue(kind="qa", key="question", value=123)
