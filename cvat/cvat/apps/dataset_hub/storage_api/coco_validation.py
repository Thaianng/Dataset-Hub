"""Validate COCO structure and references before storing an annotation revision."""

import json

from pydantic import ValidationError

from storage_api.coco_to_labelstudio import CocoDocument
from storage_api.errors import AnnotationValidationError


def validate_coco(content: bytes) -> set[str]:
    try:
        document = CocoDocument.model_validate_json(content, strict=True)
    except ValidationError as error:
        raise AnnotationValidationError(f"invalid COCO document: {error}") from error
    for name, identifiers in (
        ("images", [image.id for image in document.images]),
        ("categories", [category.id for category in document.categories]),
        ("annotations", [annotation.id for annotation in document.annotations]),
    ):
        if len(identifiers) != len(set(identifiers)):
            raise AnnotationValidationError(f"COCO {name} contains duplicate IDs")
    image_ids = {image.id for image in document.images}
    category_ids = {category.id for category in document.categories}
    for annotation in document.annotations:
        if annotation.kie_schema is not None and (
            annotation.document_annotation is None or annotation.document_annotation.kind != "kie"
        ):
            raise AnnotationValidationError(f"kie_schema requires a KIE annotation: annotation_id={annotation.id}")
        scope = annotation.document_scope
        if scope is not None:
            if (len(scope.image_ids) != len(set(scope.image_ids)) or not set(scope.image_ids) <= image_ids
                    or annotation.image_id not in scope.image_ids or annotation.bbox is not None
                    or annotation.segmentation or annotation.cvat_geometry or annotation.label_task is not None
                    or annotation.document_annotation is None or annotation.document_annotation.kind != "kie"):
                raise AnnotationValidationError(f"Invalid KIE document scope: annotation_id={annotation.id}; use unique existing image_ids including the anchor, kind=kie and no page geometry")
            try:
                answer = json.loads(annotation.text or "")
            except json.JSONDecodeError as error:
                raise AnnotationValidationError(f"KIE document scope requires a JSON object in text: annotation_id={annotation.id}") from error
            if not isinstance(answer, dict):
                raise AnnotationValidationError(f"KIE document scope requires a JSON object in text: annotation_id={annotation.id}")
        if annotation.label_task == "image-classification" and (annotation.bbox is not None or annotation.segmentation or annotation.text is not None):
            raise AnnotationValidationError(f"Classification annotation id={annotation.id} must have no geometry or text")
        if annotation.image_id not in image_ids or annotation.category_id not in category_ids:
            raise AnnotationValidationError(
                f"COCO annotation id={annotation.id} references an unknown image_id={annotation.image_id} "
                f"or category_id={annotation.category_id}"
            )
        if annotation.document_annotation is not None:
            if annotation.text is None:
                raise AnnotationValidationError(f"KIE/QA annotation id={annotation.id} requires text")
            if annotation.document_annotation.kind == "qa" and (annotation.bbox is not None or annotation.segmentation or annotation.cvat_geometry):
                raise AnnotationValidationError(f"QA annotation id={annotation.id} must have no geometry")
        if annotation.bbox is not None and (annotation.bbox[2] <= 0 or annotation.bbox[3] <= 0):
            raise AnnotationValidationError(f"COCO annotation id={annotation.id} has non-positive bbox dimensions")
        if isinstance(annotation.segmentation, list):
            for polygon in annotation.segmentation:
                if len(polygon) < 6 or len(polygon) % 2:
                    raise AnnotationValidationError(f"COCO annotation id={annotation.id} has an invalid polygon")
    return {image.file_name for image in document.images}
