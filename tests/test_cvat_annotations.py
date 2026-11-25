"""Exercise the real COCO/CVAT conversion contract, including rejected data."""

import json

import pytest

from storage_api.coco_document import parse_coco_documents
from storage_api.cvat_annotations import (
    CVATAnnotationError, CVATAnnotations, CVATDataMeta, CVATFrame,
    annotations_to_coco, coco_to_shapes, frame_hash,
)

HASH = "a" * 64


def test_detection_roundtrip_keeps_identity_and_coordinates() -> None:
    documents = parse_coco_documents([json.dumps({
        "images": [{"id": 17, "file_name": "nested/page.png"}],
        "categories": [{"id": 5, "name": "table"}],
        "annotations": [{"id": 7, "image_id": 17, "category_id": 5, "bbox": [10, 20, 30, 40]}],
    }).encode()])
    frames = [CVATFrame(name=f"{HASH}.png", width=100, height=100)]
    shapes = coco_to_shapes(documents, {"nested/page.png": HASH}, frames, {"table": 42}, "object-detection", {}, {})
    annotations = CVATAnnotations.model_validate({"version": 1, "shapes": [{**shape, "id": 101 + index} for index, shape in enumerate(shapes)], "tags": [], "tracks": []})
    content, hashes = annotations_to_coco(annotations, CVATDataMeta(frames=frames, deleted_frames=[]), {42: "table"}, {HASH}, {}, {})
    result = json.loads(content)
    assert hashes == [HASH]
    assert result["images"][0]["file_name"] == HASH
    assert result["annotations"][0]["bbox"] == [10, 20, 30, 40]
    assert result["annotations"][0]["cvat_shape_ids"] == [101]
    assert result["categories"] == [{"id": 42, "name": "table"}]


def test_checkpoint_keeps_negative_images_and_excludes_removed_images() -> None:
    frames = [CVATFrame(name=f"{value}.png", width=100, height=100) for value in [HASH, "b" * 64]]
    annotations = CVATAnnotations(version=0, shapes=[], tags=[], tracks=[])
    content, hashes = annotations_to_coco(annotations, CVATDataMeta(frames=frames, deleted_frames=[]), {}, {HASH}, {}, {})
    assert hashes == [HASH]
    assert len(json.loads(content)["images"]) == 1
    assert json.loads(content)["annotations"] == []


def test_multipart_polygon_roundtrip_keeps_one_object() -> None:
    polygons = [[1, 1, 5, 1, 5, 5, 1, 5], [10, 10, 12, 10, 12, 12, 10, 12]]
    documents = parse_coco_documents([json.dumps({
        "images": [{"id": 1, "file_name": "page.png"}],
        "categories": [{"id": 1, "name": "object"}],
        "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "segmentation": polygons}],
    }).encode()])
    frames = [CVATFrame(name=HASH, width=100, height=100)]
    shapes = coco_to_shapes(documents, {"page.png": HASH}, frames, {"object": 2}, "image-segmentation", {}, {})
    annotations = CVATAnnotations.model_validate({"version": 0, "shapes": shapes, "tags": [], "tracks": []})
    content, _ = annotations_to_coco(annotations, CVATDataMeta(frames=frames, deleted_frames=[]), {2: "object"}, {HASH}, {}, {})
    objects = json.loads(content)["annotations"]
    assert len(objects) == 1
    assert objects[0]["segmentation"] == polygons
    assert objects[0]["bbox"] == [1, 1, 11, 11]
    assert objects[0]["area"] == 20


