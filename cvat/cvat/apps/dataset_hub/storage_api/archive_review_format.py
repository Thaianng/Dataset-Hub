"""Identify selected annotation formats; ambiguous inputs require explicit selection."""

import json
from collections.abc import Iterable
from pathlib import PurePosixPath
from typing import Literal


def detect_label_format(labels: Iterable[tuple[str, bytes]]) -> Literal['coco', 'custom', 'yolo']:
    formats: set[str] = set()
    for path, content in labels:
        name = PurePosixPath(path)
        if name.name.lower() in {'data.yaml', 'data.yml'}:
            continue
        if name.suffix.lower() == '.txt':
            formats.add('yolo')
        elif name.suffix.lower() == '.json':
            document = json.loads(content)
            if isinstance(document, dict) and isinstance(document.get('pages'), dict):
                formats.add('custom')
            elif isinstance(document, dict) and all(key in document for key in ('images', 'annotations', 'categories')):
                formats.add('coco')
            else:
                raise ValueError(f'Không nhận diện được nhãn JSON: {path}. Chọn định dạng hoặc bỏ chọn file này.')
        else:
            raise ValueError(f'Không nhận diện được định dạng nhãn: {path}. Chọn định dạng hoặc bỏ chọn file này.')
    if len(formats) > 1:
        raise ValueError('Các file nhãn có nhiều định dạng. Chọn từng nhóm cùng định dạng để nhập.')
    if formats == {'yolo'}:
        return 'yolo'
    if formats == {'custom'}:
        return 'custom'
    return 'coco'
