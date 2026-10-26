"""Read the imported Frontier DLA/KIE training snapshots and benchmarks.

This catalog contains historical DLA/KIE runs outside Hub's own runs directory.
Refresh it with `python -m dataset_hub_tools.import_model_versions --source <pipeline> --output <catalog>`.
Only metadata is imported; weights and original training directories stay untouched.
"""

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

CATALOG_PATH = Path(__file__).with_name("training_model_versions.json")


class RegistryModel(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True, allow_inf_nan=False)


class TrainingSnapshot(RegistryModel):
    samples: int | None
    layout_boxes: int | None = None
    datasets: dict[str, int] | None = None


class VersionData(RegistryModel):
    train: TrainingSnapshot
    validation: TrainingSnapshot


class VersionTraining(RegistryModel):
    epochs: float
    steps: int
    eval_loss: float | None


class DlaSuite(RegistryModel):
    key: str
    name: str
    pages: int
    noise: bool = False
    metrics: dict[str, float | None]


class DlaEvaluation(RegistryModel):
    suites: list[DlaSuite]
    warning: str | None = None


class ModelVersion(RegistryModel):
    version_id: str
    model_name: str
    task: Literal["dla", "kie"]
    status: str
    created: str
    training: VersionTraining
    data: VersionData
    evaluation: DlaEvaluation | None


class KieScores(RegistryModel):
    em: float | None
    anls: float | None
    doc_all: float | None
    em_norm: float | None = None
    em_filled: float | None = None
    halluc: float | None = None
    em_macro: float | None = None
    json_ok: float | None = None


class KieDataset(RegistryModel):
    documents: int
    fields: int
    metrics: KieScores


class KieSuite(KieDataset):
    name: str


class KieRun(RegistryModel):
    run: str
    label: str
    version_id: str | None
    baseline: bool
    evaluated_at: str
    suites: dict[str, KieSuite]
    datasets: dict[str, KieDataset]


class KieDelta(RegistryModel):
    delta: float
    ci95: tuple[float, float]


class KieBenchInfo(RegistryModel):
    documents: int


class KieBenchmark(RegistryModel):
    bench: KieBenchInfo
    runs: list[KieRun]
    deltas: dict[str, dict[str, KieDelta]]


class ModelVersionCatalog(RegistryModel):
    versions: list[ModelVersion]
    kie_bench: KieBenchmark


class ModelRegistryError(RuntimeError):
    pass


def read_model_versions() -> ModelVersionCatalog:
    """Validate the packaged catalog without depending on a live Coder session or inference endpoint."""
    try:
        return ModelVersionCatalog.model_validate_json(CATALOG_PATH.read_bytes())
    except (OSError, ValidationError) as error:
        raise ModelRegistryError(f"Cannot read training model catalog {CATALOG_PATH}: {error}") from error