@pytest.mark.parametrize(("bbox", "accepted"), [
    ([10, 20, 30, 1523.0000000000002], True),
    ([-0.0000001, 20, 30, 40], True),
    ([10, 20, 30, 1524], False),
])
def test_float_noise_on_frame_edge_is_clamped(bbox: list[float], accepted: bool) -> None:
    documents = parse_coco_documents([json.dumps({
        "images": [{"id": 1, "file_name": "page.png"}],
        "categories": [{"id": 1, "name": "table"}],
        "annotations": [{"id": 11232, "image_id": 1, "category_id": 1, "bbox": bbox}],
    }).encode()])
    frames = [CVATFrame(name=f"{HASH}.png", width=2286, height=1543)]
    convert = lambda: coco_to_shapes(documents, {"page.png": HASH}, frames, {"table": 1}, "object-detection", {}, {})
    if not accepted:
        with pytest.raises(CVATAnnotationError, match="exceeds frame bounds: id=11232"):
            convert()
        return
    points = convert()[0]["points"]
    assert all(0 <= x <= 2286 for x in points[::2]) and all(0 <= y <= 1543 for y in points[1::2]), points


@pytest.mark.parametrize("name", ["page.png", "../page.jpg", "f" * 63, "z" * 64])
def test_foreign_frame_identity_is_rejected(name: str) -> None:
    with pytest.raises(CVATAnnotationError, match="content identity"):
        frame_hash(name)


def test_unrepresentable_annotations_are_not_silently_dropped() -> None:
    annotations = CVATAnnotations.model_validate({"version": 1, "shapes": [{"type": "invalid-shape", "frame": 0, "label_id": 1, "points": [1, 2, 3, 4], "attributes": []}], "tags": [], "tracks": []})
    with pytest.raises(CVATAnnotationError, match="Unsupported CVAT shape"):
        annotations_to_coco(annotations, CVATDataMeta(frames=[CVATFrame(name=HASH, width=100, height=100)], deleted_frames=[]), {1: "object"}, {HASH}, {}, {})


def test_custom_content_survives_cvat_edit_and_export() -> None:
    text = "<table><tr><td>Tiếng Việt</td></tr></table>"
    documents = parse_coco_documents([json.dumps({
        "images": [{"id": 1, "file_name": "page.png"}], "categories": [{"id": 1, "name": "Table"}],
        "annotations": [{"id": 1, "image_id": 1, "category_id": 1, "bbox": [10, 20, 30, 40], "text": text}],
    }).encode()])
    frames = [CVATFrame(name=HASH, width=100, height=100)]
    shapes = coco_to_shapes(documents, {"page.png": HASH}, frames, {"Table": 2}, "object-detection", {"Table": 7}, {})
    assert shapes[0]["attributes"] == [{"spec_id": 7, "value": text}]
    annotations = CVATAnnotations.model_validate({"version": 1, "tags": [], "tracks": [], "shapes": [
        {**shapes[0], "attributes": [{"spec_id": 7, "value": text + " edited"}]}]})
    content, _ = annotations_to_coco(annotations, CVATDataMeta(frames=frames, deleted_frames=[]), {2: "Table"}, {HASH}, {2: 7}, {})
    assert json.loads(content)["annotations"][0]["text"] == text + " edited"
    with pytest.raises(CVATAnnotationError, match="Unsupported CVAT attribute"):
        annotations_to_coco(annotations, CVATDataMeta(frames=frames, deleted_frames=[]), {2: "Table"}, {HASH}, {}, {})


def test_large_custom_content_survives_cvat_roundtrip() -> None:
    text = "<table>" + "<tr><td>cell</td></tr>" * 1500 + "</table>"
    documents = parse_coco_documents([json.dumps({
        "images": [{"id": 1, "file_name": "page.png"}],
        "categories": [{"id": 1, "name": "Table"}],
        "annotations": [{"id": 1, "image_id": 1, "category_id": 1,
                         "bbox": [10, 20, 30, 40], "text": text}],
    }).encode()])
    frames = [CVATFrame(name=HASH, width=100, height=100)]

    shapes = coco_to_shapes(documents, {"page.png": HASH}, frames,
                            {"Table": 2}, "object-detection", {"Table": 7}, {})
    annotations = CVATAnnotations.model_validate({
        "version": 1, "tags": [], "tracks": [], "shapes": shapes,
    })
    content, _ = annotations_to_coco(
        annotations, CVATDataMeta(frames=frames, deleted_frames=[]),
        {2: "Table"}, {HASH}, {2: 7},
    {})

    assert len(text) > 4096
    assert json.loads(content)["annotations"][0]["text"] == text


