"""Portable field definitions stored with KIE annotation revisions."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


class KieSchemaField(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    key: str = Field(min_length=1, max_length=4096, pattern=r"\S")
    type: Literal["string", "boolean", "list", "object", "table"]
    description: str | None = Field(default=None, max_length=60000)
    fields: list["KieSchemaField"] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def validate_children(self) -> Self:
        if self.fields and self.type not in {"object", "table", "list"}:
            raise ValueError(f"Only object, table or list fields can have children: key={self.key!r}, type={self.type}")
        keys = [field.key for field in self.fields]
        if len(keys) != len(set(keys)):
            raise ValueError(f"Schema has duplicate child keys: key={self.key!r}")
        return self


class KieSchema(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    fields: list[KieSchemaField] = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def validate_keys(self) -> Self:
        keys = [field.key for field in self.fields]
        if len(keys) != len(set(keys)):
            raise ValueError("Schema has duplicate top-level field keys")
        return self


class DatasetKieSchemas(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    default: KieSchema | None = None
    schemas: dict[str, KieSchema] = Field(default_factory=dict, max_length=1000)

    @model_validator(mode="after")
    def validate_catalog(self) -> Self:
        if self.default is None and not self.schemas:
            raise ValueError("Supply a shared schema or at least one schema_id entry")
        if any(not key.strip() or len(key) > 4096 for key in self.schemas):
            raise ValueError("Each schema_id must be nonempty and at most 4096 characters")
        return self


def parse_dataset_schemas(value: JsonValue) -> DatasetKieSchemas:
    """Accept the same field list as document uploads, or a schema_id catalog."""
    if isinstance(value, list):
        return DatasetKieSchemas(default=KieSchema.model_validate({"fields": value}))
    if isinstance(value, dict) and "fields" in value:
        return DatasetKieSchemas(default=KieSchema.model_validate(value))
    return DatasetKieSchemas.model_validate(value)
