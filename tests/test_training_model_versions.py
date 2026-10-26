"""Exercise the imported IDP catalog against the original registry when the checkout is present."""

from pathlib import Path

import pytest

from storage_api.training_model_versions import read_model_versions
from dataset_hub_tools.import_model_versions import import_model_versions


def test_imported_registry_has_dla_and_kie_training_and_benchmarks() -> None:
    catalog = read_model_versions()
    assert {version.task for version in catalog.versions} == {"dla", "kie"}
    assert len({(version.task, version.version_id) for version in catalog.versions}) == len(catalog.versions)
    assert any(version.evaluation and version.evaluation.suites for version in catalog.versions if version.task == "dla")
    for version in catalog.versions:
        assert version.training.steps > 0
        if version.task == "kie":
            benchmark = next(run for run in catalog.kie_bench.runs if run.version_id == version.version_id)
            assert benchmark.suites
            assert benchmark.datasets
    assert any(run.baseline for run in catalog.kie_bench.runs)
    assert catalog.kie_bench.deltas


def test_imported_snapshot_matches_original_pipeline() -> None:
    source = Path(__file__).resolve().parents[1] / "IDP-Training-Pipeline"
    if not source.is_dir():
        pytest.skip("Copy IDP-Training-Pipeline into the repository to check the source registry")
    assert import_model_versions(source) == read_model_versions()
