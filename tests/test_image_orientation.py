"""Orientation geometry agrees with the pixels Pillow produces for every EXIF orientation."""

import itertools
import math

import pytest
from PIL import Image, ImageDraw

from storage_api.image_orientation import (
    LINEAR, OPERATIONS, between, bbox, compose, inverse, mapping, mask_points, orient_image,
    shape_geometry,
)
from storage_client.image_rotation import TRANSPOSE

WIDTH, HEIGHT = 7, 4


def marked(points: list[tuple[int, int]]) -> Image.Image:
    image = Image.new("L", (WIDTH, HEIGHT), 0)
    for x, y in points:
        image.putpixel((x, y), 255)
    return image


def lit(image: Image.Image) -> set[tuple[int, int]]:
    return {(x, y) for x in range(image.width) for y in range(image.height) if image.getpixel((x, y))}


def turned(image: Image.Image, orientation: int) -> Image.Image:
    return image if orientation == 1 else image.transpose(TRANSPOSE[orientation])


@pytest.mark.parametrize("orientation", sorted(LINEAR))
def test_pixels_follow_the_mapping(orientation: int) -> None:
    move = mapping(orientation, WIDTH, HEIGHT)
    for x, y in itertools.product(range(WIDTH), range(HEIGHT)):
        result = turned(marked([(x, y)]), orientation)
        assert result.size == move.output_size
        assert lit(result) == {move.pixel(x, y)}, (orientation, x, y)


def test_composition_and_inverse_match_pillow() -> None:
    source = marked([(1, 0), (5, 3), (2, 2)])
    for first, then in itertools.product(sorted(LINEAR), repeat=2):
        assert lit(turned(turned(source, first), then)) == lit(turned(source, compose(first, then))), (first, then)
    for orientation in LINEAR:
        assert compose(orientation, inverse(orientation)) == 1


def test_operations_turn_what_is_shown() -> None:
    # A page shown upside down and mirrored top to bottom is fixed by flipping it vertically.
    assert compose(4, OPERATIONS["flip_vertical"]) == 1
    assert compose(1, OPERATIONS["rotate_clockwise"]) == 6
    assert compose(6, OPERATIONS["rotate_counterclockwise"]) == 1
    assert compose(compose(1, OPERATIONS["flip_horizontal"]), OPERATIONS["flip_vertical"]) == 3


def test_between_moves_labels_from_their_frame_to_the_current_one() -> None:
    # Labels drawn on the upright image (orientation 1), image now shown rotated clockwise (orientation 6).
    upright = marked([(6, 0)])
    shown = turned(upright, 6)
    assert lit(shown) == {between(1, 6, WIDTH, HEIGHT).pixel(6, 0)}
    # Labels drawn while shown with 6 (frame is HEIGHT x WIDTH), image now shown mirrored (2).
    mirrored = turned(upright, 2)
    assert lit(mirrored) == {between(6, 2, HEIGHT, WIDTH).pixel(*lit(shown).pop())}


@pytest.mark.parametrize("orientation", sorted(LINEAR))
def test_boxes_cover_the_same_pixels(orientation: int) -> None:
    move = mapping(orientation, 40, 30)
    box = [3, 4, 20, 10]
    (xtl, ytl, xbr, ybr), angle = shape_geometry("rectangle", box, 0, move)
    corners = move.points([3, 4, 20, 10])
    assert angle == 0
    assert [xtl, xbr] == sorted(corners[::2]) and [ytl, ybr] == sorted(corners[1::2])
    assert bbox([3, 4, 17, 6], move) == [xtl, ytl, xbr - xtl, ybr - ytl]


def corners(points: list[float], rotation: float) -> list[tuple[float, float]]:
    xtl, ytl, xbr, ybr = points
    cx, cy, w, h = (xtl + xbr) / 2, (ytl + ybr) / 2, xbr - xtl, ybr - ytl
    cos, sin = math.cos(math.radians(rotation)), math.sin(math.radians(rotation))
    return sorted((round(cx + dx * cos - dy * sin, 6), round(cy + dx * sin + dy * cos, 6))
                  for dx, dy in ((-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)))


@pytest.mark.parametrize("orientation", sorted(LINEAR))
def test_rotated_boxes_keep_their_region(orientation: int) -> None:
    move = mapping(orientation, 100, 60)
    box, rotation = [20, 10, 50, 25], 30
    moved, angle = shape_geometry("rectangle", box, rotation, move)
    expected = sorted((round(x, 6), round(y, 6)) for x, y in
                      (move.point(x, y) for x, y in corners(box, rotation)))
    assert corners(moved, angle) == expected
    ellipse, ellipse_angle = shape_geometry("ellipse", [35, 17.5, 50, 10], rotation, move)
    assert corners([2 * ellipse[0] - ellipse[2], ellipse[3], ellipse[2], 2 * ellipse[1] - ellipse[3]], ellipse_angle) == expected


@pytest.mark.parametrize("orientation", sorted(LINEAR))
def test_masks_follow_the_pixels(orientation: int) -> None:
    pixels = [(2, 1), (3, 1), (3, 2), (5, 2)]
    # Box left=2, top=1, right=5, bottom=2 (4 x 2): row 1 = 1100, row 2 = 0101.
    points = [0, 2, 3, 1, 1, 1, 2, 1, 5, 2]
    move = mapping(orientation, WIDTH, HEIGHT)
    moved = mask_points(points, move)
    *runs, left, top, right, bottom = moved
    columns = right - left + 1
    filled, position, value = set(), 0, 0
    for run in runs:
        if value:
            filled |= {(left + index % columns, top + index // columns) for index in range(position, position + run)}
        position, value = position + run, 1 - value
    assert position == columns * (bottom - top + 1)
    assert filled == lit(turned(marked(pixels), orientation))


def test_orient_image_applies_exif_first() -> None:
    image = Image.new("RGB", (WIDTH, HEIGHT), "white")
    ImageDraw.Draw(image).point((6, 0), fill="black")
    exif = Image.Exif()
    exif[274] = 6
    import io
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", exif=exif)
    with Image.open(buffer) as stored:
        shown = orient_image(stored, 2)
    assert shown.format == "PNG" and shown.size == (HEIGHT, WIDTH)
    reference = image.transpose(TRANSPOSE[6]).transpose(TRANSPOSE[2])
    assert shown.convert("RGB").tobytes() == reference.tobytes()
