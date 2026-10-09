"""Convert supported spatial source formats into the Hub's COCO representation."""

import io
import json
from xml.etree import ElementTree

from PIL import Image
from pydantic import BaseModel, FiniteFloat, JsonValue, TypeAdapter, ValidationError
from storage_api.archive_review_yolo import yolo_annotations
from storage_api.canonical_paths import canonical_image_path
from storage_api.errors import AnnotationValidationError
from storage_api.normalization_models import NormalizationImage


class VocBox(BaseModel):
    xmin: FiniteFloat
    ymin: FiniteFloat
    xmax: FiniteFloat
    ymax: FiniteFloat


def label_classes(metadata: dict[str, JsonValue]) -> dict[int, str]:
    try:
        names = TypeAdapter(list[str] | dict[int, str]).validate_python(
            metadata.get("class_names")
        )
    except ValidationError as error:
        raise AnnotationValidationError(
            "YOLO/mask conversion requires metadata.class_names: a list of class names or a dictionary of numeric IDs to names; include data.yaml when importing a YOLO archive"
        ) from error
    result = dict(enumerate(names)) if isinstance(names, list) else names
    if not result or any(
        identifier < 0 or not name.strip() for identifier, name in result.items()
    ):
        raise AnnotationValidationError(
            "metadata.class_names requires nonnegative IDs and nonempty names"
        )
    return result


def voc_annotations(
    content: bytes, image: NormalizationImage
) -> tuple[list[dict[str, JsonValue]], list[dict[str, JsonValue]]]:
    try:
        root = ElementTree.fromstring(content)
        dimensions = [root.findtext("size/width"), root.findtext("size/height")]
        if dimensions != [None, None] and [
            int(value) for value in dimensions if value is not None
        ] != [image.width, image.height]:
            raise AnnotationValidationError(
                f"VOC dimensions do not match stored image: xml={dimensions}, image={image.width}x{image.height}"
            )
        categories: dict[str, int] = {}
        annotations: list[dict[str, JsonValue]] = []
        for obj in root.findall("object"):
            name = obj.findtext("name")
            if name is None or not name.strip():
                raise AnnotationValidationError("VOC object requires a nonempty name")
            box = VocBox.model_validate(
                {
                    field: obj.findtext(f"bndbox/{field}")
                    for field in VocBox.model_fields
                }
            )
            width, height = box.xmax - box.xmin, box.ymax - box.ymin
            if width <= 0 or height <= 0:
                raise AnnotationValidationError(
                    f"VOC object has non-positive bbox dimensions: name={name}, box={box}"
                )
            categories.setdefault(name, len(categories) + 1)
            annotations.append(
                {
                    "id": len(annotations) + 1,
                    "image_id": 1,
                    "category_id": categories[name],
                    "bbox": [box.xmin, box.ymin, width, height],
                    "area": width * height,
                    "iscrowd": 0,
                    "voc_attributes": {
                        child.tag: child.text
                        for child in obj
                        if child.tag not in {"name", "bndbox"}
                    },
                }
            )
        return annotations, [
            {"id": identifier, "name": name} for name, identifier in categories.items()
        ]
    except (ElementTree.ParseError, ValidationError, ValueError) as error:
        raise AnnotationValidationError(f"Cannot normalize VOC XML: {error}") from error


