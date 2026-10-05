"""ms-swift logging.jsonl read back from the workspace must become chart series and run summaries."""

import json
import pytest

from storage_api.training_runs import metrics_script, parse_run_list, parse_run_metrics, run_phase

LOGGING = (
    '{"loss": 0.689, "grad_norm": 2.46, "learning_rate": 1.25e-05, "token_acc": 0.767, "epoch": 0.0069, '
    '"global_step/max_steps": "1/146", "elapsed_time": "7s", "remaining_time": "17m 7s", "memory(GiB)": 14.09}\n'
    '{"eval_loss": 0.469, "eval_token_acc": 0.824, "epoch": 0.34, "global_step/max_steps": "50/146", '
    '"elapsed_time": "4m 9s", "remaining_time": "7m 59s", "memory(GiB)": 41.63}\n'
    '{"last_model_checkpoint": "/r/output/v0/checkpoint-146", "best_model_checkpoint": "/r/output/v0/checkpoint-100"}\n'
    '{"loss": 0.4, "global_step/max_'
)


def test_metrics_become_series_and_ignore_partial_line() -> None:
    output = ("@@state\nno\tno\t0\tsucceeded\tno\truns/smoke/output/v0\n@@devices\nCUDA_VISIBLE_DEVICES=0 NPROC_PER_NODE=1\n@@args\n"
              '{"model": "Qwen/Qwen3.5-0.8B", "tuner_type": "lora", "report_to": ["tensorboard"]}\n'
              "@@logging\n" + LOGGING + "\n@@log\n\x1b[32m[INFO:swift] done\x1b[0m\n")
    metrics = parse_run_metrics("smoke", output)
    assert metrics is not None and not metrics.running
    assert (metrics.phase, metrics.exit_code) == ("finished", 0)
    assert [(p.step, p.loss, p.eval_loss) for p in metrics.points] == [(1, 0.689, None), (50, None, 0.469)]
    assert (metrics.step, metrics.max_steps, metrics.remaining) == (50, 146, "7m 59s")
    assert metrics.config == {"model": "Qwen/Qwen3.5-0.8B", "tuner_type": "lora"}
    assert metrics.best_checkpoint.endswith("checkpoint-100") and metrics.last_checkpoint.endswith("checkpoint-146")
    assert metrics.devices == "CUDA_VISIBLE_DEVICES=0 NPROC_PER_NODE=1"
    assert metrics.log_tail == "[INFO:swift] done"


def test_missing_run() -> None:
    assert parse_run_metrics("x", "@@missing\n") is None


@pytest.mark.parametrize(("state", "row", "phase"), [
    ("no\tno\t\t\tno\tsmoke/output/v0", {"train_runtime": "723.8", "train_loss": "0.4891"}, "finished"),
    ("no\tno\t\t\tno\tsmoke/output/v0", {"loss": "0.4891"}, "stopped"),
    ("no\tno\t3\t\tno\tsmoke/output/v0", {"train_runtime": "723.8", "train_loss": "0.4891"}, "failed"),
    ("yes\tno\t\t\tno\tsmoke/output/v0", {"train_runtime": "723.8", "train_loss": "0.4891"}, "training"),
])
def test_manual_completion_matches_list_and_metrics(state: str, row: dict[str, str], phase: str) -> None:
    summary = json.dumps({**row, "global_step/max_steps": "146/146"})
    [run] = parse_run_list(f"smoke\t100\t{state}\t{summary}\n")
    metrics = parse_run_metrics("smoke", f"@@state\n{state}\n@@logging\n{summary}\n"
        '{"last_model_checkpoint": "/r/output/v0/checkpoint-146"}\n')
    assert metrics is not None
    assert run.phase == metrics.phase == phase
    assert run.step == metrics.step == 146


def test_run_list_puts_running_first() -> None:
    output = ('old\t100\tno\tno\t\t\tno\told/output/v0\t{"global_step/max_steps": "146/146"}\n'
              'live\t50\tyes\tno\t\tsucceeded\tno\tlive/output/v1\t{"global_step/max_steps": "20/146"}\n'
              'wait\t40\tno\tyes\t\trunning\tyes\t\t\n'
              'bad name!\t1\tno\tno\t\t\tno\t\t{}\n')
    runs = parse_run_list(output)
    assert [(r.name, r.phase, r.running, r.step) for r in runs] == [
        ("live", "training", True, 20), ("wait", "waiting_data", True, None), ("old", "stopped", False, 146)]


@pytest.mark.parametrize(("alive", "requested", "exit_code", "prepare_alive", "points", "phase"), [
    (True, False, None, False, False, "starting"),
    (True, False, None, False, True, "training"),
    (False, True, None, True, False, "waiting_data"),
    (False, True, None, False, False, "failed"),  # the download ended without starting training
    (False, False, 0, False, True, "finished"),
    (False, False, 3, False, False, "failed"),
    (False, False, None, False, True, "stopped"),
])
def test_run_phase(alive: bool, requested: bool, exit_code: int | None, prepare_alive: bool, points: bool, phase: str) -> None:
    assert run_phase(alive, requested, exit_code, prepare_alive, points) == phase


@pytest.mark.parametrize("name", ["../etc", "a;rm -rf ~", "", "-x", "a b"])
def test_unsafe_run_names_never_reach_the_shell(name: str) -> None:
    with pytest.raises(ValueError):
        metrics_script(name)
