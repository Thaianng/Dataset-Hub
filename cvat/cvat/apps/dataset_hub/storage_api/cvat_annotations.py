"""Exchange image bounding boxes and polygons between Hub COCO and CVAT."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, JsonValue

from storage_api.coco_document import CocoAnnotation, CocoDocument
from storage_api.cvat_attributes import AttributeDefinition, AttributeValueError, cvat_values, typed_values
from storage_api.cvat_content import CVATField
from storage_client.custom_labels import MAX_CONTENT_CHARACTERS
from storage_client.document_labels import DocumentValue


class CVATAnnotationError(ValueError):
    """An annotation cannot be represented without dropping information."""


class CVATFrame(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    name: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    # Hub orientation correction the frame is shown with; width and height are as shown.
    orientation: int = Field(default=1, ge=1, le=8)


class CVATDataMeta(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    frames: list[CVATFrame]
    deleted_frames: list[int]


class CVATShape(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    id: int | None = None
    type: str
    frame: int = Field(ge=0)
    label_id: int
    points: list[FiniteFloat]
    rotation: FiniteFloat = 0
    group: int = Field(default=0, ge=0)
    occluded: bool = False
    outside: bool = False
    z_order: int = 0
    attributes: list[dict[str, JsonValue]]


class CVATTag(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    id: int | None = None
    frame: int = Field(ge=0)
    label_id: int
    group: int = Field(default=0, ge=0)
    attributes: list[dict[str, JsonValue]]


class CVATAnnotations(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    version: int
    shapes: list[CVATShape]
    tags: list[CVATTag]
    tracks: list[dict[str, JsonValue]]


# Pixel slack for coordinates that only leave the frame through floating point rounding.
BOUNDS_TOLERANCE = 1e-3


def frame_hash(name: str) -> str:
    value = PurePosixPath(name).stem
    if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
        raise CVATAnnotationError(f"CVAT frame has no Hub content identity: name={name!r}")
    return value


def object_category(category: str, fields: dict[str, CVATField], annotation_id: int) -> str:
    """A plain class cannot silently acquire another annotation's KIE identity."""
    if category in fields:
        raise CVATAnnotationError(
            f"Object category {category!r} conflicts with KIE field {fields[category].key!r}: "
            f"annotation_id={annotation_id}; rename the object category before importing"
        )
    return category


CustomSpecs = dict[str, dict[str, tuple[int, AttributeDefinition]]]  # label name → attribute name → (spec id, definition)


def custom_cvat_attributes(category: str, annotation: CocoAnnotation, custom: CustomSpecs | None) -> list[dict[str, JsonValue]]:
    """CVAT values for every custom attribute of the label; COCO values missing from the annotation take the default."""
    specs = (custom or {}).get(category)
    if not specs:
        return []
    try:
        values = cvat_values([definition for _, definition in specs.values()], annotation.attributes or {})
    except AttributeValueError as error:
        raise CVATAnnotationError(f"COCO annotation {annotation.id}: {error}") from error
    return [{"spec_id": spec_id, "value": values[name]} for name, (spec_id, _) in specs.items()]