def mask_annotations(
    content: bytes, image: NormalizationImage, metadata: dict[str, JsonValue]
) -> tuple[list[dict[str, JsonValue]], list[dict[str, JsonValue]]]:
    names = label_classes(metadata)
    background = metadata.get("background_id")
    if not isinstance(background, int) or isinstance(background, bool):
        raise AnnotationValidationError(
            "Mask conversion requires metadata.background_id to distinguish background pixels from labels"
        )
    with Image.open(io.BytesIO(content)) as mask:
        if (
            mask.format != "PNG"
            or mask.mode not in {"P", "L", "I", "I;16"}
            or mask.size != (image.width, image.height)
        ):
            raise AnnotationValidationError(
                f"Segmentation mask must be an indexed/integer PNG with the image dimensions: mode={mask.mode}, size={mask.size}, expected={image.width}x{image.height}"
            )
        pixels = TypeAdapter(list[int]).validate_python(list(mask.getdata()))
    values = sorted(set(pixels) - {background})
    if set(values) - names.keys():
        raise AnnotationValidationError(
            f"Mask contains pixel IDs missing from class_names: {sorted(set(values) - names.keys())}"
        )
    annotations: list[dict[str, JsonValue]] = []
    for value in values:
        counts: list[int] = []
        current, count = 0, 0
        xmin, ymin, xmax, ymax, area = image.width, image.height, -1, -1, 0
        for x in range(image.width):
            for y in range(image.height):
                bit = int(pixels[y * image.width + x] == value)
                if bit:
                    xmin, ymin, xmax, ymax = (
                        min(xmin, x),
                        min(ymin, y),
                        max(xmax, x),
                        max(ymax, y),
                    )
                    area += 1
                if bit != current:
                    counts.append(count)
                    current = bit
                    count = 0
                count += 1
        counts.append(count)
        annotations.append(
            {
                "id": len(annotations) + 1,
                "image_id": 1,
                "category_id": value + 1,
                "iscrowd": 0,
                "segmentation": {"size": [image.height, image.width], "counts": counts},
                "area": area,
                "bbox": [xmin, ymin, xmax - xmin + 1, ymax - ymin + 1],
            }
        )
    return annotations, [
        {"id": value + 1, "name": names[value], "source_pixel_value": value}
        for value in values
    ]


def normalize_spatial(
    content: bytes,
    task: str,
    annotation_format: str,
    original_name: str,
    metadata: dict[str, JsonValue],
    resolved: dict[str, str],
    images: dict[str, NormalizationImage],
) -> tuple[bytes, str]:
    hashes = set(resolved.values())
    if len(hashes) != 1:
        raise AnnotationValidationError(
            f"Per-image labels must identify exactly one image: format={annotation_format}, name={original_name}, matches={len(hashes)}"
        )
    image = images[next(iter(hashes))]
    if task == "depth-estimation" and annotation_format == "mask-png":
        with Image.open(io.BytesIO(content)) as mask:
            if mask.size != (image.width, image.height):
                raise AnnotationValidationError(
                    f"Depth map dimensions differ from its image: actual={mask.size}, expected={image.width}x{image.height}"
                )
        if (
            not isinstance(metadata.get("unit"), str)
            or not metadata.get("unit")
            or not isinstance(metadata.get("invalid_value"), int)
        ):
            raise AnnotationValidationError(
                "Depth labels require metadata.unit and metadata.invalid_value so their pixel values have a defined meaning"
            )
        import pyarrow as arrow
        from pyarrow import parquet
        from storage_api.task_contracts import validate_records

        validate_records(content, task, annotation_format)
        with Image.open(io.BytesIO(content)) as depth:
            pixels = list(depth.getdata())
        rows = [
            {
                "file_name": canonical_image_path(image.content_sha256, image.mime),
                "depth_map": [
                    pixels[offset : offset + image.width]
                    for offset in range(0, len(pixels), image.width)
                ],
                "unit": metadata["unit"],
                "invalid_value": metadata["invalid_value"],
            }
        ]
        output = io.BytesIO()
        parquet.write_table(arrow.Table.from_pylist(rows), output)
        return output.getvalue(), "parquet"
    if annotation_format == "yolo" and task in {
        "object-detection",
        "zero-shot-object-detection",
    }:
        names = label_classes(metadata)
        try:
            annotations = yolo_annotations(
                content, original_name, image.width, image.height, names
            )
        except ValueError as error:
            raise AnnotationValidationError(str(error)) from error
        categories = [
            {"id": identifier + 1, "name": name} for identifier, name in names.items()
        ]
    elif annotation_format == "voc-xml" and task == "object-detection":
        annotations, categories = voc_annotations(content, image)
    elif annotation_format == "mask-png" and task == "image-segmentation":
        annotations, categories = mask_annotations(content, image, metadata)
    else:
        raise AnnotationValidationError(
            f"No spatial conversion for task={task}, format={annotation_format}"
        )
    document: dict[str, JsonValue] = {
        "images": [
            {
                "id": 1,
                "file_name": canonical_image_path(image.content_sha256, image.mime),
                "width": image.width,
                "height": image.height,
            }
        ],
        "categories": categories,
        "annotations": annotations,
    }
    return json.dumps(
        document,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode(), "coco"
