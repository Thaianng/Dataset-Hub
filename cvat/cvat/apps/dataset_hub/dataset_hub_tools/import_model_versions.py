"""Import DLA/KIE version metadata and evaluation reports from an IDP-Training-Pipeline checkout.

The source registry supports the flat v1 data schema and nested train/validation snapshots.
Hidden `.no-registry` versions are excluded, matching the original IDP Playground.
"""

import argparse
from pathlib import Path
from typing import Literal

from pydantic import TypeAdapter, ValidationError

from storage_api.training_model_versions import (
    DlaEvaluation, KieBenchmark, ModelVersion, ModelVersionCatalog, RegistryModel,
    TrainingSnapshot, VersionData, VersionTraining,
)


class RegistryData(RegistryModel):
    train: TrainingSnapshot | None = None
    validation: TrainingSnapshot | None = None
    train_samples: int | None = None
    val_samples: int | None = None
    train_layout_boxes: int | None = None
    val_layout_boxes: int | None = None
    datasets_train: dict[str, int] | None = None
    datasets_val: dict[str, int] | None = None


class RegistryMetrics(RegistryModel):
    epoch: float
    global_step: int
    best_metric_eval_loss: float | None


class RegistryVersion(RegistryModel):
    version_id: str
    model_name: str
    created: str
    status: str
    data: RegistryData
    metrics: RegistryMetrics


def import_model_versions(source: Path) -> ModelVersionCatalog:
    """Read metadata only; missing files or invalid fields fail with their source path."""
    registry = source / "model-registry"
    webapp = source / "deployment" / "webapp"
    evaluations = TypeAdapter(dict[str, DlaEvaluation]).validate_json((webapp / "model_evaluations.json").read_bytes())
    benchmark = KieBenchmark.model_validate_json((webapp / "kie_bench_results.json").read_bytes())
    tasks: dict[str, Literal["dla", "kie"]] = {"chandra-ocr-2-dla": "dla", "qwen35-4b-kie": "kie"}
    versions: list[ModelVersion] = []
    for model, task in tasks.items():
        paths = sorted((registry / model).glob("*/version.json"))
        if not paths:
            raise FileNotFoundError(f"No {task.upper()} version metadata found in {registry / model}")
        for path in paths:
            if (path.parent / ".no-registry").exists() or (path.parent.parent / ".no-registry").exists():
                continue
            try:
                raw = RegistryVersion.model_validate_json(path.read_bytes())
            except ValidationError as error:
                raise ValueError(f"Invalid registry metadata in {path}: {error}") from error
            if raw.model_name != model or raw.version_id != path.parent.name:
                raise ValueError(f"Registry identity disagrees with directory: {path}")
            data = raw.data
            versions.append(ModelVersion(
                version_id=raw.version_id, model_name=raw.model_name, task=task, status=raw.status, created=raw.created,
                training=VersionTraining(epochs=raw.metrics.epoch, steps=raw.metrics.global_step,
                    eval_loss=raw.metrics.best_metric_eval_loss),
                data=VersionData(
                    train=data.train if data.train is not None else TrainingSnapshot(samples=data.train_samples,
                        layout_boxes=data.train_layout_boxes, datasets=data.datasets_train),
                    validation=data.validation if data.validation is not None else TrainingSnapshot(samples=data.val_samples,
                        layout_boxes=data.val_layout_boxes, datasets=data.datasets_val)),
                evaluation=evaluations.get(raw.version_id)))
    return ModelVersionCatalog(versions=sorted(versions, key=lambda version: version.created, reverse=True),
        kie_bench=benchmark)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Copied IDP-Training-Pipeline directory")
    parser.add_argument("--output", type=Path, required=True, help="Destination training_model_versions.json")
    args = parser.parse_args()
    catalog = import_model_versions(args.source)
    temporary = args.output.with_suffix(".json.tmp")
    temporary.write_text(catalog.model_dump_json(indent=2) + "\n", encoding="utf-8")
    temporary.replace(args.output)
    print(f"Imported {len(catalog.versions)} model versions into {args.output}")


if __name__ == "__main__":
    main()