def coco_to_shapes(
    documents: list[CocoDocument], references: dict[str, str],
    frames: list[CVATFrame], labels: dict[str, int], task: str, content_attributes: dict[str, int], fields: dict[str, CVATField],
    custom: CustomSpecs | None = None,
) -> list[dict[str, JsonValue]]:
    positions = {frame_hash(frame.name): index for index, frame in enumerate(frames)}
    shapes: list[dict[str, JsonValue]] = []
    field_labels = {field.key: name for name, field in fields.items()}
    group = max((geometry.group for document in documents for annotation in document.annotations
                 for geometry in (annotation.cvat_geometry or [])), default=0)
    for document in documents:
        images = {image.id: image.file_name for image in document.images}
        categories = {category.id: category.name for category in document.categories}
        for annotation in document.annotations:
            if annotation.document_scope is not None:
                continue
            if annotation.label_task == "image-classification":
                continue
            field = annotation.document_annotation
            if field is not None and annotation.bbox is None and not annotation.segmentation and annotation.cvat_geometry is None:
                continue
            if annotation.image_id not in images or annotation.category_id not in categories:
                raise CVATAnnotationError(f"COCO annotation has an unknown image or category: id={annotation.id}")
            content_hash = references.get(images[annotation.image_id])
            if content_hash not in positions:
                continue
            category = categories[annotation.category_id]
            if field is not None:
                if field.kind != "kie" or annotation.text is None:
                    raise CVATAnnotationError(f"Spatial document annotation requires a KIE key and text: id={annotation.id}")
                category = field_labels.get(field.key, category)
            else:
                category = object_category(category, fields, annotation.id)
                if category in {"KIE", "QA"}:
                    raise CVATAnnotationError(f"Reserved category {category} requires document_annotation.kind and key: annotation_id={annotation.id}; document answers must declare document_scope without page geometry")
            if category == "OCR" and annotation.bbox is None and not annotation.segmentation and annotation.cvat_geometry is None:
                continue
            if category not in labels:
                raise CVATAnnotationError(f"CVAT task lacks category: {category!r}")
            frame = positions[content_hash]
            attributes: list[dict[str, JsonValue]] = []
            if annotation.text is not None:
                if category not in content_attributes:
                    raise CVATAnnotationError(f"CVAT label lacks content attribute: {category!r}")
                text = DocumentValue(kind=field.kind, key=field.key, value=annotation.text).model_dump_json() if field is not None and category not in fields else annotation.text
                if len(text) > MAX_CONTENT_CHARACTERS:
                    raise CVATAnnotationError(
                        f"CVAT content exceeds {MAX_CONTENT_CHARACTERS} characters: annotation_id={annotation.id}"
                    )
                attributes = [{"spec_id": content_attributes[category], "value": text}]
                if category in fields:
                    attributes.append({"spec_id": fields[category].attribute_id, "value": fields[category].key})
            attributes = attributes + custom_cvat_attributes(category, annotation, custom)
            if annotation.cvat_geometry is not None:
                if not annotation.cvat_geometry:
                    raise CVATAnnotationError(f"Empty native geometry: annotation_id={annotation.id}")
                for geometry in annotation.cvat_geometry:
                    restored = CVATShape.model_validate({
                        **geometry.model_dump(), "frame": frame,
                        "label_id": labels[category], "attributes": attributes,
                    })
                    shape_geometry(restored.model_copy(update={"attributes": []}), frames[frame])
                    shapes.append({**geometry.model_dump(mode="json"), "frame": frame,
                                   "label_id": labels[category], "attributes": attributes, "source": "auto"})
                continue
            points_list: list[list[float]]
            shape_type: Literal["rectangle", "polygon"]
            if annotation.segmentation:
                if not isinstance(annotation.segmentation, list):
                    raise CVATAnnotationError(f"COCO segmentation requires polygons; RLE is not supported: id={annotation.id}")
                points_list = annotation.segmentation
                shape_type = "polygon"
            elif annotation.bbox is not None:
                x, y, width, height = annotation.bbox
                if width <= 0 or height <= 0:
                    raise CVATAnnotationError(f"COCO bbox is empty: id={annotation.id}")
                points_list = [[x, y, x + width, y + height]]
                shape_type = "rectangle"
            else:
                raise CVATAnnotationError(f"COCO annotation requires bbox, polygon or KIE/QA content: id={annotation.id}")
            group += 1
            for points in points_list:
                if len(points) % 2 or (shape_type == "polygon" and len(points) < 6):
                    raise CVATAnnotationError(f"COCO polygon is invalid: id={annotation.id}")
                width, height = frames[frame].width, frames[frame].height
                if any(x < -BOUNDS_TOLERANCE or x > width + BOUNDS_TOLERANCE for x in points[::2]) or \
                        any(y < -BOUNDS_TOLERANCE or y > height + BOUNDS_TOLERANCE for y in points[1::2]):
                    raise CVATAnnotationError(f"COCO geometry exceeds frame bounds: id={annotation.id}")
                # Float noise such as 1543.0000000000002 on a 1543 px frame lands exactly on the edge.
                points = [min(max(value, 0), width if index % 2 == 0 else height) for index, value in enumerate(points)]
                shapes.append({"type": shape_type, "frame": frame, "label_id": labels[category], "points": points, "group": group if len(points_list) > 1 else 0, "occluded": False, "outside": False, "z_order": 0, "attributes": attributes, "source": "auto"})
    return shapes


