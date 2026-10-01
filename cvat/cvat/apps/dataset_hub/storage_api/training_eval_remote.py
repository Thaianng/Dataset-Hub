"""Generate answers for every held-out test sample with the selected ms-swift checkpoint."""

import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from storage_api.evaluation_metrics import EvaluationPrediction, EvaluationReport, EvaluationSuite, box_iou, edit_distance, is_box_reference
from storage_api.inference_geometry import parse_regions


class EvaluationModelConfig(BaseModel):
    model: str = Field(min_length=1)


class EvaluationPlan(BaseModel):
    config: EvaluationModelConfig
    evaluation_max_new_tokens: int = Field(default=1024, ge=1, le=4096)


def score_predictions(rows: list[EvaluationPrediction]) -> list[EvaluationSuite]:
    suites: list[EvaluationSuite] = []
    for name in ("Box", "Text / QA"):
        selected = [row for row in rows if is_box_reference(row.labels) == (name == "Box")]
        if not selected:
            continue
        exact = sum(row.labels.strip() == row.response.strip() for row in selected) / len(selected)
        invalid = matched = expected_count = predicted_count = edits = characters = 0
        for row in selected:
            if name == "Text / QA":
                invalid += int(not row.response.strip())
                edits += edit_distance(row.labels, row.response)
                characters += len(row.labels)
                continue
            expected = parse_regions(row.labels)
            expected_count += len(expected)
            try:
                predicted = parse_regions(row.response)
            except (ValueError, ValidationError) as error:
                print(f"Invalid box prediction: {error}", file=sys.stderr, flush=True)
                invalid += 1
                continue
            predicted_count += len(predicted)
            candidates = sorted(((box_iou(truth.bbox_2d, guess.bbox_2d), ti, pi)
                for ti, truth in enumerate(expected) for pi, guess in enumerate(predicted)
                if truth.label == guess.label), reverse=True)
            used_truth: set[int] = set()
            used_predictions: set[int] = set()
            for overlap, ti, pi in candidates:
                if overlap >= 0.75 and ti not in used_truth and pi not in used_predictions:
                    used_truth.add(ti)
                    used_predictions.add(pi)
                    matched += 1
        box = name == "Box"
        precision = matched / predicted_count if predicted_count else 0.0
        recall = matched / expected_count if expected_count else 0.0
        suites.append(EvaluationSuite(name=name, samples=len(selected), invalid_predictions=invalid,
            exact_match=exact, cer=edits / max(1, characters) if not box else None,
            detection_precision_075=precision if box else None, detection_recall_075=recall if box else None,
            detection_f1_075=2 * precision * recall / (precision + recall) if box and precision + recall else (0.0 if box else None)))
    return suites


def save_report(path: Path, report: EvaluationReport) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    temporary.replace(path)


def checkpoint_for_run(run: Path) -> Path:
    versions = list((run / "output").glob("v*"))
    if not versions:
        raise FileNotFoundError(f"No training output found: {run}")
    version = max(versions, key=lambda path: path.stat().st_mtime)
    best: str | None = None
    last: str | None = None
    for line in (version / "logging.jsonl").read_text().splitlines():
        row = json.loads(line)
        best = row.get("best_model_checkpoint") or best
        last = row.get("last_model_checkpoint") or last
    checkpoint = best or last
    if not checkpoint:
        raise ValueError(f"Finished run has no best or last checkpoint: {run}")
    return Path(checkpoint).resolve()


def evaluate(run: Path) -> None:
    report = EvaluationReport(run_name=run.name, state="running", checkpoint=None,
        started_at=datetime.now(UTC), completed_at=None, test_sha256="",
        samples=0, train_samples=0, val_samples=0, suites=[], error=None)
    path = run / "evaluation.json"
    save_report(path, report)
    try:
        test = run / "test.jsonl"
        content = test.read_bytes()
        samples = [json.loads(line) for line in content.decode().splitlines() if line.strip()]
        checkpoint = checkpoint_for_run(run)
        split_counts = {name: sum(bool(line.strip()) for line in (run / f"{name}.jsonl").read_text().splitlines()) for name in ("train", "val")}
        report = report.model_copy(update={"checkpoint": str(checkpoint), "test_sha256": hashlib.sha256(content).hexdigest(),
            "samples": len(samples), "train_samples": split_counts["train"], "val_samples": split_counts["val"]})
        save_report(path, report)
        if not samples:
            raise ValueError("Test split has no samples. Allocate test data and train a new plan before evaluating.")
        if not checkpoint.is_dir():
            raise FileNotFoundError(f"Checkpoint does not exist: {checkpoint}")
        plan = EvaluationPlan.model_validate_json((run / "hub-plan.json").read_text())
        result_path = run / "evaluation-predictions.jsonl"
        if result_path.exists():
            result_path.unlink()
        command = [str(Path.home() / "Dataset-Hub/.venv/bin/swift"), "infer",
            "--val_dataset", str(test), "--result_path", str(result_path), "--write_batch_size", "1",
            "--max_batch_size", "1", "--infer_backend", "transformers", "--temperature", "0",
            "--max_new_tokens", str(plan.evaluation_max_new_tokens), "--load_data_args", "false", "--split_dataset_ratio", "0", "--strict", "true"]
        if (checkpoint / "adapter_config.json").is_file():
            command += ["--model", plan.config.model, "--adapters", str(checkpoint)]
        else:
            command += ["--model", str(checkpoint)]
        subprocess.run(command, cwd=run, check=True)
        rows = [EvaluationPrediction.model_validate_json(line) for line in result_path.read_text().splitlines() if line.strip()]
        if len(rows) != len(samples):
            raise ValueError(f"Evaluation returned {len(rows)} predictions for {len(samples)} test samples")
        if test.read_bytes() != content:
            raise ValueError("Test split changed while evaluation was running")
        completed = report.model_copy(update={"state": "succeeded", "completed_at": datetime.now(UTC), "suites": score_predictions(rows)})
        save_report(path, completed)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        failed = report.model_copy(update={"state": "failed", "completed_at": datetime.now(UTC), "error": str(error)})
        save_report(path, failed)
        raise


if __name__ == "__main__":
    evaluate(Path.cwd())
