"""Held-out generation metrics; box scores use label-aware greedy matching at IoU 0.75."""

import json
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

# This module is also copied beside the standalone evaluator in the workspace.


class EvaluationSuite(BaseModel):
    name: str
    samples: int
    invalid_predictions: int
    exact_match: float
    cer: float | None
    detection_precision_075: float | None
    detection_recall_075: float | None
    detection_f1_075: float | None


class EvaluationReport(BaseModel):
    run_name: str
    state: Literal["running", "succeeded", "failed"]
    checkpoint: str | None
    started_at: datetime
    completed_at: datetime | None
    test_sha256: str
    samples: int
    train_samples: int
    val_samples: int
    suites: list[EvaluationSuite]
    error: str | None


class EvaluationPrediction(BaseModel):
    response: str
    labels: str


def edit_distance(reference: str, prediction: str) -> int:
    if reference == prediction:
        return 0
    # ponytail: O(m*n) with O(n) memory; use rapidfuzz if long OCR evaluation becomes a bottleneck.
    previous = list(range(len(prediction) + 1))
    for index, char in enumerate(reference, 1):
        current = [index]
        for column, other in enumerate(prediction, 1):
            current.append(min(current[-1] + 1, previous[column] + 1, previous[column - 1] + (char != other)))
        previous = current
    return previous[-1]


def box_iou(left: tuple[float, float, float, float], right: tuple[float, float, float, float]) -> float:
    intersection = max(0, min(left[2], right[2]) - max(left[0], right[0])) * max(0, min(left[3], right[3]) - max(left[1], right[1]))
    union = (left[2] - left[0]) * (left[3] - left[1]) + (right[2] - right[0]) * (right[3] - right[1]) - intersection
    return intersection / union


def is_box_reference(content: str) -> bool:
    if not content.strip().startswith("["):
        return False
    value = json.loads(content)
    return isinstance(value, list) and bool(value) and all(isinstance(item, dict) and "bbox_2d" in item for item in value)
