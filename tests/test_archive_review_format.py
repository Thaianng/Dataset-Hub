"""Verify automatic routing without treating unrelated JSON as COCO."""
import json
import pytest
from storage_api.archive_review_format import detect_label_format


def test_yolo_txt_with_config_and_empty_negative_labels() -> None:
    assert detect_label_format([('data.yaml', b''), ('test/labels/page.txt', b'')]) == 'yolo'


@pytest.mark.parametrize('payload,expected', [
    ({'pages': {'0': {'boxes': []}}}, 'custom'),
    ({'images': [], 'annotations': [], 'categories': []}, 'coco'),
])
def test_json_structure_determines_format(payload: dict, expected: str) -> None:
    assert detect_label_format([('labels.json', json.dumps(payload).encode())]) == expected


def test_mixed_formats_and_unknown_json_require_explicit_selection() -> None:
    with pytest.raises(ValueError, match='nhiều định dạng'):
        detect_label_format([('page.txt', b''), ('page.json', b'{"pages":{}}')])
    with pytest.raises(ValueError, match='nhãn JSON'):
        detect_label_format([('metadata.json', b'{"name":"dataset"}')])
