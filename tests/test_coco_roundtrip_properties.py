"""Properties of the COCO <-> CVAT conversion, checked on generated labels.

``test_cvat_annotations.py`` pins known cases. Here Hypothesis builds the labels, and each test states what must hold
for all of them: importing and exporting keeps every object, its class, text, attributes and position. ``described``
is the reference: a plain reading of a COCO annotation that shares no code with the converter.

Needs ``pip install hypothesis``; the module is skipped without it.
"""

import json
import math

import pytest

pytest.importorskip("hypothesis")

from hypothesis import assume, given, settings, strategies as st

from storage_api.coco_document import parse_coco_documents
from storage_api.coco_validation import validate_coco
from storage_api.cvat_annotations import (
    CVATAnnotations, CVATDataMeta, CVATFrame, annotations_to_coco, coco_to_annotations,
)
from storage_api.cvat_attributes import AttributeDefinition

WIDTH, HEIGHT = 1653, 2339
HASHES = [f"{index:064x}" for index in range(1, 4)]
LABELS = {"Table": 11, "Region": 12, "OCR": 13, "QA": 14, "KIE": 15, "Invoice": 16}
CONTENT = {"Table": 21, "Region": 22, "OCR": 23, "QA": 24, "KIE": 25}
CUSTOM = {"Table": {
    "rows": (31, AttributeDefinition(name="rows", input_type="number", mutable=False, default_value="0", values=["0", "500", "1"])),
    "border": (32, AttributeDefinition(name="border", input_type="checkbox", mutable=False, default_value="false", values=[])),
    "kind": (33, AttributeDefinition(name="kind", input_type="select", mutable=False, default_value="data", values=["data", "form"])),
}}
PIXEL_ERROR = 1e-6  # x + width - x is not exact in floating point

# Reproducible in every run, and no .hypothesis folder in the working tree.
properties = settings(max_examples=200, deadline=None, database=None, derandomize=True)


def coordinate(limit: int) -> st.SearchStrategy[float]:
    return st.one_of(st.integers(0, limit), st.floats(0, limit, allow_subnormal=False))


@st.composite
def boxes(draw: st.DrawFn) -> list[float]:
    """COCO [x, y, width, height] at least a hundredth of a pixel wide and tall, inside the page."""
    x1, x2 = sorted(draw(st.tuples(coordinate(WIDTH), coordinate(WIDTH))))
    y1, y2 = sorted(draw(st.tuples(coordinate(HEIGHT), coordinate(HEIGHT))))
    assume(x2 - x1 >= 0.01 and y2 - y1 >= 0.01)
    return [x1, y1, x2 - x1, y2 - y1]


def polygon_area(points: list[float]) -> float:
    corners = list(zip(points[::2], points[1::2]))
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(corners, corners[1:] + corners[:1]))) / 2


@st.composite
def polygons(draw: st.DrawFn) -> list[float]:
    corners = draw(st.lists(st.tuples(coordinate(WIDTH), coordinate(HEIGHT)), min_size=3, max_size=8))
    points = [value for corner in corners for value in corner]
    assume(polygon_area(points) >= 0.01)
    return points


@st.composite
def coco_annotations(draw: st.DrawFn) -> dict:
    category = draw(st.sampled_from([1, 2]))
    annotation = {"image_id": draw(st.integers(1, len(HASHES))), "category_id": category}
    if draw(st.booleans()):
        annotation["bbox"] = draw(boxes())
    else:
        annotation["segmentation"] = draw(st.lists(polygons(), min_size=1, max_size=3))
    if draw(st.booleans()):
        annotation["text"] = draw(st.text(max_size=40))
    if category == 1 and draw(st.booleans()):
        annotation["attributes"] = {"rows": draw(st.integers(0, 500)), "border": draw(st.booleans()),
                                    "kind": draw(st.sampled_from(["data", "form"]))}
    return annotation


@st.composite
def coco_files(draw: st.DrawFn) -> bytes:
    annotations = draw(st.lists(coco_annotations(), max_size=5))
    return json.dumps({
        "images": [{"id": index, "file_name": f"scan/{index}.png"} for index in range(1, len(HASHES) + 1)],
        "categories": [{"id": 1, "name": "Table"}, {"id": 2, "name": "Region"}],
        "annotations": [{"id": index, **annotation} for index, annotation in enumerate(annotations, 1)],
    }).encode()


