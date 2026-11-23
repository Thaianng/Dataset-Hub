"""Validated, immutable training drafts; preparing a draft does not launch GPU work."""

import json
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

import yaml
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, JsonValue, model_validator
from storage_api.task_aliases import optional_canonical_task

Percent = Annotated[int, Field(ge=0, le=100, strict=True)]


class TrainingSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    dataset_id: UUID
    version: str = Field(min_length=1, max_length=128)
    take_percent: int = Field(gt=0, le=100, strict=True)
    train: Percent
    val: Percent
    test: Percent

    @model_validator(mode="after")
    def valid_split(self) -> "TrainingSource":
        if self.train + self.val + self.test != 100:
            raise ValueError("Train + val + test must equal 100 for every dataset")
        return self


class TrainingDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(min_length=1, max_length=160, pattern=r"\S")
    sources: list[TrainingSource] = Field(min_length=1, max_length=30)
    # Free text typed by the user (e.g. "KIE hóa đơn"); it labels the run and does not select a converter.
    recipe: str = Field(min_length=1, max_length=80, pattern=r"\S")
    # Older saved plans did not declare a catalog task.
    task: Annotated[str | None, AfterValidator(optional_canonical_task)] = Field(default=None, min_length=1, max_length=128, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    seed: int = Field(ge=0, le=2147483647, strict=True)
    # Number of whole cards; which cards are free is only known when the run is launched.
    gpu_count: int = Field(default=1, ge=1, le=8, strict=True)
    evaluation_max_new_tokens: int = Field(default=1024, ge=1, le=4096, strict=True)
    base_model: str = Field(default="", max_length=4096)
    model_repository: str = Field(default="", max_length=240,
        pattern=r"^(?:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)?$")
    publish_to_ivp: bool = Field(default=False, strict=True)
    yaml_config: str = Field(min_length=1, max_length=65536)
    # User turn for samples whose labels carry no question; empty keeps the built-in wording (training_convert).
    # `{keys}` in the KIE prompt becomes the field names of the page.
    layout_prompt: str = Field(default="", max_length=4000)
    kie_prompt: str = Field(default="", max_length=4000)

    @model_validator(mode="after")
    def unique_sources(self) -> "TrainingDraft":
        identifiers = [item.dataset_id for item in self.sources]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Select each dataset once; mixing versions of the same dataset is not supported")
        if not any(item.train > 0 for item in self.sources):
            raise ValueError("At least one source must contribute training data")
        return self


class TrainingPinnedSource(TrainingSource):
    content_digest: str
    members_snapshot_id: str
    member_count: int


class TrainingPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    created_at: datetime
    created_by: UUID
    workspace_id: UUID
    workspace: str
    status: Literal["draft"]
    draft: TrainingDraft
    sources: list[TrainingPinnedSource]
    config: dict[str, JsonValue]


def parse_training_yaml(content: str, base_model: str) -> dict[str, JsonValue]:
    """Accept JSON-compatible YAML parameters, rejecting ambiguous or executable configuration."""
    # YAML aliases and duplicate keys make the effective configuration ambiguous.
    for token in yaml.scan(content):
        if isinstance(token, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken)):
            raise ValueError("YAML anchors and aliases are not supported in training configuration")
    root = yaml.compose(content, Loader=yaml.SafeLoader)
    if not isinstance(root, yaml.MappingNode):
        raise ValueError("Training YAML must be a mapping of MS-Swift parameters")
    keys = [key.value for key, _ in root.value]
    if len(keys) != len(set(keys)):
        raise ValueError("Training YAML contains duplicate parameter names")
    data = yaml.safe_load(content)
    if not isinstance(data, dict) or any(not isinstance(key, str) for key in data):
        raise ValueError("Training YAML parameter names must be strings")
    if base_model.strip():
        data = {**data, "model": base_model.strip()}
    if not isinstance(data.get("model"), str) or not data["model"].strip():
        raise ValueError("Training YAML requires a nonempty model")
    reserved = {"dataset", "val_dataset", "cached_dataset", "cached_val_dataset", "split_dataset_ratio", "output_dir", "data_seed"}
    forbidden = {"external_plugins", "custom_register_path", "hub_token", "push_to_hub_token", "resume_from_checkpoint", "ENV", "add_version"}
    conflicts = sorted((reserved | forbidden).intersection(data))
    if conflicts:
        raise ValueError(f"Remove parameters managed by Hub or unavailable in training drafts: {', '.join(conflicts)}")
    # JSON roundtrip rejects YAML dates and other non-JSON values; Pydantic validates nested values.
    from pydantic import TypeAdapter
    return TypeAdapter(dict[str, JsonValue]).validate_json(json.dumps(data, allow_nan=False))
