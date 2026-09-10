"""YOLO archive conversion preserves class names and normalized detection geometry."""
import pytest
from storage_api.archive_review_yolo import class_names, yolo_annotations


def test_yolo_class_mapping_and_bbox() -> None:
    names = class_names(b'nc: 2\nnames: [Name, Experience]\n', 'data.yaml')
    labels = yolo_annotations(b'1 0.5 0.25 0.2 0.1\n', 'train/labels/page.txt', 1000, 2000, names)
    assert labels[0]['category_id'] == 2
    assert labels[0]['bbox'] == [400, 400, 200, 200]
    assert yolo_annotations(b'', 'empty.txt', 1000, 2000, names) == []


@pytest.mark.parametrize('content', [b'2 0.5 0.5 0.2 0.2', b'0 nan 0.5 0.2 0.2', b'0 0.5 0.5 0.2 0.2 0.8', b'0 0.5 0.5 -0.2 0.2'])
def test_invalid_yolo_is_rejected(content: bytes) -> None:
    with pytest.raises(ValueError):
        yolo_annotations(content, 'labels/page.txt', 1000, 2000, {0:'Name'})


def test_yaml_dictionary_names() -> None:
    assert class_names(b'names: {0: Name, 1: Experience}', 'data.yaml') == {0:'Name',1:'Experience'}