def frames(orientation: int = 1) -> list[CVATFrame]:
    width, height = (HEIGHT, WIDTH) if orientation >= 5 else (WIDTH, HEIGHT)
    return [CVATFrame(name=f"{value}.png", width=width, height=height, orientation=orientation) for value in HASHES]


def to_cvat(content: bytes, shown: list[CVATFrame] | None = None) -> CVATAnnotations:
    references = {f"scan/{index}.png": value for index, value in enumerate(HASHES, 1)} | {value: value for value in HASHES}
    converted = coco_to_annotations(parse_coco_documents([content]), references, shown or frames(), LABELS,
                                    "object-detection", CONTENT, {}, CUSTOM)
    # What Hub reads back is JSON from the CVAT API, not these objects.
    return CVATAnnotations.model_validate_json(converted.model_dump_json())


def to_coco(annotations: CVATAnnotations, shown: list[CVATFrame] | None = None) -> bytes:
    content, hashes = annotations_to_coco(
        annotations, CVATDataMeta(frames=shown or frames(), deleted_frames=[]), {value: key for key, value in LABELS.items()},
        set(HASHES), {LABELS[name]: spec for name, spec in CONTENT.items()}, {},
        {LABELS[name]: {spec: definition for spec, definition in specs.values()} for name, specs in CUSTOM.items()})
    assert hashes == HASHES
    assert validate_coco(content) == set(HASHES), "Hub would refuse its own export"
    return content


def described(content: bytes) -> list[dict]:
    """Every object of a COCO file by page, class, text, attributes and geometry; ids and file names left out."""
    document = json.loads(content)
    pages = {image["id"]: int(image["file_name"].removeprefix("scan/").removesuffix(".png"), 16) for image in document["images"]}
    names = {category["id"]: category["name"] for category in document["categories"]}
    objects = []
    for annotation in document["annotations"]:
        name = names[annotation["category_id"]]
        parts = annotation.get("segmentation") or []
        points = [value for part in parts for value in part]
        left, top, width, height = annotation.get("bbox") or [
            min(points[::2]), min(points[1::2]), max(points[::2]) - min(points[::2]), max(points[1::2]) - min(points[1::2])]
        defaults = {"rows": 0, "border": False, "kind": "data"} if name == "Table" else {}
        objects.append({"page": pages[annotation["image_id"]], "class": name, "text": annotation.get("text"),
                        "attributes": defaults | (annotation.get("attributes") or {}), "polygons": parts,
                        "corners": [left, top, left + width, top + height]})
    return objects


def assert_same(actual: bytes, expected: bytes, polygon_error: float = 0) -> None:
    """Same objects in the same order. Boxes may differ by rounding, polygons only where the test says so."""
    for after, before in zip(described(actual), described(expected), strict=True):
        assert after.pop("corners") == pytest.approx(before.pop("corners"), rel=0, abs=PIXEL_ERROR)
        for points, original in zip(after.pop("polygons"), before.pop("polygons"), strict=True):
            assert points == pytest.approx(original, rel=0, abs=polygon_error)
        assert after == before


@properties
@given(coco_files())
def test_import_then_export_keeps_every_object(content: bytes) -> None:
    assert_same(to_coco(to_cvat(content)), content)


page_labels = st.one_of(
    st.fixed_dictionaries({"category_id": st.just(1), "text": st.text(max_size=40)}),
    st.builds(lambda kind, key, text: {"category_id": {"qa": 2, "kie": 3}[kind], "text": text,
                                       "document_annotation": {"kind": kind, "key": key}},
              st.sampled_from(["qa", "kie"]), st.text(min_size=1, max_size=20).filter(str.strip), st.text(max_size=40)),
    st.just({"category_id": 4, "label_task": "image-classification"}))