def custom_values(
    label_id: int, attributes: list[dict[str, JsonValue]], custom: dict[int, dict[int, AttributeDefinition]], owner: str,
) -> tuple[dict[str, JsonValue] | None, list[dict[str, JsonValue]]]:
    """Split native values into the label's typed custom attributes and the content/kie_key rest."""
    definitions = custom.get(label_id, {})
    raw: dict[str, str] = {}
    rest: list[dict[str, JsonValue]] = []
    for attribute in attributes:
        spec_id = attribute.get("spec_id")
        definition = definitions.get(spec_id) if isinstance(spec_id, int) else None
        if definition is None:
            rest.append(attribute)
            continue
        value = attribute.get("value")
        if not isinstance(value, str) or definition.name in raw:
            raise CVATAnnotationError(f"{owner}: attribute {definition.name!r} must have one text value")
        raw[definition.name] = value
    if not definitions:
        return None, rest
    try:
        return typed_values(list(definitions.values()), raw), rest
    except AttributeValueError as error:
        raise CVATAnnotationError(f"{owner}: {error}") from error


def annotations_to_coco(
    annotations: CVATAnnotations, meta: CVATDataMeta, labels: dict[int, str],
    active_hashes: set[str], content_attributes: dict[int, int], fields: dict[int, CVATField],
    custom: dict[int, dict[int, AttributeDefinition]] | None = None,
) -> tuple[bytes, list[str]]:
    """``custom`` maps label id → CVAT spec id → definition for attributes other than content/kie_key."""
    custom = custom or {}
    shapes_in = [*annotations.shapes, *track_keyframes(annotations.tracks)]
    images: list[dict[str, JsonValue]] = []
    keep: set[int] = set()
    hashes: list[str] = []
    for index, frame in enumerate(meta.frames):
        content_hash = frame_hash(frame.name)
        if index in meta.deleted_frames or content_hash not in active_hashes:
            continue
        keep.add(index)
        hashes.append(content_hash)
        images.append({"id": index, "file_name": content_hash, "width": frame.width, "height": frame.height})
    converted: list[dict[str, JsonValue]] = []
    original_groups: dict[tuple[int, int], list[CVATShape]] = {}
    for shape in shapes_in:
        if shape.group:
            original_groups.setdefault((shape.frame, shape.group), []).append(shape)
    native_groups = {key for key, members in original_groups.items()
                     if any(member.type != "polygon" for member in members)
                     or len({member.label_id for member in members}) > 1
                     or any(member.attributes != members[0].attributes for member in members)}
    grouped: dict[tuple[int, int], list[CVATShape]] = {}
    for index, shape in enumerate(shapes_in):
        key = (shape.frame, shape.group if shape.group and (shape.frame, shape.group) not in native_groups else -index - 1)
        grouped.setdefault(key, []).append(shape)
    for shapes in grouped.values():
        first = shapes[0]
        if first.frame not in keep:
            continue
        if len(shapes) > 1 and (any(shape.type != "polygon" for shape in shapes) or len({shape.label_id for shape in shapes}) != 1):
            raise CVATAnnotationError("COCO groups must contain polygons of one category on one frame")
        if first.label_id not in labels:
            raise CVATAnnotationError(f"Unknown CVAT label: label_id={first.label_id}")
        texts: set[str] = set()
        values: list[dict[str, JsonValue] | None] = []
        for shape in shapes:
            shape_values, rest = custom_values(shape.label_id, shape.attributes, custom, f"shape_id={shape.id}")
            values.append(shape_values)
            for attribute in rest:
                definition = fields.get(shape.label_id)
                if definition is not None and attribute.get("spec_id") == definition.attribute_id:
                    if attribute.get("value") != definition.key:
                        raise CVATAnnotationError(f"KIE field identity changed: shape_id={shape.id}, expected_key={definition.key!r}")
                    continue
                if attribute.get("spec_id") != content_attributes.get(shape.label_id) or not isinstance(attribute.get("value"), str):
                    raise CVATAnnotationError(f"Unsupported CVAT attribute: label_id={shape.label_id}, attribute={attribute}")
                texts.add(attribute["value"])
        if len(texts) > 1:
            raise CVATAnnotationError("Grouped polygons have conflicting content values")
        if any(item != values[0] for item in values):
            raise CVATAnnotationError(f"Grouped polygons have conflicting attribute values: shape_id={first.id}")
        if labels[first.label_id] == "QA":
            raise CVATAnnotationError(f"QA must be a whole-page tag, not a shape: shape_id={first.id}")
        field: DocumentValue | None = None
        if first.label_id in fields:
            if not texts:
                raise CVATAnnotationError(f"KIE field lacks its content attribute: shape_id={first.id}")
            field = DocumentValue(kind="kie", key=fields[first.label_id].key, value=next(iter(texts)))
        elif labels[first.label_id] == "KIE":
            if not texts:
                raise CVATAnnotationError(f"KIE box requires a field name and value in content: shape_id={first.id}")
            field = DocumentValue.model_validate_json(next(iter(texts)))
            if field.kind != "kie":
                raise CVATAnnotationError(f"KIE box content must have kind=kie: shape_id={first.id}")
        geometries = [shape_geometry(shape.model_copy(update={"attributes": []}), meta.frames[shape.frame]) for shape in shapes]
        left = min(item.left for item in geometries)
        top = min(item.top for item in geometries)
        right = max(item.right for item in geometries)
        bottom = max(item.bottom for item in geometries)
        converted.append({
            "id": len(converted) + 1, "image_id": first.frame, "category_id": first.label_id,
            "cvat_shape_ids": sorted(shape.id for shape in shapes if shape.id is not None),
            **({"bbox": [left, top, right - left, bottom - top]} if right > left and bottom > top else {}),
            **({"cvat_geometry": [shape.model_dump(mode="json", include={"type", "points", "rotation", "group", "occluded", "outside", "z_order"}) for shape in shapes]}
               if any(shape.type not in {"rectangle", "polygon"} or shape.rotation or shape.occluded or shape.outside or shape.z_order or ((shape.frame, shape.group) in native_groups) for shape in shapes) else {}),
            "segmentation": [polygon for item in geometries for polygon in item.polygons],
            "area": sum(item.area for item in geometries), "iscrowd": 0,
            **({"text": field.value, "document_annotation": {"kind": field.kind, "key": field.key}} if field is not None else {"text": next(iter(texts))} if texts else {}),
            **({"attributes": values[0]} if values[0] is not None else {}),
        })
    for tag in annotations.tags:
        if tag.frame not in keep:
            continue
        if tag.label_id not in labels:
            raise CVATAnnotationError(f"Unknown CVAT tag label: label_id={tag.label_id}")
        tag_values, rest = custom_values(tag.label_id, tag.attributes, custom, f"tag_id={tag.id}")
        typed = {"attributes": tag_values} if tag_values is not None else {}
        definition = fields.get(tag.label_id)
        if definition is not None:
            attributes = {attribute.get("spec_id"): attribute.get("value") for attribute in rest}
            if set(attributes) - {content_attributes.get(tag.label_id), definition.attribute_id} or tag.group:
                raise CVATAnnotationError(f"Unsupported KIE field attributes: tag_id={tag.id}")
            if definition.attribute_id in attributes and attributes[definition.attribute_id] != definition.key:
                raise CVATAnnotationError(f"KIE field identity changed: tag_id={tag.id}, expected_key={definition.key!r}")
            value = attributes.get(content_attributes.get(tag.label_id))
            if not isinstance(value, str):
                raise CVATAnnotationError(f"KIE field requires a text content attribute: tag_id={tag.id}")
            converted.append({"id": len(converted) + 1, "image_id": tag.frame, "category_id": tag.label_id,
                "text": value, "document_annotation": {"kind": "kie", "key": definition.key},
                **({"cvat_tag_ids": [tag.id]} if tag.id is not None else {}), **typed})
            continue
        if not rest and not tag.group and labels[tag.label_id] not in {"OCR", "KIE", "QA"}:
            converted.append({"id": len(converted) + 1, "image_id": tag.frame, "category_id": tag.label_id,
                "label_task": "image-classification", **({"cvat_tag_ids": [tag.id]} if tag.id is not None else {}), **typed})
            continue
        content_id = content_attributes.get(tag.label_id)
        if len(rest) != 1 or rest[0].get("spec_id") != content_id or tag.group:
            raise CVATAnnotationError(f"KIE/QA tag requires a content attribute and no group: tag_id={tag.id}")
        value = rest[0].get("value")
        if not isinstance(value, str):
            raise CVATAnnotationError(f"KIE/QA tag content must be JSON text: tag_id={tag.id}")
        if labels.get(tag.label_id) == "OCR":
            converted.append({"id": len(converted) + 1, "image_id": tag.frame, "category_id": tag.label_id,
                "text": value, **({"cvat_tag_ids": [tag.id]} if tag.id is not None else {}), **typed})
            continue
        field = DocumentValue.model_validate_json(value)
        if labels.get(tag.label_id) != field.kind.upper():
            raise CVATAnnotationError(f"KIE/QA tag category does not match kind: tag_id={tag.id}")
        converted.append({"id": len(converted) + 1, "image_id": tag.frame, "category_id": tag.label_id,
            "text": field.value, "document_annotation": {"kind": field.kind, "key": field.key},
            **({"cvat_tag_ids": [tag.id]} if tag.id is not None else {}), **typed})
    document = {"images": images, "annotations": converted, "categories": [
        {"id": key, "name": value, **({"attributes": [definition.model_dump(mode="json") for definition in custom[key].values()]}
                                      if custom.get(key) else {})}
        for key, value in sorted(labels.items())]}
    return json.dumps(document, separators=(",", ":"), sort_keys=True).encode(), hashes


