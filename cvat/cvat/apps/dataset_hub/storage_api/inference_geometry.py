"""The normalized box response shared by training evaluation and interactive inference."""

import json
from typing import Annotated

from pydantic import BaseModel, Field, TypeAdapter, model_validator

Coordinate = Annotated[float, Field(ge=0, le=1000, strict=True, allow_inf_nan=False)]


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


def parse_regions(content: str) -> list[PredictedRegion]:
    value = content.strip()
    if value.startswith("```json\n") and value.endswith("```"):
        value = value[8:-3].strip()
    elif value.startswith("```\n") and value.endswith("```"):
        value = value[4:-3].strip()
    return TypeAdapter(list[PredictedRegion]).validate_python(json.loads(value))
