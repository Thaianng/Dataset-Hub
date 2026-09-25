"""Hugging Face question/answer rows become editable CVAT annotations."""

import json

import pytest

from storage_api.annotation_auto import qa_jsonl_to_coco
from storage_api.coco_validation import validate_coco
from storage_api.errors import AnnotationValidationError


def test_qa_jsonl_preserves_answer_and_matches_image_basename() -> None:
    answer = '{"ocr": "unclosed", broken text'
    source = json.dumps({
        "id": 334,
        "image": "./images/image_000334.png",
        "problem": "<image>\n What is the LN in the image?",
        "answer": answer,
    }).encode()

    converted = qa_jsonl_to_coco(source)
    document = json.loads(converted)

    assert validate_coco(converted) == {"image_000334.png"}
    assert document["annotations"] == [{
        "id": 1,
        "image_id": 1,
        "category_id": 1,
        "text": answer,
        "document_annotation": {"kind": "qa", "key": "What is the LN in the image?"},
    }]


def test_qa_jsonl_rejects_missing_answers() -> None:
    with pytest.raises(AnnotationValidationError, match="line 1"):
        qa_jsonl_to_coco(b'{"image":"a.png","problem":"question"}')
