"""Convert accepted COCO annotations into editable Label Studio predictions."""

from __future__ import annotations

import json
from dataclasses import dataclass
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


class CocoPreannotationError(ValueError):
    """An active COCO artifact cannot be represented safely in Label Studio."""


class CocoImage(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    id: int
    file_name: str = Field(min_length=1)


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


@dataclass(frozen=True)
class CocoPreannotations:
    categories: list[str]
    used_categories: list[str]
    results_by_content_sha256: dict[str, list[dict[str, JsonValue]]]
    region_count: int


def parse_coco_documents(contents: list[bytes]) -> list[CocoDocument]:
    documents: list[CocoDocument] = []
    for index, content in enumerate(contents):
        try:
            raw_document = json.loads(content)
            documents.append(CocoDocument.model_validate(raw_document))
        except (json.JSONDecodeError, ValidationError) as error:
            raise CocoPreannotationError(
                f"active COCO annotation #{index + 1} is invalid: {error}"
            ) from error
    return documents


def coco_references(documents: list[CocoDocument]) -> set[str]:
    return {image.file_name for document in documents for image in document.images}


def _percentage(value: float, total: int, field: str, annotation_id: int) -> float:
    percentage = value / total * 100.0
    if percentage < 0.0 or percentage > 100.0:
        raise CocoPreannotationError(
            f"COCO annotation has out-of-bounds {field}: "
            f"annotation_id={annotation_id}, value={value}, image_size={total}"
        )
    return percentage


def _rectangle_result(
    annotation: CocoAnnotation,
    category_name: str,
    width: int,
    height: int,
) -> dict[str, JsonValue]:
    if annotation.bbox is None or len(annotation.bbox) != 4:
        raise CocoPreannotationError(
            f"COCO detection annotation has no four-value bbox: annotation_id={annotation.id}"
        )
    x, y, box_width, box_height = annotation.bbox
    if (
        box_width <= 0
        or box_height <= 0
        or x + box_width > width
        or y + box_height > height
    ):
        raise CocoPreannotationError(
            "COCO detection bbox is empty or exceeds the image: "
            f"annotation_id={annotation.id}, bbox={annotation.bbox!r}, "
            f"image_dimensions={(width, height)!r}"
        )
    return {
        "from_name": "label",
        "to_name": "image",
        "type": "rectanglelabels",
        "original_width": width,
        "original_height": height,
        "image_rotation": 0,
        "value": {
            "x": _percentage(x, width, "x", annotation.id),
            "y": _percentage(y, height, "y", annotation.id),
            "width": _percentage(box_width, width, "width", annotation.id),
            "height": _percentage(box_height, height, "height", annotation.id),
            "rotation": 0,
            "rectanglelabels": [category_name],
        },
    }


def _polygon_results(
    annotation: CocoAnnotation,
    category_name: str,
    width: int,
    height: int,
) -> list[dict[str, JsonValue]]:
    if isinstance(annotation.segmentation, dict):
        raise CocoPreannotationError(
            "COCO RLE segmentation cannot be imported into Label Studio PolygonLabels: "
            f"annotation_id={annotation.id}"
        )
    if not annotation.segmentation:
        raise CocoPreannotationError(
            f"COCO segmentation annotation has no polygons: annotation_id={annotation.id}"
        )
    results: list[dict[str, JsonValue]] = []
    for polygon_index, polygon in enumerate(annotation.segmentation):
        if len(polygon) < 6 or len(polygon) % 2 != 0:
            raise CocoPreannotationError(
                "COCO polygon must contain at least three x/y points: "
                f"annotation_id={annotation.id}, polygon_index={polygon_index}"
            )
        points = [
            [
                _percentage(polygon[index], width, "polygon x", annotation.id),
                _percentage(polygon[index + 1], height, "polygon y", annotation.id),
            ]
            for index in range(0, len(polygon), 2)
        ]
        results.append(
            {
                "from_name": "label",
                "to_name": "image",
                "type": "polygonlabels",
                "original_width": width,
                "original_height": height,
                "image_rotation": 0,
                "value": {"points": points, "polygonlabels": [category_name]},
            }
        )
    return results


def build_coco_preannotations(
    documents: list[CocoDocument],
    reference_to_content_sha256: dict[str, str],
    dimensions: dict[str, tuple[int, int]],
    task: str,
    target_content_sha256: set[str],
) -> CocoPreannotations:
    results_by_hash: dict[str, list[dict[str, JsonValue]]] = {}
    categories: list[str] = []
    seen_categories: set[str] = set()
    used_categories: list[str] = []
    seen_used_categories: set[str] = set()
    region_count = 0

    for document_index, document in enumerate(documents):
        category_by_id = {category.id: category.name for category in document.categories}
        image_by_id = {image.id: image for image in document.images}
        for category in document.categories:
            if category.name not in seen_categories:
                categories.append(category.name)
                seen_categories.add(category.name)

        for annotation in document.annotations:
            image = image_by_id.get(annotation.image_id)
            if image is None:
                raise CocoPreannotationError(
                    "COCO annotation references an unknown image: "
                    f"document={document_index + 1}, annotation_id={annotation.id}, "
                    f"image_id={annotation.image_id}"
                )
            content_sha256 = reference_to_content_sha256.get(image.file_name)
            if content_sha256 is None or content_sha256 not in target_content_sha256:
                continue
            image_dimensions = dimensions.get(content_sha256)
            if image_dimensions is None:
                raise CocoPreannotationError(
                    f"dataset image dimensions are missing: content_sha256={content_sha256!r}"
                )
            category_name = category_by_id.get(annotation.category_id)
            if category_name is None:
                raise CocoPreannotationError(
                    "COCO annotation references an unknown category: "
                    f"annotation_id={annotation.id}, category_id={annotation.category_id}"
                )
            width, height = image_dimensions
            if width <= 0 or height <= 0:
                raise CocoPreannotationError(
                    "dataset image dimensions must be positive: "
                    f"content_sha256={content_sha256!r}, dimensions={(width, height)!r}"
                )
            if task in ("object-detection", "zero-shot-object-detection"):
                converted = [_rectangle_result(annotation, category_name, width, height)]
            elif task == "image-segmentation":
                converted = _polygon_results(annotation, category_name, width, height)
            else:
                raise CocoPreannotationError(
                    f"COCO pre-annotations are not supported for Label Studio task {task!r}"
                )
            if category_name not in seen_used_categories:
                used_categories.append(category_name)
                seen_used_categories.add(category_name)
            results_by_hash.setdefault(content_sha256, []).extend(converted)
            region_count += len(converted)

    return CocoPreannotations(
        categories=categories,
        used_categories=used_categories,
        results_by_content_sha256=results_by_hash,
        region_count=region_count,
    )
