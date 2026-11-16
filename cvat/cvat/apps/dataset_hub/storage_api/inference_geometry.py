"""The normalized box response shared by training evaluation and interactive inference."""

import html
import json
import re
from typing import Annotated

from pydantic import BaseModel, Field, TypeAdapter, ValidationError, model_validator

Coordinate = Annotated[float, Field(ge=0, le=1000, strict=True, allow_inf_nan=False)]
FENCE = re.compile(r"```[A-Za-z]*\n(.*?)\n?```", re.S)
DIV_TAG = re.compile(r"<(/?)div\b([^>]*)>", re.I)
ATTRIBUTE = re.compile(r"""([\w-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
LAYOUT_ERROR_PREFIX = "Invalid HTML layout: "


class LayoutPredictionError(ValueError):
    """Invalid model HTML, identified by a stable prefix in persisted Prelabel failures."""


# Where a normalized (x, y) of the EXIF-upright image lies in the stored (raw) pixels, per EXIF orientation.
TO_RAW_FRAME = {
    2: lambda x, y: (1000 - x, y),
    3: lambda x, y: (1000 - x, 1000 - y),
    4: lambda x, y: (x, 1000 - y),
    5: lambda x, y: (y, x),
    6: lambda x, y: (y, 1000 - x),
    7: lambda x, y: (1000 - y, 1000 - x),
    8: lambda x, y: (1000 - y, x),
}


def raw_frame_bbox(bbox: list[float], orientation: int) -> list[float]:
    """An upright-image xyxy box (0-1000) in the frame of the stored, unrotated image."""
    to_raw = TO_RAW_FRAME.get(orientation)
    if to_raw is None:
        return list(bbox)
    (ax, ay), (bx, by) = to_raw(bbox[0], bbox[1]), to_raw(bbox[2], bbox[3])
    return [min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)]


class PredictedRegion(BaseModel):
    label: str = Field(min_length=1)
    bbox_2d: tuple[Coordinate, Coordinate, Coordinate, Coordinate]
    text: str | None = None

    @model_validator(mode="after")
    def positive_area(self) -> "PredictedRegion":
        x1, y1, x2, y2 = self.bbox_2d
        if x2 <= x1 or y2 <= y1:
            raise ValueError("bbox_2d requires x2 > x1 and y2 > y1 on the 0–1000 scale")
        return self


def parse_regions(content: str, truncated: bool = False) -> list[PredictedRegion]:
    """JSON list of regions, or HTML layout blocks <div data-bbox="x0 y0 x1 y1" data-label="…">.

    truncated: the model stopped at max_tokens, so an unclosed last HTML block is dropped instead of rejected.
    """
    value = content.strip()
    fenced = FENCE.fullmatch(value)
    if fenced:
        value = fenced.group(1).strip()
    if value.startswith("<") or "data-bbox=" in value:
        try:
            return parse_html_regions(value, truncated)
        except ValueError as error:
            raise LayoutPredictionError(f"{LAYOUT_ERROR_PREFIX}{error}") from error
    return TypeAdapter(list[PredictedRegion]).validate_python(json.loads(value))


def parse_html_regions(value: str, truncated: bool = False) -> list[PredictedRegion]:
    """Each top-level div carrying data-bbox becomes a region; its raw inner HTML is the text."""
    regions: list[PredictedRegion] = []
    tags = list(DIV_TAG.finditer(value))
    index = 0
    while index < len(tags):
        tag = tags[index]
        index += 1
        if tag.group(1):
            continue
        attributes = {name.lower(): html.unescape(double if double else single)
                      for name, double, single in ATTRIBUTE.findall(tag.group(2))}
        if "data-bbox" not in attributes:
            continue
        depth = 1
        while index < len(tags) and depth:
            depth += -1 if tags[index].group(1) else 1
            index += 1
        if depth and truncated:
            break
        if depth:
            raise ValueError(f"Layout block at data-bbox={attributes['data-bbox']!r} is not closed")
        inner = value[tag.end():tags[index - 1].start()].strip()
        context = inner if len(inner) <= 600 else inner[:300] + "..." + inner[-300:]
        numbers = [part for part in re.split(r"[\s,]+", attributes["data-bbox"].strip()) if part]
        if len(numbers) != 4:
            raise ValueError(f"data-bbox needs four numbers, received {attributes['data-bbox']!r}; block={context!r}")
        if not attributes.get("data-label", "").strip():
            raise ValueError(f"Layout block at data-bbox={attributes['data-bbox']!r} has no data-label; block={context!r}")
        try:
            region = PredictedRegion(label=attributes["data-label"].strip(),
                bbox_2d=tuple(float(number) for number in numbers), text=inner or None)
        except ValidationError as error:
            detail = "; ".join(item["msg"] for item in error.errors())
            raise ValueError(f"Layout block label={attributes['data-label']!r}, "
                f"data-bbox={attributes['data-bbox']!r}: {detail}; block={context!r}") from error
        except ValueError as error:
            raise ValueError(f"Layout block label={attributes['data-label']!r}, "
                f"data-bbox={attributes['data-bbox']!r}: coordinates must be numbers; block={context!r}") from error
        regions.append(region)
    return regions