@pytest.mark.parametrize("shape_type,points", [
    ("cuboid", [10, 10, 10, 40, 40, 10, 40, 40, 20, 20, 20, 50, 50, 20, 50, 50]),
    ("ellipse", [30, 30, 45, 20]),
    ("polyline", [10, 10, 20, 10]),
    ("points", [10, 10]),
    ("mask", [0, 9, 10, 10, 12, 12]),
    ("rectangle", [10, 10, 40, 40]),
    ("polygon", [10, 10, 40, 10, 40, 40]),
])
def test_native_shape_roundtrip_preserves_geometry_and_state(shape_type: str, points: list[int]) -> None:
    from storage_api.coco_validation import validate_coco

    original = {"type": shape_type, "points": points, "rotation": 0, "group": 5,
                "occluded": True, "outside": False, "z_order": 2}
    frames = [CVATFrame(name=HASH, width=100, height=100)]
    annotations = CVATAnnotations.model_validate({"version": 1, "tags": [], "tracks": [], "shapes": [
        {**original, "id": 123, "frame": 0, "label_id": 1, "attributes": [{"spec_id": 7, "value": "content"}]}]})
    content, _ = annotations_to_coco(annotations, CVATDataMeta(frames=frames, deleted_frames=[]),
                                     {1: "object"}, {HASH}, {1: 7}, {})
    assert validate_coco(content) == {HASH}
    restored = coco_to_shapes(parse_coco_documents([content]), {HASH: HASH}, frames,
                              {"object": 99}, "object-detection", {"object": 88}, {})
    assert len(restored) == 1
    assert {key: restored[0][key] for key in original} == original
    assert restored[0]["label_id"] == 99
    assert restored[0]["attributes"] == [{"spec_id": 88, "value": "content"}]


def test_cuboid_internal_vertex_edit_changes_semantic_hash() -> None:
    from datetime import datetime, timezone
    from uuid import uuid4
    from storage_api.label_semantics import label_content
    from storage_api.workspace_models import ImageLabels

    geometry = {"type": "cuboid", "points": [10, 10, 10, 40, 40, 10, 40, 40, 20, 20, 20, 50, 50, 20, 50, 50],
                "rotation": 0, "group": 0, "occluded": False, "outside": False, "z_order": 0}
    label = ImageLabels(annotation_set_id=uuid4(), task="object-detection", source_system="cvat",
                        created_by="test", created_at=datetime.now(timezone.utc), review_status="pending",
                        annotation_format="coco", label={"annotations": [{"category_name": "object",
                            "bbox": [10, 10, 40, 40], "cvat_geometry": [geometry]}]})
    changed = label.model_copy(update={"label": {"annotations": [{"category_name": "object",
        "bbox": [10, 10, 40, 40], "cvat_geometry": [{**geometry, "points": [*geometry["points"][:8], 21, *geometry["points"][9:]]}]}]}})
    assert label_content([label]) != label_content([changed])


def test_mixed_shape_group_survives_without_merging_objects() -> None:
    frames = [CVATFrame(name=HASH, width=100, height=100)]
    annotations = CVATAnnotations.model_validate({"version": 1, "tags": [], "tracks": [], "shapes": [
        {"type": kind, "points": points, "group": 7, "frame": 0, "label_id": 1, "attributes": []}
        for kind, points in [("rectangle", [10, 10, 30, 30]),
                             ("polygon", [10, 10, 20, 10, 20, 20]),
                             ("polygon", [20, 20, 30, 20, 30, 30])]]})
    content, _ = annotations_to_coco(annotations, CVATDataMeta(frames=frames, deleted_frames=[]), {1: "object"}, {HASH}, {}, {})
    restored = coco_to_shapes(parse_coco_documents([content]), {HASH: HASH}, frames, {"object": 1}, "object-detection", {}, {})
    assert len(restored) == 3
    assert [shape["group"] for shape in restored] == [7, 7, 7]
    assert [shape["type"] for shape in restored] == ["rectangle", "polygon", "polygon"]


