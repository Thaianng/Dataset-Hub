"""CVAT attribute definitions and values follow CVAT's own rules in both directions."""

import pytest
from pydantic import ValidationError

from storage_api.cvat_attributes import (
    AttributeDefinition, AttributeValueError, custom_definitions, cvat_value, cvat_values, merged_definitions, typed_value,
    typed_values,
)
from storage_api.cvat_client import CVATAttribute

QUALITY = AttributeDefinition(name="quality", input_type="select", mutable=True, default_value="clear", values=["clear", "blurry"])
SIDE = AttributeDefinition(name="side", input_type="radio", mutable=False, default_value="front", values=["front", "back"])
HANDWRITTEN = AttributeDefinition(name="handwritten", input_type="checkbox", mutable=True, default_value="false", values=["false"])
ANGLE = AttributeDefinition(name="angle", input_type="number", mutable=True, default_value="0", values=["-90", "90", "0.5"])
NOTE = AttributeDefinition(name="note", input_type="text", mutable=True, default_value="", values=[])
ALL = [QUALITY, SIDE, HANDWRITTEN, ANGLE, NOTE]


@pytest.mark.parametrize(("definition", "raw", "typed"), [
    (QUALITY, "blurry", "blurry"),
    (SIDE, "back", "back"),
    (HANDWRITTEN, "true", True),
    (HANDWRITTEN, "false", False),
    (ANGLE, "45", 45),
    (ANGLE, "-12.5", -12.5),
    (NOTE, "28/12/2015", "28/12/2015"),
    (NOTE, "", ""),
])
def test_every_input_type_round_trips(definition: AttributeDefinition, raw: str, typed: object) -> None:
    assert typed_value(definition, raw) == typed
    assert type(typed_value(definition, raw)) is type(typed)
    assert cvat_value(definition, typed_value(definition, raw)) == raw


def test_checkbox_accepts_cvat_spelling_but_writes_lowercase() -> None:
    assert typed_value(HANDWRITTEN, "True") is True
    assert cvat_value(HANDWRITTEN, True) == "true"


@pytest.mark.parametrize(("definition", "value", "message"), [
    (QUALITY, "sharp", "not one of"),
    (HANDWRITTEN, "yes", "true or false"),
    (ANGLE, "91", "outside"),
    (ANGLE, "north", "not a number"),
    (NOTE, "x" * 4097, "exceeds"),
])
def test_invalid_cvat_values_name_the_attribute(definition: AttributeDefinition, value: str, message: str) -> None:
    with pytest.raises(AttributeValueError, match=message) as error:
        typed_value(definition, value)
    assert repr(definition.name) in str(error.value)


@pytest.mark.parametrize(("definition", "value"), [
    (HANDWRITTEN, "true"), (HANDWRITTEN, 1), (ANGLE, True), (ANGLE, "45"), (QUALITY, 3), (ANGLE, 120),
])
def test_wrongly_typed_coco_values_are_rejected(definition: AttributeDefinition, value: object) -> None:
    with pytest.raises(AttributeValueError, match=repr(definition.name)):
        cvat_value(definition, value)


def test_missing_values_take_the_cvat_default_and_unknown_names_fail() -> None:
    assert typed_values(ALL, {"quality": "blurry"}) == {
        "quality": "blurry", "side": "front", "handwritten": False, "angle": 0, "note": ""}
    assert cvat_values(ALL, {"angle": 30}) == {
        "quality": "clear", "side": "front", "handwritten": "false", "angle": "30", "note": ""}
    with pytest.raises(AttributeValueError, match="colour"):
        typed_values(ALL, {"colour": "red"})
    with pytest.raises(AttributeValueError, match="colour"):
        cvat_values(ALL, {"colour": "red"})


@pytest.mark.parametrize("fields", [
    {"name": "content", "input_type": "text", "default_value": "", "values": []},
    {"name": "kie_key", "input_type": "text", "default_value": "", "values": []},
    {"name": "quality", "input_type": "select", "default_value": "", "values": []},
    {"name": "quality", "input_type": "select", "default_value": "sharp", "values": ["clear"]},
    {"name": "angle", "input_type": "number", "default_value": "0", "values": ["90", "-90", "1"]},
    {"name": "angle", "input_type": "number", "default_value": "0", "values": []},
    {"name": "flag", "input_type": "checkbox", "default_value": "maybe", "values": ["false"]},
    {"name": "x", "input_type": "polygon", "default_value": "", "values": []},
])
def test_definitions_cvat_would_reject_are_rejected(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AttributeDefinition(mutable=True, **fields)


def test_custom_definitions_skip_content_and_kie_key_and_keep_order() -> None:
    attributes = [
        CVATAttribute(id=1, name="kie_key", mutable=False, input_type="text", default_value="birth_date", values=[]),
        CVATAttribute(id=2, name="quality", mutable=True, input_type="select", default_value="clear", values=["clear", "blurry"]),
        CVATAttribute(id=3, name="content", mutable=True, input_type="text", default_value="", values=[]),
        CVATAttribute(id=4, name="note", mutable=True, input_type="text", default_value="", values=[]),
    ]
    assert [definition.name for definition in custom_definitions(attributes)] == ["quality", "note"]
    assert custom_definitions(attributes)[0] == QUALITY


def test_cvat_empty_values_column_reads_as_no_values() -> None:
    note = CVATAttribute(id=5, name="note", mutable=True, input_type="text", default_value="", values=[""])
    assert custom_definitions([note]) == [NOTE]


def test_two_sets_must_define_a_label_identically() -> None:
    quality = QUALITY.model_dump(mode="json")
    assert merged_definitions([{"paragraph": [quality]}, None, {"paragraph": [quality], "invoice": []}]) == {
        "paragraph": [QUALITY], "invoice": []}
    widened = {**quality, "values": ["clear", "blurry", "torn"]}
    with pytest.raises(AttributeValueError, match="'paragraph' has different attribute definitions"):
        merged_definitions([{"paragraph": [quality]}, {"paragraph": [widened]}])
