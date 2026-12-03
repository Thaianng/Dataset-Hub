"""The COCO document Dataset Hub stores and converts to and from CVAT."""

from __future__ import annotations

import json
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    JsonValue,
    ValidationError,
)


from storage_client.document_labels import DocumentField, DocumentScope
from storage_client.kie_schema import KieSchema


class CocoDocumentError(ValueError):
    """A stored COCO artifact does not match the CocoDocument model."""


class CocoImage(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    id: int
    file_name: str = Field(min_length=1)
    # Hub orientation correction of the image these labels were drawn on (internal; never read from uploads).
    hub_orientation: int = Field(default=1, ge=1, le=8, exclude=True)


class CocoCategory(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    id: int
    name: str = Field(min_length=1)


class NativeShapeGeometry(BaseModel):
    """Portable CVAT geometry; category and content IDs are remapped on restore."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    type: Literal["rectangle", "polygon", "cuboid", "ellipse", "polyline", "points", "mask"]
    points: list[FiniteFloat]
    rotation: FiniteFloat
    group: int = Field(ge=0)
    occluded: bool
    outside: bool
    z_order: int


class CocoAnnotation(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    id: int
    image_id: int
    category_id: int
    bbox: Annotated[list[FiniteFloat], Field(min_length=4, max_length=4)] | None = None
    segmentation: list[list[FiniteFloat]] | dict[str, JsonValue] | None = None
    text: str | None = None
    cvat_geometry: list[NativeShapeGeometry] | None = None
    document_annotation: DocumentField | None = None
    document_scope: DocumentScope | None = None
    kie_schema: KieSchema | None = None
    label_task: Literal["image-classification"] | None = None
    # Typed CVAT label attribute values ({name: value}); definitions live in the category.
    attributes: dict[str, JsonValue] | None = None


class CocoDocument(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    images: list[CocoImage]
    annotations: list[CocoAnnotation]
    categories: list[CocoCategory]


def parse_coco_documents(contents: list[bytes]) -> list[CocoDocument]:
    documents: list[CocoDocument] = []
    for index, content in enumerate(contents):
        try:
            raw_document = json.loads(content)
            documents.append(CocoDocument.model_validate(raw_document))
        except (json.JSONDecodeError, ValidationError) as error:
            raise CocoDocumentError(
                f"active COCO annotation #{index + 1} is invalid: {error}"
            ) from error
    return documents