def test_mixed_labels_roundtrip_and_deleted_scope() -> None:
    from storage_api.cvat_annotations import coco_to_annotations
    from storage_api.cvat_label_bundle import partition_labels

    documents = parse_coco_documents([json.dumps({
        "images": [{"id": 1, "file_name": "page.png"}],
        "categories": [{"id": 1, "name": "Table"}, {"id": 2, "name": "QA"},
                       {"id": 3, "name": "KIE"}, {"id": 4, "name": "Region"}],
        "annotations": [
            {"id": 1, "image_id": 1, "category_id": 1, "bbox": [1, 2, 30, 40], "text": "<table>original</table>"},
            {"id": 2, "image_id": 1, "category_id": 2, "text": "42", "document_annotation": {"kind": "qa", "key": "Total?"}},
            {"id": 3, "image_id": 1, "category_id": 3, "text": "ABC", "document_annotation": {"kind": "kie", "key": "Name"}},
            {"id": 4, "image_id": 1, "category_id": 4, "segmentation": [[1, 1, 10, 1, 10, 10]]},
        ],
    }).encode()])
    frames = [CVATFrame(name=HASH, width=100, height=100)]
    labels = {"Table": 1, "QA": 2, "KIE": 3, "Region": 4}
    converted = coco_to_annotations(documents, {"page.png": HASH}, frames, labels,
                                    "object-detection", {"Table": 10, "QA": 20, "KIE": 30}, {})
    assert len(converted.shapes) == 2 and len(converted.tags) == 2
    content, _ = annotations_to_coco(converted, CVATDataMeta(frames=frames, deleted_frames=[]),
                                    {value: key for key, value in labels.items()}, {HASH}, {1: 10, 2: 20, 3: 30}, {})
    scopes = ["object-detection", "key-information-extraction", "visual-question-answering", "image-segmentation"]
    parts = partition_labels(content, scopes, "object-detection")
    assert set(parts) == set(scopes)
    assert all(len(json.loads(part)["annotations"]) == 1 for part in parts.values())
    restored = coco_to_annotations(parse_coco_documents(list(parts.values())), {HASH: HASH}, frames,
                                  labels, "object-detection", {"Table": 10, "QA": 20, "KIE": 30}, {})
    assert len(restored.shapes) == 2 and len(restored.tags) == 2
    deleted = converted.model_copy(update={"tags": [tag for tag in converted.tags if tag.label_id != 2]})
    content, _ = annotations_to_coco(deleted, CVATDataMeta(frames=frames, deleted_frames=[]),
                                    {value: key for key, value in labels.items()}, {HASH}, {1: 10, 2: 20, 3: 30}, {})
    parts = partition_labels(content, scopes, "object-detection")
    assert json.loads(parts["visual-question-answering"])["annotations"] == []
    assert sum(len(json.loads(part)["annotations"]) for part in parts.values()) == 3
    mixed_scopes = partition_labels(content, [*scopes, "image-text-to-text"], "object-detection")
    assert mixed_scopes == parts


def test_label_comparison_ignores_storage_task_partition() -> None:
    from datetime import datetime, timezone
    from uuid import uuid4
    from storage_api.label_semantics import label_content
    from storage_api.workspace_models import ImageLabels

    entry = ImageLabels(annotation_set_id=uuid4(), task="object-detection", source_system="test",
        created_by="test", created_at=datetime.now(timezone.utc), review_status="pending",
        annotation_format="coco", label={"annotations": [{"category_name": "QA", "text": "42",
            "document_annotation": {"kind": "qa", "key": "Total?"}}]})
    saved = entry.model_copy(update={"task": "visual-question-answering", "source_system": "cvat"})
    assert label_content([entry]) == label_content([saved])
    edited = saved.model_copy(update={"label": {"annotations": [{"category_name": "QA", "text": "43",
        "document_annotation": {"kind": "qa", "key": "Total?"}}]}})
    assert label_content([entry]) != label_content([edited])
