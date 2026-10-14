"""Portable source coordinates, independent of local mount paths and CAS keys."""

from pydantic import BaseModel, ConfigDict, Field, JsonValue


class CustomSource(BaseModel):
    """Document ID is the label path relative to the upload root without its suffix.

    page_index is zero-based; page_count counts pages declared by the source JSON.
    Relative paths preserve nested folders without exposing the uploader's home.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
    relative_path: str = Field(min_length=1)
    sample_path: str = Field(min_length=1)
    label_path: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    page_index: int = Field(ge=0)
    page_count: int = Field(ge=1)
    # <image stem>.attrs.json beside a sample page: merged into that image's
    # attrs on ingest, never written into custom_source or COCO.
    attrs: dict[str, JsonValue] = Field(default_factory=dict)