@dataclass(frozen=True)
class CocoGeometry:
    left: float
    top: float
    right: float
    bottom: float
    area: float
    polygons: list[list[float]]


def shape_geometry(shape: CVATShape, frame: CVATFrame) -> CocoGeometry:
    if shape.attributes:
        raise CVATAnnotationError(f"Unmapped CVAT attributes: frame={shape.frame}")
    points = shape.points
    if shape.type == "rectangle" and len(points) == 4:
        x1, y1, x2, y2 = points
        polygons: list[list[float]] = []
        area = (x2 - x1) * (y2 - y1)
        # CVAT keeps a rotated box as its unrotated corners plus an angle about the centre; what lies on the
        # page is the rotated box, so bound it by its envelope.
        angle = math.radians(shape.rotation)
        half_width = (abs((x2 - x1) * math.cos(angle)) + abs((y2 - y1) * math.sin(angle))) / 2
        half_height = (abs((x2 - x1) * math.sin(angle)) + abs((y2 - y1) * math.cos(angle))) / 2
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        left, top, right, bottom = (points if shape.rotation % 360 == 0
                                    else (cx - half_width, cy - half_height, cx + half_width, cy + half_height))
    elif shape.type == "polygon" and len(points) >= 6 and len(points) % 2 == 0:
        xs, ys = points[::2], points[1::2]
        left, top, right, bottom = min(xs), min(ys), max(xs), max(ys)
        polygons = [points]
        area = abs(sum(xs[i] * ys[(i + 1) % len(xs)] - xs[(i + 1) % len(xs)] * ys[i] for i in range(len(xs)))) / 2
    elif shape.type == "ellipse" and len(points) == 4:
        cx, cy, rx, ry = points
        radius_x, radius_y = abs(rx - cx), abs(ry - cy)
        left, top, right, bottom = cx - radius_x, cy - radius_y, cx + radius_x, cy + radius_y
        polygons = []
        area = math.pi * radius_x * radius_y
    elif ((shape.type == "cuboid" and len(points) == 16)
          or (shape.type == "polyline" and len(points) >= 4 and len(points) % 2 == 0)
          or (shape.type == "points" and len(points) >= 2 and len(points) % 2 == 0)):
        left, top, right, bottom = min(points[::2]), min(points[1::2]), max(points[::2]), max(points[1::2])
        polygons = []
        area = 0
    elif shape.type == "mask" and len(points) >= 5:
        left, top, x_end, y_end = points[-4:]
        right, bottom = x_end + 1, y_end + 1
        runs = points[:-4]
        if any(value < 0 or not value.is_integer() for value in points) or sum(runs) != (right - left) * (bottom - top):
            raise CVATAnnotationError(f"Invalid CVAT mask run lengths or bounds: frame={shape.frame}")
        polygons = []
        area = sum(runs[1::2])
    else:
        raise CVATAnnotationError(f"Unsupported CVAT shape: type={shape.type}, frame={shape.frame}")
    if right < left or bottom < top or (shape.type in {"rectangle", "polygon", "ellipse", "mask"} and area <= 0):
        raise CVATAnnotationError(f"CVAT geometry is empty: frame={shape.frame}, shape_id={shape.id}")
    if shape.type in {"rectangle", "polygon"}:
        # CVAT lets a box or polygon run past the page edge; the checkpoint keeps the part on the page.
        clipped = (max(left, 0), max(top, 0), min(right, frame.width), min(bottom, frame.height))
        if clipped[2] <= clipped[0] or clipped[3] <= clipped[1]:
            raise CVATAnnotationError(f"CVAT geometry lies outside the image: frame={shape.frame}, shape_id={shape.id}")
        if clipped != (left, top, right, bottom):
            left, top, right, bottom = clipped
            if shape.type == "polygon":
                polygons = [[min(max(value, 0), frame.width if index % 2 == 0 else frame.height)
                             for index, value in enumerate(points)]]
                xs, ys = polygons[0][::2], polygons[0][1::2]
                area = abs(sum(xs[i] * ys[(i + 1) % len(xs)] - xs[(i + 1) % len(xs)] * ys[i] for i in range(len(xs)))) / 2
            else:
                area = min(area, (right - left) * (bottom - top))
            if area <= 0:
                raise CVATAnnotationError(f"CVAT geometry lies outside the image: frame={shape.frame}, shape_id={shape.id}")
    return CocoGeometry(left, top, right, bottom, area, polygons)


