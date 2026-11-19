"""CVAT → COCO keeps custom label attributes on shapes and tags, and changes nothing else."""

import json
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from storage_api.annotation_normalize import coco_records
from storage_api.cvat_annotations import CVATAnnotationError, CVATAnnotations, CVATDataMeta, CVATFrame, annotations_to_coco
from storage_api.cvat_attributes import label_specs
from storage_api.cvat_client import CVATLabel
from storage_api.cvat_label_bundle import partition_labels
from storage_api.label_semantics import label_content
from storage_api.workspace_models import ImageLabels

HASH = "b" * 64
FRAMES = [CVATFrame(name=HASH, width=200, height=100)]
META = CVATDataMeta(frames=FRAMES, deleted_frames=[])


def attribute(spec_id: int, name: str, input_type: str, default: str, values: list[str], mutable: bool = True) -> dict:
    return {"id": spec_id, "name": name, "mutable": mutable, "input_type": input_type, "default_value": default, "values": values}


LABELS = [
    CVATLabel.model_validate({"id": 1, "name": "paragraph", "type": "rectangle", "color": "#000000", "sublabels": [], "attributes": [
        attribute(10, "content", "text", "", []),
        attribute(11, "quality", "select", "clear", ["clear", "blurry"]),
        attribute(12, "handwritten", "checkbox", "false", ["false"]),
        attribute(13, "angle", "number", "0", ["-90", "90", "1"]),
        attribute(14, "side", "radio", "front", ["front", "back"], mutable=False),
        attribute(15, "note", "text", "", []),
    ]}),
    CVATLabel.model_validate({"id": 2, "name": "table", "type": "any", "color": "#000000", "sublabels": [], "attributes": [
        attribute(20, "content", "text", "", [])]}),
    CVATLabel.model_validate({"id": 3, "name": "invoice", "type": "tag", "color": "#000000", "sublabels": [], "attributes": [
        attribute(30, "language", "select", "vi", ["vi", "en"])]}),
    CVATLabel.model_validate({"id": 4, "name": "OCR", "type": "tag", "color": "#000000", "sublabels": [], "attributes": [
        attribute(40, "content", "text", "", []), attribute(41, "legible", "checkbox", "true", ["true"])]}),
]
NAMES = {label.id: label.name for label in LABELS}
CONTENT = {1: 10, 2: 20, 4: 40}


def convert(shapes: list[dict], tags: list[dict] | None = None, custom: dict | None = None) -> dict:
    annotations = CVATAnnotations.model_validate({"version": 1, "shapes": shapes, "tags": tags or [], "tracks": []})
    content, _ = annotations_to_coco(annotations, META, NAMES, {HASH}, CONTENT, {},
                                     label_specs(LABELS) if custom is None else custom)
    return json.loads(content)


def box(shape_id: int, label_id: int, attributes: list[dict], points: list[float] | None = None, group: int = 0, kind: str = "rectangle") -> dict:
    return {"id": shape_id, "type": kind, "frame": 0, "label_id": label_id, "group": group,
            "points": points or [10, 10, 60, 30], "attributes": attributes}


def test_only_labels_with_custom_attributes_get_specs() -> None:
    assert set(label_specs(LABELS)) == {1, 3, 4}
    assert [definition.name for definition in label_specs(LABELS)[1].values()] == ["quality", "handwritten", "angle", "side", "note"]


def test_labels_without_custom_attributes_serialize_exactly_as_before() -> None:
    shapes = [box(1, 2, [{"spec_id": 20, "value": "<table/>"}])]
    with_specs = convert(shapes)
    without = convert(shapes, custom={})
    table = next(item for item in with_specs["categories"] if item["name"] == "table")
    assert "attributes" not in table and "attributes" not in with_specs["annotations"][0]
    assert with_specs["annotations"] == without["annotations"]


