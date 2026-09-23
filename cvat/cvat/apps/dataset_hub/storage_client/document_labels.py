"""Page-level KIE and QA values, stored as native CVAT tags without fake geometry."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DocumentField(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: Literal["kie", "qa"]
    key: str = Field(min_length=1, max_length=4096, pattern=r"\S")


class DocumentValue(DocumentField):
    value: str = Field(max_length=60000)
