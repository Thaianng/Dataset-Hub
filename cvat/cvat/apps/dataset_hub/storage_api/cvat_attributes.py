"""Portable CVAT label attributes carried in COCO.

A category lists its attribute definitions in ``categories[].attributes`` and each annotation
stores typed values in ``annotations[].attributes`` ({name: value}), matching CVAT's own COCO
export: checkbox values are booleans, number values are numbers and the rest are strings.
``content`` and ``kie_key`` keep their dedicated COCO fields (``text``, ``document_annotation``)
and never appear here, so datasets without custom attributes serialize exactly as before.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError, model_validator

from storage_api.cvat_client import CVATAttribute, CVATLabel

RESERVED_ATTRIBUTES = frozenset({"content", "kie_key"})
ATTRIBUTE_DEFINITIONS_KEY = "attribute_definitions"  # annotation set metadata: {label: [definition]}
MAX_VALUE_CHARACTERS = 4096  # CVAT AttributeVal.value max_length


class AttributeValueError(ValueError):
    """An attribute definition or value that CVAT would not accept."""


class AttributeDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1, max_length=64)
    input_type: Literal["select", "radio", "checkbox", "number", "text"]
    mutable: bool
    default_value: str
    values: list[str]

    @model_validator(mode="after")
    def valid_definition(self) -> "AttributeDefinition":
        if self.name in RESERVED_ATTRIBUTES:
            raise ValueError(f"Attribute name {self.name!r} is reserved")
        if self.input_type == "number":
            bounds = number_bounds(self)
            if bounds[0] > bounds[1]:
                raise ValueError(f"Attribute {self.name!r}: number minimum exceeds maximum")
        if self.input_type in {"select", "radio"} and not self.values:
            raise ValueError(f"Attribute {self.name!r}: {self.input_type} needs at least one value")
        typed_value(self, self.default_value)
        return self


def number_bounds(definition: AttributeDefinition) -> tuple[float, float]:
    try:
        return float(definition.values[0]), float(definition.values[1])
    except (IndexError, ValueError) as error:
        raise ValueError(f"Attribute {definition.name!r}: number values must be [min, max, step]") from error


def definition_from_cvat(attribute: CVATAttribute) -> AttributeDefinition:
    # CVAT's API renders an empty values column as [""] (DelimitedStringListField splits "" on newlines).
    values = [] if list(attribute.values) == [""] else list(attribute.values)
    return AttributeDefinition(name=attribute.name, input_type=attribute.input_type, mutable=attribute.mutable,
        default_value=attribute.default_value, values=values)


def custom_definitions(attributes: list[CVATAttribute]) -> list[AttributeDefinition]:
    """The label's attributes other than ``content`` and ``kie_key``, in CVAT order."""
    return [definition_from_cvat(attribute) for attribute in attributes if attribute.name not in RESERVED_ATTRIBUTES]


def typed_value(definition: AttributeDefinition, raw: str) -> JsonValue:
    """CVAT stores every value as text; return the JSON value CVAT's COCO export would write."""
    if len(raw) > MAX_VALUE_CHARACTERS:
        raise AttributeValueError(f"Attribute {definition.name!r}: value exceeds {MAX_VALUE_CHARACTERS} characters")
    if definition.input_type == "text":
        return raw
    if definition.input_type == "checkbox":
        if raw.lower() not in {"true", "false"}:
            raise AttributeValueError(f"Attribute {definition.name!r}: checkbox value must be true or false, got {raw!r}")
        return raw.lower() == "true"
    if definition.input_type == "number":
        try:
            number = float(raw)
        except ValueError as error:
            raise AttributeValueError(f"Attribute {definition.name!r}: {raw!r} is not a number") from error
        low, high = number_bounds(definition)
        if not low <= number <= high:
            raise AttributeValueError(f"Attribute {definition.name!r}: {raw} is outside [{definition.values[0]}, {definition.values[1]}]")
        return int(number) if number.is_integer() else number
    if raw not in definition.values:
        raise AttributeValueError(f"Attribute {definition.name!r}: {raw!r} is not one of {definition.values}")
    return raw


def cvat_value(definition: AttributeDefinition, value: JsonValue) -> str:
    """The inverse of ``typed_value``: the text CVAT stores for a COCO value."""
    if definition.input_type == "checkbox":
        if not isinstance(value, bool):
            raise AttributeValueError(f"Attribute {definition.name!r}: checkbox value must be true or false, got {value!r}")
        raw = "true" if value else "false"
    elif definition.input_type == "number":
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise AttributeValueError(f"Attribute {definition.name!r}: number value must be a number, got {value!r}")
        raw = str(int(value)) if float(value).is_integer() else repr(float(value))
    else:
        if not isinstance(value, str):
            raise AttributeValueError(f"Attribute {definition.name!r}: value must be text, got {value!r}")
        raw = value
    typed_value(definition, raw)
    return raw