@properties
@given(st.lists(st.tuples(st.integers(1, len(HASHES)), page_labels), max_size=8))
def test_whole_page_labels_survive_the_round_trip(labels: list[tuple[int, dict]]) -> None:
    """Page text, answers, fields and classes have no geometry and travel as CVAT tags."""
    names = {1: "OCR", 2: "QA", 3: "KIE", 4: "Invoice"}
    content = json.dumps({
        "images": [{"id": index, "file_name": f"scan/{index}.png"} for index in range(1, len(HASHES) + 1)],
        "categories": [{"id": key, "name": name} for key, name in names.items()],
        "annotations": [{"id": index, "image_id": page, **label} for index, (page, label) in enumerate(labels, 1)],
    }).encode()
    exported = json.loads(to_coco(to_cvat(content)))["annotations"]
    kept = ("text", "document_annotation", "label_task")
    assert [(item["image_id"] + 1, item["category_id"], {key: item[key] for key in kept if key in item}) for item in exported] == \
        [(page, LABELS[names[label["category_id"]]], {key: label[key] for key in kept if key in label}) for page, label in labels]


@properties
@given(coco_files())
def test_repeated_round_trips_do_not_drift(content: bytes) -> None:
    """Labels travel between Hub and CVAT many times, so errors must not add up."""
    first = to_coco(to_cvat(content))
    current = first
    for _ in range(3):
        current = to_coco(to_cvat(current))
    assert_same(current, first)


@st.composite
def cvat_shapes(draw: st.DrawFn) -> dict:
    """What an annotator can leave on a page, including shapes past its edge, turned boxes and groups."""
    # Mostly plain polygons in few groups on two pages: that is where groups can be confused with one another.
    kind = draw(st.sampled_from(["polygon"] * 5 + ["rectangle", "rectangle", "ellipse", "polyline", "points"]))
    plain = draw(st.integers(0, 3)) > 0
    if kind == "rectangle":
        x, y, width, height = draw(boxes())
        dx, dy = draw(st.tuples(st.floats(-50, 50), st.floats(-50, 50)))
        points = [x + dx, y + dy, x + width + dx, y + height + dy]
    elif kind == "polygon":
        points = draw(polygons())
    elif kind == "ellipse":
        cx, cy = draw(coordinate(WIDTH)), draw(coordinate(HEIGHT))
        points = [cx, cy, cx + draw(st.floats(1, 200)), cy - draw(st.floats(1, 200))]
    else:
        points = [value for corner in draw(st.lists(st.tuples(coordinate(WIDTH), coordinate(HEIGHT)), min_size=2, max_size=5))
                  for value in corner]
    return {"type": kind, "points": points, "frame": draw(st.sampled_from([0, 2])), "label_id": LABELS["Region"],
            "rotation": draw(st.sampled_from([0, 0, 30.5, 90, 269])) if kind in {"rectangle", "ellipse"} else 0,
            "group": draw(st.integers(0, 2)), "occluded": not plain and draw(st.booleans()), "outside": False,
            "z_order": 0 if plain else draw(st.integers(-1, 1)), "attributes": []}


def on_page(shape: dict) -> bool:
    """The turned box or the polygon covers part of the page, so the converter has something to keep."""
    if shape["type"] != "rectangle":
        return True
    x1, y1, x2, y2 = shape["points"]
    angle = math.radians(shape["rotation"])
    half_width = (abs((x2 - x1) * math.cos(angle)) + abs((y2 - y1) * math.sin(angle))) / 2
    half_height = (abs((x2 - x1) * math.sin(angle)) + abs((y2 - y1) * math.cos(angle))) / 2
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    return cx + half_width > 0.01 and cy + half_height > 0.01 and cx - half_width < WIDTH - 0.01 and cy - half_height < HEIGHT - 0.01


drawings = st.lists(cvat_shapes().filter(on_page), max_size=8).map(lambda shapes: CVATAnnotations.model_validate(
    {"version": 1, "shapes": [{**shape, "id": index} for index, shape in enumerate(shapes, 100)], "tags": [], "tracks": []}))


@properties
@given(drawings)
def test_every_cvat_shape_reaches_the_checkpoint_once(annotations: CVATAnnotations) -> None:
    exported = json.loads(to_coco(annotations))["annotations"]
    assert sorted(shape_id for item in exported for shape_id in item["cvat_shape_ids"]) == [shape.id for shape in annotations.shapes]


