"""Validate user YAML and dataset selection before any remote work is scheduled."""

from uuid import uuid4

import pytest
import yaml
from pydantic import ValidationError

from storage_api.training import TrainingDraft, parse_training_yaml


def test_valid_multi_dataset_draft() -> None:
    draft = TrainingDraft.model_validate({"name": "KIE experiment", "recipe": "kie", "seed": 42,
        "yaml_config": "model: Qwen/Qwen2.5-VL-3B-Instruct\nlearning_rate: 0.0001\n",
        "sources": [
            {"dataset_id": str(uuid4()), "version": "v1", "take_percent": 50, "train": 80, "val": 20, "test": 0},
            {"dataset_id": str(uuid4()), "version": "v3", "take_percent": 100, "train": 0, "val": 0, "test": 100},
        ]})
    assert parse_training_yaml(draft.yaml_config, "")["learning_rate"] == 0.0001
    assert TrainingDraft.model_validate_json(draft.model_dump_json()) == draft
    assert draft.task is None
    assert not draft.publish_to_ivp
    selected = draft.model_copy(update={"task": "text-recognition"})
    assert TrainingDraft.model_validate_json(selected.model_dump_json()).task == "text-recognition"


@pytest.mark.parametrize("content", [
    "model: a\nmodel: b", "model: a\ndataset: /tmp/private.jsonl", "model: a\noutput_dir: /tmp/out",
    "model: a\nexternal_plugins: /tmp/plugin.py", "model: a\nhub_token: secret", "- model: a",
    "model: a\nENV: {NPROC_PER_NODE: 8}", "model: a\nadd_version: false",
    "model: 1", "model: &a a\nother: *a", "model: !!python/object/apply:os.system ['echo bad']",
])
def test_invalid_yaml_rejected(content: str) -> None:
    with pytest.raises((ValueError, TypeError, yaml.YAMLError)):
        parse_training_yaml(content, "")


@pytest.mark.parametrize("train,val,test", [(80, 10, 9), (100, 1, -1), (0, 50, 50)])
def test_invalid_training_split_rejected(train: int, val: int, test: int) -> None:
    with pytest.raises(ValidationError):
        TrainingDraft.model_validate({"name": "Test", "recipe": "kie", "seed": 42, "yaml_config": "model: a",
            "sources": [{"dataset_id": str(uuid4()), "version": "v1", "take_percent": 100,
                "train": train, "val": val, "test": test}]})


@pytest.mark.parametrize("recipe,ok", [("KIE hóa đơn điện tử", True), ("Bảng · HTML", True), ("", False), ("   ", False), ("x" * 81, False)])
def test_recipe_is_free_text(recipe: str, ok: bool) -> None:
    body = {"name": "Test", "recipe": recipe, "seed": 42, "yaml_config": "model: a",
        "sources": [{"dataset_id": str(uuid4()), "version": "v1", "take_percent": 100, "train": 100, "val": 0, "test": 0}]}
    if ok:
        assert TrainingDraft.model_validate(body).recipe == recipe
    else:
        with pytest.raises(ValidationError):
            TrainingDraft.model_validate(body)


def test_base_model_field_is_the_effective_model() -> None:
    assert parse_training_yaml("learning_rate: 0.0001", "/models/local")["model"] == "/models/local"
    assert parse_training_yaml("model: remote", "/models/local")["model"] == "/models/local"