def typed_values(definitions: list[AttributeDefinition], raw: dict[str, str]) -> dict[str, JsonValue]:
    """Every defined attribute with its typed value, CVAT defaults filling the missing ones."""
    unknown = sorted(set(raw) - {definition.name for definition in definitions})
    if unknown:
        raise AttributeValueError(f"Attributes are not defined on this label: {unknown}")
    return {definition.name: typed_value(definition, raw.get(definition.name, definition.default_value))
            for definition in definitions}


def cvat_values(definitions: list[AttributeDefinition], values: dict[str, JsonValue]) -> dict[str, str]:
    """CVAT text for every defined attribute; COCO values missing from ``values`` take the default."""
    unknown = sorted(set(values) - {definition.name for definition in definitions})
    if unknown:
        raise AttributeValueError(f"Attributes are not defined on this category: {unknown}")
    return {definition.name: cvat_value(definition, values[definition.name]) if definition.name in values
            else definition.default_value for definition in definitions}


def label_specs(labels: list[CVATLabel]) -> dict[int, dict[int, AttributeDefinition]]:
    """Custom attribute definitions of each CVAT label, keyed by label id and then CVAT spec id."""
    return {label.id: {attribute.id: definition_from_cvat(attribute) for attribute in label.attributes
                       if attribute.name not in RESERVED_ATTRIBUTES}
            for label in labels if any(attribute.name not in RESERVED_ATTRIBUTES for attribute in label.attributes)}


DEFINITION_LIST = TypeAdapter(list[AttributeDefinition])


def checked_definitions(owner: str, raw: JsonValue) -> list[AttributeDefinition]:
    try:
        definitions = DEFINITION_LIST.validate_python(raw)
    except ValidationError as error:
        raise AttributeValueError(f"{owner}: invalid attribute definitions: {error.errors()[0]['msg']}") from error
    names = [definition.name for definition in definitions]
    if len(names) != len(set(names)):
        raise AttributeValueError(f"{owner}: attribute names must be unique: {names}")
    return definitions


def coco_definitions(payload: dict[str, JsonValue]) -> dict[str, list[AttributeDefinition]]:
    """Attribute definitions declared by COCO categories, with every annotation value checked against them.

    Categories without ``attributes`` keep today's behaviour: their annotation ``attributes`` (for example
    ``occluded`` from a CVAT/Datumaro export) stay opaque and are not validated.
    """
    by_name: dict[str, list[AttributeDefinition]] = {}
    by_id: dict[JsonValue, list[AttributeDefinition]] = {}
    categories = payload.get("categories")
    for category in categories if isinstance(categories, list) else []:
        if not isinstance(category, dict) or category.get("attributes") is None:
            continue
        name = str(category.get("name"))
        definitions = checked_definitions(f"Category {name!r}", category["attributes"])
        if by_name.get(name, definitions) != definitions:
            raise AttributeValueError(f"Category {name!r} is declared twice with different attributes")
        by_name[name] = definitions
        by_id[category.get("id")] = definitions
    annotations = payload.get("annotations")
    for annotation in annotations if isinstance(annotations, list) else []:
        if not isinstance(annotation, dict) or annotation.get("category_id") not in by_id:
            continue
        values = annotation.get("attributes", {})
        if not isinstance(values, dict):
            raise AttributeValueError(f"Annotation {annotation.get('id')}: attributes must be an object")
        try:
            cvat_values(by_id[annotation["category_id"]], values)
        except AttributeValueError as error:
            raise AttributeValueError(f"Annotation {annotation.get('id')}: {error}") from error
    return by_name


def definitions_json(definitions: dict[str, list[AttributeDefinition]]) -> dict[str, JsonValue]:
    return {name: [definition.model_dump(mode="json") for definition in items] for name, items in sorted(definitions.items())}


def merged_definitions(sources: list[JsonValue]) -> dict[str, list[AttributeDefinition]]:
    """One definition list per label across annotation sets; differing declarations must be resolved by a person."""
    merged: dict[str, list[AttributeDefinition]] = {}
    for source in sources:
        if source is None:
            continue
        if not isinstance(source, dict):
            raise AttributeValueError("attribute_definitions metadata must be an object")
        for name, raw in source.items():
            definitions = checked_definitions(f"Label {name!r}", raw)
            if merged.get(name, definitions) != definitions:
                raise AttributeValueError(
                    f"Label {name!r} has different attribute definitions in two annotation sets; make them identical in CVAT first")
            merged[name] = definitions
    return merged


def specs_by_name(labels: list[CVATLabel]) -> dict[str, dict[str, tuple[int, AttributeDefinition]]]:
    """Custom attributes of each CVAT label by label name and attribute name, for COCO → CVAT conversion."""
    return {label.name: {attribute.name: (attribute.id, definition_from_cvat(attribute)) for attribute in label.attributes
                         if attribute.name not in RESERVED_ATTRIBUTES}
            for label in labels if any(attribute.name not in RESERVED_ATTRIBUTES for attribute in label.attributes)}
