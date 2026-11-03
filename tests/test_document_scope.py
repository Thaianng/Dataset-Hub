"""Document KIE is shared context, never a fabricated page box."""

import json
from pathlib import Path
from threading import Event
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from storage_api.annotation_preview import parse_coco
from storage_api.annotation_normalize import normalize_annotation
from storage_api.coco_to_labelstudio import CocoDocument
from storage_api.coco_validation import validate_coco
from storage_api.comparison_artifacts import coco_rows
from storage_api.cvat_annotations import CVATAnnotationError, CVATDataMeta, CVATFrame, annotations_to_coco, coco_to_annotations
from storage_api.cvat_revert import image_label_document
from storage_api.errors import AnnotationValidationError
from storage_api.live_normalize import selected_content
from storage_api.normalization_models import NormalizationImage
from storage_api.workspace_models import ImageLabels
from storage_api.kie_schema import fill_document_schemas, with_dataset_schemas
from storage_api.cvat_revert import ImageCOCO
from storage_client.kie_schema import KieSchema, parse_dataset_schemas


def document_fixture() -> bytes:
    return json.dumps({
        "images": [{"id": index, "file_name": f"page-{index}.png"} for index in (10, 20, 30)],
        "categories": [{"id": 1, "name": "KIE"}],
        "annotations": [{"id": 1, "image_id": 10, "category_id": 1,
            "text": json.dumps({"patient": {"name": "Example"}, "result": ["A", "B"]}),
            "document_annotation": {"kind": "kie", "key": "answer"},
            "document_scope": {"document_id": "book", "image_ids": [10, 20, 30]}}],
    }).encode()


def test_document_kie_visible_on_every_page_in_preview_and_streaming_index(tmp_path: Path) -> None:
    content = document_fixture()
    validate_coco(content)
    preview = parse_coco(content, None, {"page-20.png"})
    assert len(preview.rows) == 1
    assert len(preview.rows[0].label["annotations"]) == 1
    assert preview.rows[0].label["annotations"][0]["document_scope"]["document_id"] == "book"
    path = tmp_path / "labels.json"
    path.write_bytes(content)
    streamed = list(coco_rows(path, tmp_path / "index.sqlite", Event()))
    assert {row.asset_reference for row in streamed} == {"page-10.png", "page-20.png", "page-30.png"}
    assert all(len(row.label["annotations"]) == 1 for row in streamed)
    assert len(json.loads(content)["annotations"]) == 1


def test_document_schema_survives_normalization_preview_and_page_removal(tmp_path: Path) -> None:
    original = document_fixture()
    schema = KieSchema.model_validate({"fields": [{"key": "patient", "type": "object", "fields": [
        {"key": "name", "type": "string", "description": "Full name as printed"}]}]})
    content = with_dataset_schemas(original, parse_dataset_schemas(schema.model_dump(mode="json")))
    assert "kie_schema" not in json.loads(original)["annotations"][0]
    assert json.loads(content)["annotations"][0]["text"] == json.loads(original)["annotations"][0]["text"]
    references = {f"page-{index}.png": letter * 64 for index, letter in zip((10, 20, 30), "abc", strict=True)}
    normalized = normalize_annotation(content, uuid4(), "key-information-extraction", "coco", "schema.json", {},
        references, {digest: NormalizationImage(content_sha256=digest, width=100, height=100, mime="image/png") for digest in references.values()})
    preview = parse_coco(normalized.content, None, None)
    assert len(preview.rows) == 3
    for row in preview.rows:
        native_context = ImageCOCO.model_validate(row.label)
        assert native_context.annotations[0].kie_schema == schema
    retained = selected_content(content, "coco", references, {"b" * 64, "c" * 64})
    validate_coco(retained)
    assert CocoDocument.model_validate_json(retained).annotations[0].kie_schema == schema
    path = tmp_path / "schema.coco.json"
    path.write_bytes(content)
    rows = list(coco_rows(path, tmp_path / "schema.sqlite", Event()))
    assert all(ImageCOCO.model_validate(row.label).annotations[0].kie_schema == schema for row in rows)


