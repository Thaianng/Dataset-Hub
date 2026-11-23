"""Exercise downloadable templates and real upload/conversion parsers together."""

import csv
import io
import json
from datetime import datetime, UTC
from uuid import uuid4

import pytest

from storage_api.annotation_match import extract_references
from storage_api.coco_validation import validate_coco
from storage_api.cvat_annotations import CVATAnnotations, CVATDataMeta, CVATFrame, annotations_to_coco, coco_to_annotations
from storage_api.cvat_revert import image_label_document
from storage_api.errors import AnnotationValidationError
from storage_api.label_semantics import label_content
from storage_api.task_contracts import EXAMPLES, task_contract, template_bytes, validate_records
from storage_api.workspace_models import ImageLabels


def test_recommended_templates_match_upload_validation() -> None:
    tasks = [*EXAMPLES, 'depth-estimation', 'object-detection', 'image-segmentation', 'key-information-extraction']
    for task in tasks:
        contract = task_contract(task)
        content, _filename, _media_type = template_bytes(task)
        if contract.example_format == 'coco':
            assert validate_coco(content) == {'image.jpg'}
        elif contract.example_format != 'mask-png':
            assert validate_records(content, task, contract.example_format) == 1
        else:
            assert validate_records(content, task, contract.example_format) is None
    with pytest.raises(AnnotationValidationError, match='PNG'):
        validate_records(b'not a PNG', 'depth-estimation', 'mask-png')
    with pytest.raises(AnnotationValidationError, match='row=1'):
        validate_records(b'{"file_name":"line.png","text":123}\n', 'text-recognition', 'jsonl')
    with pytest.raises(AnnotationValidationError, match='tokens/tags'):
        validate_records(b'{"tokens":["A","B"],"tags":["O"]}', 'token-classification', 'jsonl')
    references, reason, supported = extract_references(b'{"file_name":"a.png"}\nINVALID\n', 'jsonl', 'labels.jsonl')
    assert not supported and not references and '2' in reason
    for format in ('jsonl', 'parquet'):
        task = 'image-classification' if format == 'jsonl' else 'image-feature-extraction'
        references, _, supported = extract_references(template_bytes(task)[0], format, 'labels.' + format)
        assert supported and references == {'image.jpg'}


def test_classification_and_vqa_roundtrip_without_geometry() -> None:
    digest = 'a' * 64
    frames = [CVATFrame(name=digest, width=160, height=100)]
    for task, raw in [('image-classification', {'file_name': 'image.jpg', 'labels': ['Invoice']}),
                      ('visual-question-answering', {'file_name': 'image.jpg', 'question': 'Tổng?', 'answer': '150.000đ'})]:
        entry = ImageLabels(annotation_set_id=uuid4(), task=task, annotation_format='jsonl', review_status='accepted', source_system='test', created_by='test', created_at=datetime.now(UTC), label=raw)
        document = image_label_document(entry, digest)
        category = document.categories[0].name
        annotations = coco_to_annotations([document], {digest: digest}, frames, {category: 1}, task, {category: 2}, {})
        assert not annotations.shapes and len(annotations.tags) == 1
        content, hashes = annotations_to_coco(annotations, CVATDataMeta(frames=frames, deleted_frames=[]), {1: category}, {digest}, {1: 2}, {})
        assert hashes == [digest]
        saved = json.loads(content)['annotations'][0]
        normalized = entry.model_copy(update={'annotation_format': 'coco', 'label': {'annotations': [{**saved, 'category_name': category}]}})
        assert label_content([entry]) == label_content([normalized])
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=['file_name', 'labels'])
        writer.writeheader(); writer.writerow({'file_name': 'image.jpg', 'labels': '["Invoice"]'})
        assert validate_records(output.getvalue().encode(), 'image-classification', 'csv') == 1
        assert extract_references(output.getvalue().encode(), 'csv', 'labels.csv')[0] == {'image.jpg'}


def test_cvat_tasks_document_custom_attributes_and_text_tasks_do_not() -> None:
    from storage_api.task_contracts import ATTRIBUTE_RULE, CVAT_FORMATS, task_contract

    assert all(ATTRIBUTE_RULE in task_contract(task).rules for task in CVAT_FORMATS)
    assert ATTRIBUTE_RULE not in task_contract("translation").rules


def test_merged_task_names_are_stored_under_the_general_name() -> None:
    from storage_api.models import AnnotationValidateRequest, DatasetCreateRequest
    from storage_api.task_aliases import TASK_ALIASES
    from uuid import uuid4

    created = DatasetCreateRequest(dataset_id=uuid4(), slug="merged-tasks", pretty_name="Merged tasks",
        task_categories=["text-detection", "object-detection", "zero-shot-image-classification"])
    assert created.task_categories == ["object-detection", "image-classification"]
    request = AnnotationValidateRequest(dataset_id=uuid4(), task="zero-shot-object-detection",
        annotation_format="coco", landing_key="raw/labels.json", original_name="labels.json")
    assert request.task == "object-detection"
    assert not set(TASK_ALIASES) & set(EXAMPLES)