@properties
@given(drawings)
def test_exported_boxes_and_polygons_stay_on_the_page(annotations: CVATAnnotations) -> None:
    kinds = {shape.id: shape.type for shape in annotations.shapes}
    for item in json.loads(to_coco(annotations))["annotations"]:
        if kinds[item["cvat_shape_ids"][0]] not in {"rectangle", "polygon"}:
            continue
        left, top, width, height = item["bbox"]
        assert left >= 0 and top >= 0 and left + width <= WIDTH + PIXEL_ERROR and top + height <= HEIGHT + PIXEL_ERROR
        for points in item["segmentation"]:
            assert all(0 <= x <= WIDTH for x in points[::2]) and all(0 <= y <= HEIGHT for y in points[1::2])


def drawn(annotations: CVATAnnotations) -> list[tuple]:
    return sorted((shape.frame, shape.type, shape.label_id, shape.points, shape.rotation, shape.occluded, shape.z_order)
                  for shape in annotations.shapes)


def together(annotations: CVATAnnotations) -> list[list[tuple]]:
    """Which shapes are grouped on each page. Group numbers may change and a group of one means nothing."""
    groups: dict[tuple[int, int], list[tuple]] = {}
    for shape in annotations.shapes:
        if shape.group:
            groups.setdefault((shape.frame, shape.group), []).append((shape.frame, shape.type, [round(value, 3) for value in shape.points]))
    return sorted(sorted(members) for members in groups.values() if len(members) > 1)


@properties
@given(drawings)
def test_checkpoint_restores_the_drawing(annotations: CVATAnnotations) -> None:
    """Reverting a CVAT task to a checkpoint gives back the same shapes, state and groups."""
    inside = all(0 <= x <= WIDTH for shape in annotations.shapes if shape.type == "rectangle" for x in shape.points[::2]) and \
        all(0 <= y <= HEIGHT for shape in annotations.shapes if shape.type == "rectangle" for y in shape.points[1::2])
    assume(inside)  # shapes past the edge are clipped on purpose
    restored = to_cvat(to_coco(annotations))
    assert [row[:3] + row[4:] for row in drawn(restored)] == [row[:3] + row[4:] for row in drawn(annotations)]
    for after, before in zip(drawn(restored), drawn(annotations), strict=True):
        assert after[3] == pytest.approx(before[3], abs=PIXEL_ERROR)
    assert together(restored) == together(annotations)


# Where a point of the upright page appears once the page is shown with each EXIF orientation.
SHOWN_AT = {
    1: lambda x, y: (x, y), 2: lambda x, y: (WIDTH - x, y), 3: lambda x, y: (WIDTH - x, HEIGHT - y), 4: lambda x, y: (x, HEIGHT - y),
    5: lambda x, y: (y, x), 6: lambda x, y: (HEIGHT - y, x), 7: lambda x, y: (HEIGHT - y, WIDTH - x), 8: lambda x, y: (y, WIDTH - x),
}


@properties
@given(coco_files(), st.integers(1, 8))
def test_labels_follow_a_turned_page_and_return(content: bytes, orientation: int) -> None:
    """Labels drawn upright land on the same ink when the page is turned, and come back when it is upright again."""
    turned = to_coco(to_cvat(content, frames(orientation)), frames(orientation))
    for after, before in zip(described(turned), described(content), strict=True):
        for points, original in zip(after["polygons"], before["polygons"], strict=True):
            expected = [value for x, y in zip(original[::2], original[1::2]) for value in SHOWN_AT[orientation](x, y)]
            assert points == pytest.approx(expected, rel=0, abs=PIXEL_ERROR)
        (x1, y1), (x2, y2) = SHOWN_AT[orientation](*before["corners"][:2]), SHOWN_AT[orientation](*before["corners"][2:])
        assert after["corners"] == pytest.approx([min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)], rel=0, abs=PIXEL_ERROR)
    document = json.loads(turned)
    for image in document["images"]:
        image["hub_orientation"] = orientation
    assert_same(to_coco(to_cvat(json.dumps(document).encode())), content, polygon_error=PIXEL_ERROR)