def test_document_kie_is_not_imported_as_page_tags_or_boxes() -> None:
    document = CocoDocument.model_validate_json(document_fixture())
    frames = [CVATFrame(name=letter * 64, width=100, height=100) for letter in "cba"]
    references = {f"page-{index}.png": letter * 64 for index, letter in zip((10, 20, 30), "abc", strict=True)}
    native = coco_to_annotations([document], references, frames, {"KIE": 1}, "key-information-extraction", {"KIE": 2}, {})
    assert native.shapes == [] and native.tags == []


def test_dataset_schema_defaults_catalog_and_explicit_document_override() -> None:
    shared = {"fields": [{"key": "patient", "type": "string"}]}
    mapped = {"fields": [{"key": "patient", "type": "object", "fields": [{"key": "name", "type": "string"}]}]}
    schemas = parse_dataset_schemas({"default": shared, "schemas": {"medical": mapped}})
    raw = json.loads(document_fixture())
    raw["annotations"][0]["source_record"] = {"schema_id": "medical"}
    raw["annotations"].append({"id": 2, "image_id": 20, "category_id": 1, "text": "page field",
        "document_annotation": {"kind": "kie", "key": "page_field"}})
    original = json.dumps(raw).encode()
    attached = json.loads(fill_document_schemas(original, schemas))
    assert attached["annotations"][0]["kie_schema"]["fields"][0]["type"] == "object"
    assert "kie_schema" not in attached["annotations"][1]
    assert "kie_schema" not in json.loads(original)["annotations"][0]
    single = parse_dataset_schemas(shared["fields"])
    overridden = with_dataset_schemas(original, single)
    assert json.loads(fill_document_schemas(overridden, schemas))["annotations"][0]["kie_schema"]["fields"][0]["type"] == "string"
    assert json.loads(with_dataset_schemas(overridden, schemas))["annotations"][0]["kie_schema"]["fields"][0]["type"] == "object"
    with pytest.raises(AnnotationValidationError, match="schema_id='medical'"):
        with_dataset_schemas(original, parse_dataset_schemas({"schemas": {"other": shared}}))
    empty = {**raw, "annotations": []}
    assert json.loads(fill_document_schemas(json.dumps(empty).encode(), schemas))["annotations"] == []


def test_bulk_upload_preserves_each_images_explicit_schema() -> None:
    raw = json.loads(document_fixture())
    schemas = {10: {"fields": [{"key": "patient", "type": "object", "fields": [
        {"key": "name", "type": "string", "description": "Patient name"}]}]},
        20: {"fields": [{"key": "result", "type": "list", "description": "Test results"}]}}
    annotations = [{**raw["annotations"][0], "id": index, "image_id": index,
        "document_scope": {"document_id": f"image-{index}", "image_ids": [index]},
        **({"kie_schema": schemas[index]} if index in schemas else {})} for index in (10, 20, 30)]
    content = json.dumps({**raw, "annotations": annotations}).encode()
    default = parse_dataset_schemas({"fields": [{"key": "other", "type": "string"}]})
    attached = fill_document_schemas(content, default)
    references = {f"page-{index}.png": letter * 64 for index, letter in zip((10, 20, 30), "abc", strict=True)}
    normalized = normalize_annotation(attached, uuid4(), "key-information-extraction", "coco", "bulk.coco.json", {},
        references, {digest: NormalizationImage(content_sha256=digest, width=100, height=100, mime="image/png")
                     for digest in references.values()})
    for row in parse_coco(normalized.content, None, None).rows:
        annotation = ImageCOCO.model_validate(row.label).annotations[0]
        identifier = int(annotation.document_scope.document_id.removeprefix("image-"))
        expected = KieSchema.model_validate(schemas[identifier]) if identifier in schemas else default.default
        assert annotation.kie_schema == expected
    assert "kie_schema" not in json.loads(content)["annotations"][2]


