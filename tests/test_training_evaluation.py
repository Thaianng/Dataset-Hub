"""Check real output scoring and geometry validation without a model or mocked API."""

import pytest

from storage_api.evaluation_metrics import EvaluationPrediction, edit_distance
from storage_api.inference_geometry import parse_regions
from storage_api.ivp import InferRequest
from storage_api.training_eval_remote import score_predictions


def test_generation_scores_and_box_contract() -> None:
    reference = '[{"label":"Text","bbox_2d":[0,0,100,100]}]'
    rows = [EvaluationPrediction(response=reference, labels=reference, images=["page.png"]),
        EvaluationPrediction(response="invalid", labels=reference, images=["page.png"]),
        EvaluationPrediction(response="Tiếng Việt", labels="Tiếng Việt", images=["page.png"])]
    box, text = score_predictions(rows)
    assert box.samples == 2 and box.invalid_predictions == 1
    assert box.detection_precision_075 == 1 and box.detection_recall_075 == 0.5
    assert box.detection_f1_075 == pytest.approx(2 / 3)
    assert text.exact_match == 1 and text.cer == 0
    assert edit_distance("abc", "adc!") == 2
    assert parse_regions(f"```json\n{reference}\n```")[0].label == "Text"
    assert parse_regions("[]") == []
    with pytest.raises(ValueError, match="x2 > x1"):
        parse_regions('[{"label":"Text","bbox_2d":[100,0,0,100]}]')
    with pytest.raises(ValueError, match="attached image"):
        InferRequest(task="object-detection", prompt="detect", image=None, max_tokens=64, temperature=0)
