"""Orientation corrections for scans stored rotated or mirrored.

An orientation is one of the eight EXIF orientation codes and has the same meaning: the transposition
that turns the stored image into the image people should see. Hub applies it after the image's own
EXIF orientation, so 1 means "show the EXIF-upright image as it is". Labels are always expressed in the
frame of the image they were drawn on; these helpers move geometry between frames.
"""

import math
from dataclasses import dataclass

from PIL import Image, ImageOps

# x' = a*x + b*y, y' = c*x + d*y (image coordinates, y down), plus a translation back into the image.
LINEAR: dict[int, tuple[int, int, int, int]] = {
    1: (1, 0, 0, 1),
    2: (-1, 0, 0, 1),    # mirrored left to right
    3: (-1, 0, 0, -1),   # rotated 180 degrees
    4: (1, 0, 0, -1),    # mirrored top to bottom
    5: (0, 1, 1, 0),     # transposed
    6: (0, -1, 1, 0),    # rotated 90 degrees clockwise
    7: (0, -1, -1, 0),   # transversed
    8: (0, 1, -1, 0),    # rotated 90 degrees counter-clockwise
}
CODES = {matrix: code for code, matrix in LINEAR.items()}
TRANSPOSE = {
    2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}
# What a person asks for, relative to the image as it is shown now.
OPERATIONS = {"rotate_clockwise": 6, "rotate_counterclockwise": 8, "flip_horizontal": 2, "flip_vertical": 4}


# Annotation set metadata: {content_sha256 hex: orientation} for images not shown with orientation 1.
METADATA_KEY = "image_orientations"


class OrientationError(ValueError):
    pass


def label_orientation(metadata: dict[str, object], content_hash: str) -> int:
    """The orientation an annotation set's labels for one image were drawn with; unrecorded means 1."""
    recorded = metadata.get(METADATA_KEY)
    value = recorded.get(content_hash, 1) if isinstance(recorded, dict) else 1
    return require(value) if isinstance(value, int) else 1


def require(orientation: int) -> int:
    if orientation not in LINEAR:
        raise OrientationError(f"Orientation must be an EXIF orientation code 1-8: {orientation!r}")
    return orientation


def compose(first: int, then: int) -> int:
    """The orientation of applying ``first`` and then ``then``."""
    a1, b1, c1, d1 = LINEAR[require(first)]
    a2, b2, c2, d2 = LINEAR[require(then)]
    return CODES[(a2 * a1 + b2 * c1, a2 * b1 + b2 * d1, c2 * a1 + d2 * c1, c2 * b1 + d2 * d1)]


def inverse(orientation: int) -> int:
    return {6: 8, 8: 6}.get(require(orientation), orientation)


def swaps_sides(orientation: int) -> bool:
    return LINEAR[require(orientation)][0] == 0


@dataclass(frozen=True)
class Mapping:
    """Moves coordinates from a ``width`` x ``height`` frame into the transformed frame."""
    a: int
    b: int
    c: int
    d: int
    tx: float
    ty: float
    width: int
    height: int

    @property
    def identity(self) -> bool:
        return (self.a, self.b, self.c, self.d) == (1, 0, 0, 1)

    @property
    def output_size(self) -> tuple[int, int]:
        return (self.height, self.width) if self.a == 0 else (self.width, self.height)

    def point(self, x: float, y: float) -> tuple[float, float]:
        return self.a * x + self.b * y + self.tx, self.c * x + self.d * y + self.ty

    def points(self, values: list[float]) -> list[float]:
        if len(values) % 2:
            raise OrientationError(f"Point list has an odd number of coordinates: {len(values)}")
        result: list[float] = []
        for index in range(0, len(values), 2):
            result.extend(self.point(values[index], values[index + 1]))
        return result

    def pixel(self, column: int, row: int) -> tuple[int, int]:
        x, y = self.point(column + 0.5, row + 0.5)
        return round(x - 0.5), round(y - 0.5)

    def vector(self, x: float, y: float) -> tuple[float, float]:
        return self.a * x + self.b * y, self.c * x + self.d * y


def mapping(orientation: int, width: int, height: int) -> Mapping:
    """Coordinates of a ``width`` x ``height`` image after applying ``orientation`` to it."""
    a, b, c, d = LINEAR[require(orientation)]
    corners = [(0, 0), (width, 0), (0, height), (width, height)]
    return Mapping(a, b, c, d, -min(a * x + b * y for x, y in corners), -min(c * x + d * y for x, y in corners), width, height)