@pytest.mark.parametrize("scope_ids,bbox", [([10, 99], None), ([20, 30], None), ([10, 20, 20], None), ([10, 20, 30], [0, 0, 100, 100])])
def test_invalid_document_membership_or_fake_geometry_is_rejected(scope_ids: list[int], bbox: list[int] | None) -> None:
    raw = json.loads(document_fixture())
    raw["annotations"][0]["document_scope"]["image_ids"] = scope_ids
    if bbox is not None:
        raw["annotations"][0]["bbox"] = bbox
    with pytest.raises(AnnotationValidationError, match="document scope"):
        validate_coco(json.dumps(raw).encode())


def test_untyped_kie_box_is_rejected_before_creating_native_job() -> None:
    raw = json.loads(document_fixture())
    annotation = raw["annotations"][0]
    del annotation["document_scope"]
    del annotation["document_annotation"]
    annotation["bbox"] = [0, 0, 100, 100]
    with pytest.raises(CVATAnnotationError, match="document_annotation"):
        coco_to_annotations([CocoDocument.model_validate(raw)], {"page-10.png": "a" * 64},
            [CVATFrame(name="a" * 64, width=100, height=100)], {"KIE": 1}, "object-detection", {"KIE": 2}, {})


def test_normalization_marks_shared_scope_and_preserves_answer_when_first_page_removed() -> None:
    references = {f"page-{index}.png": letter * 64 for index, letter in zip((10, 20, 30), "abc", strict=True)}
    result = normalize_annotation(document_fixture(), uuid4(), "key-information-extraction", "coco", "documents.json", {},
        references, {digest: NormalizationImage(content_sha256=digest, width=100, height=100, mime="image/png") for digest in references.values()})
    assert result.metadata["label_scope"] == "document"
    content = selected_content(document_fixture(), "coco", references, {"b" * 64, "c" * 64})
    validate_coco(content)
    raw = json.loads(content)
    assert raw["annotations"][0]["image_id"] == 20
    assert raw["annotations"][0]["document_scope"]["image_ids"] == [20, 30]
    assert raw["annotations"][0]["text"] == json.loads(document_fixture())["annotations"][0]["text"]
    assert all(len(row.label["annotations"]) == 1 for row in parse_coco(content, None, None).rows)


def test_page_fields_keep_their_frame_when_document_context_is_present() -> None:
    raw = json.loads(document_fixture())
    for index, image in enumerate(raw["images"], start=2):
        raw["annotations"].append({"id": index, "image_id": image["id"], "category_id": 1,
            "text": image["file_name"], "document_annotation": {"kind": "kie", "key": "page_field"}})
    content = json.dumps(raw).encode()
    preview = parse_coco(content, None, None)
    refs = {f"page-{index}.png": letter * 64 for index, letter in zip((10, 20, 30), "abc", strict=True)}
    documents = [image_label_document(ImageLabels(annotation_set_id=uuid4(), task="key-information-extraction",
        source_system="test", created_by="test", created_at=datetime.now(UTC), review_status="accepted",
        annotation_format="coco", label=row.label), refs[row.asset_reference]) for row in preview.rows]
    frames = [CVATFrame(name=letter * 64, width=100, height=100) for letter in "cba"]
    native = coco_to_annotations(documents, {digest: digest for digest in refs.values()}, frames,
        {"KIE": 1}, "key-information-extraction", {"KIE": 2}, {})
    assert native.shapes == [] and len(native.tags) == 3
    restored, _ = annotations_to_coco(native, CVATDataMeta(frames=frames, deleted_frames=[]), {1: "KIE"}, set(refs.values()), {1: 2}, {})
    parsed = json.loads(restored)
    assert {annotation["image_id"]: annotation["text"] for annotation in parsed["annotations"]} == {
        0: "page-30.png", 1: "page-20.png", 2: "page-10.png"}
    assert all("document_scope" not in annotation for annotation in parsed["annotations"])