def track_keyframes(tracks: list[dict[str, JsonValue]]) -> list[CVATShape]:
    """Visible keyframes of tracks as plain shapes on their own frames.

    Image tasks have no video, so a track is a box an annotator drew with the track tool by mistake: one keyframe
    on the page it belongs to, usually followed by an "outside" keyframe. Interpolated frames are not pages the
    annotator labelled, so they are not expanded.
    """
    shapes: list[CVATShape] = []
    for track in tracks:
        if not isinstance(track, dict) or not isinstance(track.get("shapes"), list):
            raise CVATAnnotationError("Malformed CVAT track")
        common = track.get("attributes") or []
        for keyframe in track["shapes"]:
            if not isinstance(keyframe, dict) or keyframe.get("outside"):
                continue
            own = keyframe.get("attributes") or []
            specs = {item.get("spec_id") for item in own if isinstance(item, dict)}
            attributes = [item for item in common if isinstance(item, dict) and item.get("spec_id") not in specs] + list(own)
            shapes.append(CVATShape.model_validate({**{key: keyframe[key] for key in ("type", "frame", "points", "rotation",
                "occluded", "z_order") if key in keyframe}, "label_id": track.get("label_id"), "group": track.get("group") or 0,
                "attributes": attributes}))
    return shapes


def reorient_documents(documents: list[CocoDocument], references: dict[str, str], frames: list[CVATFrame]) -> list[CocoDocument]:
    """Move labels drawn on an image shown with one orientation onto the frame as CVAT shows it now."""
    from storage_api.image_orientation import OrientationError, bbox, between, shape_geometry

    shown = {frame_hash(frame.name): frame for frame in frames}
    result: list[CocoDocument] = []
    for document in documents:
        moves = {}
        for image in document.images:
            frame = shown.get(references.get(image.file_name, ""))
            if frame is not None and image.hub_orientation != frame.orientation:
                # The labels' own frame has the target frame's size, sides swapped when the two turn differently.
                drawn = between(frame.orientation, image.hub_orientation, frame.width, frame.height).output_size
                moves[image.id] = between(image.hub_orientation, frame.orientation, *drawn)
        if not moves:
            result.append(document)
            continue
        annotations = []
        for annotation in document.annotations:
            move = moves.get(annotation.image_id)
            if move is None:
                annotations.append(annotation)
                continue
            if isinstance(annotation.segmentation, dict):
                raise CVATAnnotationError(f"Cannot turn an RLE segmentation to the corrected image orientation: id={annotation.id}")
            try:
                geometry = None if annotation.cvat_geometry is None else [item.model_copy(update=dict(zip(("points", "rotation"),
                    shape_geometry(item.type, list(item.points), item.rotation, move)))) for item in annotation.cvat_geometry]
            except OrientationError as error:
                raise CVATAnnotationError(f"{error}: annotation_id={annotation.id}") from error
            annotations.append(annotation.model_copy(update={
                "bbox": None if annotation.bbox is None else bbox(list(annotation.bbox), move),
                "segmentation": None if annotation.segmentation is None else [move.points(list(polygon)) for polygon in annotation.segmentation],
                "cvat_geometry": geometry,
            }))
        images = [image.model_copy(update={"hub_orientation": shown[references[image.file_name]].orientation})
                  if image.id in moves else image for image in document.images]
        result.append(document.model_copy(update={"images": images, "annotations": annotations}))
    return result


