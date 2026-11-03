"""KIE field and QA values; geometry is stored separately on the annotation."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class DocumentField(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: Literal["kie", "qa"]
    key: str = Field(min_length=1, max_length=4096, pattern=r"\S")


class DocumentValue(DocumentField):
    value: str = Field(max_length=60000)


class DocumentScope(BaseModel):
    """One KIE answer belongs to these pages together, without page geometry."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    document_id: str = Field(min_length=1, max_length=4096, pattern=r"\S")
    image_ids: list[int] = Field(min_length=1)
