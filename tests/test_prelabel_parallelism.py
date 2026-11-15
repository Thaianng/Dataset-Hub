"""Endpoint scheduling preserves per-URL limits and existing saved runs."""
from collections import Counter

import pytest
from pydantic import ValidationError
from storage_api.models import PrelabelEndpointConfig
from storage_api.prelabel_endpoint import prelabel_slots


def test_endpoint_slots_and_saved_configuration():
    values = dict(preset=None, url="https://one.example/v1", model="chandra",
                  task="object-detection", prompt="detect", max_tokens=8192, temperature=0)
    legacy = PrelabelEndpointConfig(**values)
    assert len(prelabel_slots(legacy, 6)) == 6
    config = PrelabelEndpointConfig(**values, concurrency=8, additional_endpoints=[
        {"url": "https://two.example/v1", "concurrency": 8},
        {"url": "https://three.example/v1", "concurrency": 2},
    ])
    restored = PrelabelEndpointConfig.model_validate_json(config.model_dump_json())
    assert Counter(slot.url for slot in prelabel_slots(restored, 6)) == {
        "https://one.example/v1": 8, "https://two.example/v1": 8, "https://three.example/v1": 2,
    }
    assert len(config.additional_endpoints) == 2
    for concurrency in (0, 17):
        with pytest.raises(ValidationError):
            PrelabelEndpointConfig(**values, concurrency=concurrency)