def coco_to_annotations(
    documents: list[CocoDocument], references: dict[str, str], frames: list[CVATFrame],
    labels: dict[str, int], task: str, content_attributes: dict[str, int], fields: dict[str, CVATField],
    custom: CustomSpecs | None = None,
) -> CVATAnnotations:
    """Restore spatial KIE and legacy page fields through the same native Save payload."""
    documents = reorient_documents(documents, references, frames)
    shapes = coco_to_shapes(documents, references, frames, labels, task, content_attributes, fields, custom)
    field_labels = {field.key: name for name, field in fields.items()}
    positions = {frame_hash(frame.name): index for index, frame in enumerate(frames)}
    tags: list[CVATTag] = []
    for document in documents:
        images = {image.id: image.file_name for image in document.images}
        categories = {category.id: category.name for category in document.categories}
        for annotation in document.annotations:
            if annotation.document_scope is not None:
                continue
            field = annotation.document_annotation
            if annotation.label_task == "image-classification":
                if annotation.bbox is not None or annotation.segmentation or annotation.text is not None:
                    raise CVATAnnotationError(f"Classification requires a whole-image class without geometry or text: id={annotation.id}")
                if annotation.image_id not in images or annotation.category_id not in categories:
                    raise CVATAnnotationError(f"Classification references an unknown image/category: id={annotation.id}")
                digest = references.get(images[annotation.image_id])
                if digest in positions:
                    category = object_category(categories[annotation.category_id], fields, annotation.id)
                    tags.append(CVATTag(frame=positions[digest], label_id=labels[category],
                        attributes=custom_cvat_attributes(category, annotation, custom)))
                continue
            if field is None and categories.get(annotation.category_id) == "OCR" and annotation.bbox is None and not annotation.segmentation and annotation.cvat_geometry is None:
                if annotation.image_id not in images:
                    raise CVATAnnotationError(f"OCR references an unknown image: id={annotation.id}")
                digest = references.get(images[annotation.image_id])
                if digest not in positions:
                    continue
                if annotation.text is None or len(annotation.text) > MAX_CONTENT_CHARACTERS or "OCR" not in labels or "OCR" not in content_attributes:
                    raise CVATAnnotationError(f"OCR requires text up to {MAX_CONTENT_CHARACTERS} characters and an OCR content attribute: id={annotation.id}")
                tags.append(CVATTag(frame=positions[digest], label_id=labels["OCR"],
                    attributes=[{"spec_id": content_attributes["OCR"], "value": annotation.text}]
                    + custom_cvat_attributes("OCR", annotation, custom)))
                continue
            if field is None:
                continue
            if annotation.image_id not in images or annotation.category_id not in categories:
                raise CVATAnnotationError(f"KIE/QA references an unknown image/category: id={annotation.id}")
            digest = references.get(images[annotation.image_id])
            if digest not in positions:
                continue
            category = categories[annotation.category_id]
            if field.kind == "kie":
                category = field_labels.get(field.key, category)
            if (field.kind == "qa" and category != "QA") or category not in labels or category not in content_attributes:
                raise CVATAnnotationError(f"KIE/QA requires category {field.kind.upper()} with content attribute")
            if annotation.text is None:
                raise CVATAnnotationError(f"KIE/QA annotation requires text: id={annotation.id}")
            if annotation.bbox is not None or annotation.segmentation or annotation.cvat_geometry is not None:
                if field.kind != "kie":
                    raise CVATAnnotationError(f"QA annotation must have no geometry: id={annotation.id}")
                continue
            value = annotation.text if category in fields else DocumentValue(kind=field.kind, key=field.key, value=annotation.text).model_dump_json()
            if len(value) > MAX_CONTENT_CHARACTERS:
                raise CVATAnnotationError(f"KIE/QA value exceeds native content limit: id={annotation.id}")
            tags.append(CVATTag(frame=positions[digest], label_id=labels[category],
                attributes=[{"spec_id": content_attributes[category], "value": value}] +
                ([{"spec_id": fields[category].attribute_id, "value": fields[category].key}] if category in fields else [])
                + custom_cvat_attributes(category, annotation, custom)))
    return CVATAnnotations(version=0, shapes=[CVATShape.model_validate(shape) for shape in shapes], tags=tags, tracks=[])