def between(source: int, target: int, width: int, height: int) -> Mapping:
    """From labels drawn on the image shown with ``source`` (``width`` x ``height``) to the image shown with ``target``."""
    return mapping(compose(inverse(source), target), width, height)


def orient_image(image: Image.Image, orientation: int) -> Image.Image:
    """The image people should see: EXIF orientation first, then the Hub correction. Keeps the format name."""
    source_format = image.format
    upright = ImageOps.exif_transpose(image)
    if require(orientation) != 1:
        upright = upright.transpose(TRANSPOSE[orientation])
    upright.format = source_format
    return upright


def rotated_box(points: list[float], rotation: float, move: Mapping) -> tuple[list[float], float]:
    """A rectangle rotated about its centre (CVAT: degrees clockwise on screen) in the transformed frame."""
    xtl, ytl, xbr, ybr = points
    width, height = xbr - xtl, ybr - ytl
    cx, cy = move.point((xtl + xbr) / 2, (ytl + ybr) / 2)
    ux, uy = move.vector(math.cos(math.radians(rotation)), math.sin(math.radians(rotation)))
    angle = round(math.degrees(math.atan2(uy, ux)), 9) % 180
    # A rectangle at 90 degrees is the same region as the one with its sides swapped at 0 degrees.
    if angle >= 90:
        width, height, angle = height, width, angle - 90
    if math.isclose(angle, 0, abs_tol=1e-9) or math.isclose(angle, 90, abs_tol=1e-9):
        angle = 0.0
    return [cx - width / 2, cy - height / 2, cx + width / 2, cy + height / 2], angle


def mask_points(points: list[float], move: Mapping) -> list[float]:
    """CVAT masks: run lengths over the box [left, top, right, bottom] (inclusive pixels), row by row, zeros first."""
    *runs, left, top, right, bottom = (int(value) for value in points)
    columns, rows = right - left + 1, bottom - top + 1
    filled: list[tuple[int, int]] = []
    position, value = 0, 0
    for run in runs:
        if value:
            filled.extend(((left + index % columns, top + index // columns) for index in range(position, position + run)))
        position += run
        value = 1 - value
    corners = [move.pixel(left, top), move.pixel(right, bottom)]
    new_left, new_top = min(x for x, _ in corners), min(y for _, y in corners)
    new_right, new_bottom = max(x for x, _ in corners), max(y for _, y in corners)
    new_columns = new_right - new_left + 1
    cells = bytearray(new_columns * (new_bottom - new_top + 1))
    for column, row in filled:
        x, y = move.pixel(column, row)
        cells[(y - new_top) * new_columns + (x - new_left)] = 1
    encoded: list[float] = []
    current, length = 0, 0
    for cell in cells:
        if cell == current:
            length += 1
        else:
            encoded.append(length)
            current, length = cell, 1
    encoded.append(length)
    return [*encoded, new_left, new_top, new_right, new_bottom]


def shape_geometry(kind: str, points: list[float], rotation: float, move: Mapping) -> tuple[list[float], float]:
    """CVAT native geometry in the transformed frame; skeleton parents carry no points of their own."""
    if move.identity or not points:
        return points, rotation
    if kind == "rectangle":
        return rotated_box(points, rotation, move)
    if kind == "ellipse":
        cx, cy, right, top = points
        rx, ry = right - cx, cy - top
        (xtl, ytl, xbr, ybr), angle = rotated_box([cx - rx, cy - ry, cx + rx, cy + ry], rotation, move)
        ncx, ncy = (xtl + xbr) / 2, (ytl + ybr) / 2
        return [ncx, ncy, xbr, ytl], angle
    if kind in {"polygon", "polyline", "points"}:
        return move.points(points), rotation
    if kind == "mask":
        return mask_points(points, move), rotation
    raise OrientationError(f"Cannot change the orientation of {kind} shapes; remove them first")


def bbox(values: list[float], move: Mapping) -> list[float]:
    x, y, width, height = values
    corners = move.points([x, y, x + width, y + height])
    left, right = sorted(corners[::2])
    top, bottom = sorted(corners[1::2])
    return [left, top, right - left, bottom - top]