def test_shape_attributes_are_typed_and_defaults_fill_missing_values() -> None:
    document = convert([box(1, 1, [
        {"spec_id": 10, "value": "28/12/2015"}, {"spec_id": 11, "value": "blurry"},
        {"spec_id": 12, "value": "true"}, {"spec_id": 13, "value": "-45"},
    ])])
    annotation = document["annotations"][0]
    assert annotation["text"] == "28/12/2015"
    assert annotation["attributes"] == {"quality": "blurry", "handwritten": True, "angle": -45, "side": "front", "note": ""}
    paragraph = next(item for item in document["categories"] if item["name"] == "paragraph")
    assert [item["name"] for item in paragraph["attributes"]] == ["quality", "handwritten", "angle", "side", "note"]
    assert paragraph["attributes"][3] == {"name": "side", "input_type": "radio", "mutable": False,
                                          "default_value": "front", "values": ["front", "back"]}


def test_invalid_value_names_the_shape_and_attribute() -> None:
    with pytest.raises(CVATAnnotationError, match=r"shape_id=7: Attribute 'quality': 'sharp' is not one of"):
        convert([box(7, 1, [{"spec_id": 11, "value": "sharp"}])])


def test_grouped_polygons_merge_only_with_equal_attributes() -> None:
    left = [10, 10, 40, 10, 40, 40]
    right = [100, 10, 140, 10, 140, 40]
    same = convert([box(1, 1, [{"spec_id": 11, "value": "blurry"}], left, group=5, kind="polygon"),
                    box(2, 1, [{"spec_id": 11, "value": "blurry"}], right, group=5, kind="polygon")])
    assert len(same["annotations"]) == 1 and same["annotations"][0]["attributes"]["quality"] == "blurry"
    differ = convert([box(1, 1, [{"spec_id": 11, "value": "blurry"}], left, group=5, kind="polygon"),
                      box(2, 1, [{"spec_id": 11, "value": "clear"}], right, group=5, kind="polygon")])
    assert [item["attributes"]["quality"] for item in differ["annotations"]] == ["blurry", "clear"]


def test_tags_keep_attributes_through_record_partitions() -> None:
    document = convert([], tags=[
        {"id": 1, "frame": 0, "label_id": 3, "attributes": [{"spec_id": 30, "value": "en"}]},
        {"id": 2, "frame": 0, "label_id": 4, "attributes": [{"spec_id": 40, "value": "Xin chào"}, {"spec_id": 41, "value": "false"}]},
    ])
    classified, ocr = document["annotations"]
    assert classified["label_task"] == "image-classification" and classified["attributes"] == {"language": "en"}
    assert ocr["text"] == "Xin chào" and ocr["attributes"] == {"legible": False}
    parts = partition_labels(json.dumps(document).encode(), ["image-classification", "text-recognition"], "object-detection")
    assert coco_records(parts["image-classification"], "image-classification") == [
        {"file_name": HASH, "labels": ["invoice"], "attributes": {"invoice": {"language": "en"}}}]
    assert coco_records(parts["text-recognition"], "text-recognition") == [
        {"file_name": HASH, "text": "Xin chào", "attributes": {"legible": False}}]


def test_attribute_changes_show_in_comparison_for_coco_and_records_alike() -> None:
    def entry(task: str, annotation_format: str, label: dict) -> ImageLabels:
        return ImageLabels(annotation_set_id=uuid4(), task=task, source_system="cvat", created_by="test",
                           created_at=datetime.now(timezone.utc), review_status="pending",
                           annotation_format=annotation_format, label=label)

    coco = entry("image-classification", "coco", {"annotations": [{"category_name": "invoice", "label_task": "image-classification",
                                                                  "attributes": {"language": "en"}}]})
    record = entry("image-classification", "jsonl", {"file_name": HASH, "labels": ["invoice"], "attributes": {"invoice": {"language": "en"}}})
    edited = entry("image-classification", "jsonl", {"file_name": HASH, "labels": ["invoice"], "attributes": {"invoice": {"language": "vi"}}})
    plain = entry("image-classification", "jsonl", {"file_name": HASH, "labels": ["invoice"]})
    assert label_content([coco]) == label_content([record])
    assert label_content([record]) != label_content([edited])
    assert label_content([record]) != label_content([plain])
