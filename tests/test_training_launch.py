"""Train launch: the generated scripts run for real in a fake HOME, with fake nvidia-smi and swift.

Covers the whole path the pod takes: launch -> start-train.sh -> run.sh -> convert.py -> `swift sft config.yaml`,
then the monitor's list/metrics scripts reading the run back.
"""

import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from storage_api.training import TrainingPlan
from storage_api.training_convert import build_config, source_documents, split_documents
from storage_api.training_launch import launch_script, parse_launch
from storage_api.training_prepare import launch_script as prepare_launch_script
from storage_api.training_runs import LIST_SCRIPT, metrics_script, parse_run_list, parse_run_metrics, parse_stop, stop_script

DATASET = str(uuid4())

FAKE_SWIFT = """#!/usr/bin/env bash
# Records what it was started with, then writes ms-swift's logging.jsonl.
[ "$1 $2" = "sft config.yaml" ] || exit 9
printf '%s\\n' "$CUDA_VISIBLE_DEVICES ${NPROC_PER_NODE:-}" > swift.env
while [ -f hold ]; do sleep 0.05; done
mkdir -p output/v0-test
echo '{"model": "m", "dataset": ["train.jsonl"]}' > output/v0-test/args.json
echo '{"loss": 0.5, "global_step/max_steps": "1/2"}' >> output/v0-test/logging.jsonl
echo '{"loss": 0.4, "eval_loss": 0.45, "global_step/max_steps": "2/2"}' >> output/v0-test/logging.jsonl
"""


def fake_nvidia_smi(used: tuple[int, int]) -> str:
    rows = "".join(f"{index}, {mib}, 143771\\n" for index, mib in enumerate(used))
    return f"#!/usr/bin/env bash\nprintf '{rows}'\n"


def plan(gpu_count: int = 1, val: int = 20, test: int = 20) -> TrainingPlan:
    source = {"dataset_id": DATASET, "version": "v1.0.0", "take_percent": 100, "train": 100 - val - test, "val": val, "test": test}
    return TrainingPlan.model_validate({
        "id": str(uuid4()), "created_at": datetime.now(UTC).isoformat(), "created_by": str(uuid4()),
        "workspace_id": str(uuid4()), "workspace": "idp-lab/frontier", "status": "draft",
        "config": {"model": "m", "tuner_type": "lora", "seed": 7},
        "draft": {"name": "n", "recipe": "kie", "seed": 1, "gpu_count": gpu_count, "yaml_config": "model: m", "sources": [source]},
        "sources": [{**source, "content_digest": "d", "members_snapshot_id": "s", "member_count": 10}],
    })


def write_dataset(root: Path, pages: int = 10) -> None:
    """COCO as Hub stores it: layout boxes keyed by SHA-256, plus a QA set keyed by basename."""
    images, layout, qa = [], [], []
    for index in range(pages):
        content = f"page-{index}".encode()
        path = root / "images" / "scan" / f"p{index}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        images.append({"id": index + 1, "file_name": hashlib.sha256(content).hexdigest(), "width": 100, "height": 200})
        layout.append({"id": index + 1, "image_id": index + 1, "category_id": 1, "bbox": [10, 20, 50, 100]})
        qa.append({"id": index + 1, "image_id": index + 1, "category_id": 1, "text": f"answer {index}",
            "document_annotation": {"kind": "qa", "key": "Số hoá đơn?"}})
    (root / "annotations").mkdir(parents=True)
    (root / "annotations" / "a__layout.json").write_text(json.dumps(
        {"images": images, "annotations": layout, "categories": [{"id": 1, "name": "Text"}]}))
    (root / "annotations" / "b__qa.json").write_text(json.dumps(
        {"images": [{"id": n + 1, "file_name": f"./images/p{n}.png"} for n in range(pages)], "annotations": qa,
         "categories": [{"id": 1, "name": "QA"}]}))


@pytest.fixture
def workspace(tmp_path: Path) -> dict[str, str]:
    root = tmp_path / "Dataset-Hub"
    venv = root / ".venv" / "bin"
    venv.mkdir(parents=True)
    (venv / "python").symlink_to(sys.executable)
    (venv / "swift").write_text(FAKE_SWIFT)
    (venv / "swift").chmod(0o755)
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "nvidia-smi").write_text(fake_nvidia_smi((1000, 140000)))
    (tools / "nvidia-smi").chmod(0o755)
    return {**os.environ, "HOME": str(tmp_path), "PATH": f"{tools}:{os.environ['PATH']}"}


def sh(script: str, env: dict[str, str]) -> str:
    return subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, check=True, timeout=30).stdout


def run_dir(env: dict[str, str], training: TrainingPlan) -> Path:
    return Path(env["HOME"]) / "Dataset-Hub" / "runs" / str(training.id)


def prepared(env: dict[str, str], training: TrainingPlan) -> Path:
    run = run_dir(env, training)
    write_dataset(run / "data" / DATASET)
    (run / "status.json").write_text('{"state":"succeeded","step":"done","updated_at":"2026-09-24T00:00:00Z"}\n')
    return run


def wait_for(path: Path) -> None:
    deadline = time.monotonic() + 20
    while not path.exists():
        assert time.monotonic() < deadline, f"{path.name} never appeared"
        time.sleep(0.05)


def test_prepared_plan_trains_and_the_monitor_reads_it_back(workspace: dict[str, str]) -> None:
    training = plan()
    run = prepared(workspace, training)
    (run / "hold").touch()
    assert parse_launch(sh(launch_script(training), workspace)) == "started"
    wait_for(run / "swift.env")
    # While swift runs, a second Train is refused and a re-download too.
    assert parse_launch(sh(launch_script(training), workspace)) == "busy"
    assert "TRAINING" in sh(prepare_launch_script(training, "http://hub"), workspace).split()
    [summary] = parse_run_list(sh(LIST_SCRIPT, workspace))
    assert (summary.name, summary.phase) == (str(training.id), "starting")
    (run / "hold").unlink()
    wait_for(run / "train.exit")

    # Card 1 is 97% full, so the one card is GPU 0.
    assert (run / "swift.env").read_text() == "0 \n"
    config = json.loads((run / "config.yaml").read_text())
    assert config == {"model": "m", "tuner_type": "lora", "seed": 7, "dataset": ["train.jsonl"], "output_dir": "output",
        "data_seed": 1, "split_dataset_ratio": 0, "val_dataset": ["val.jsonl"]}
    counts = {name: len((run / f"{name}.jsonl").read_text().splitlines()) for name in ("train", "val", "test")}
    # 10 pages, 60/20/20 per page; each page gives one QA and one layout sample.
    assert counts == {"train": 12, "val": 4, "test": 4}

    metrics = parse_run_metrics(str(training.id), sh(metrics_script(str(training.id)), workspace))
    assert metrics is not None
    assert (metrics.phase, metrics.exit_code, metrics.step, metrics.max_steps) == ("finished", 0, 2, 2)
    assert metrics.devices == "CUDA_VISIBLE_DEVICES=0 NPROC_PER_NODE=1"
    assert "samples train=12 val=4 test=4" in metrics.log_tail


def test_retrain_ignores_the_previous_version_until_the_new_one_logs(workspace: dict[str, str]) -> None:
    training = plan()
    run = prepared(workspace, training)
    assert parse_launch(sh(launch_script(training), workspace)) == "started"
    wait_for(run / "train.exit")
    time.sleep(1.1)  # mtime resolution of `test -nt`
    (run / "hold").touch()
    assert parse_launch(sh(launch_script(training), workspace)) == "started"
    wait_for(run / "swift.env")
    metrics = parse_run_metrics(str(training.id), sh(metrics_script(str(training.id)), workspace))
    assert metrics is not None and (metrics.phase, metrics.points) == ("starting", [])
    (run / "hold").unlink()


def test_two_cards_run_under_torchrun(workspace: dict[str, str]) -> None:
    (Path(workspace["PATH"].split(":")[0]) / "nvidia-smi").write_text(fake_nvidia_smi((90000, 1000)))
    training = plan(gpu_count=2)
    run = prepared(workspace, training)
    sh(launch_script(training), workspace)
    wait_for(run / "train.exit")
    # Least used first.
    assert (run / "swift.env").read_text() == "1,0 2\n"


def test_too_few_usable_cards_fail_the_run(workspace: dict[str, str]) -> None:
    training = plan(gpu_count=2)
    run = prepared(workspace, training)
    sh(launch_script(training), workspace)
    wait_for(run / "train.exit")
    metrics = parse_run_metrics(str(training.id), sh(metrics_script(str(training.id)), workspace))
    assert metrics is not None and (metrics.phase, metrics.exit_code) == ("failed", 3)
    assert "Only 1 unlocked card(s) at or below 75% VRAM, need 2" in metrics.log_tail


def test_train_without_data_asks_for_download_or_waits_for_it(workspace: dict[str, str]) -> None:
    training = plan()
    assert parse_launch(sh(launch_script(training), workspace)) == "need_prepare"
    run = run_dir(workspace, training)
    download = subprocess.Popen(["sleep", "30"])
    try:
        (run / "job.pid").write_text(f"{download.pid}\n")
        (run / "prepare.log").write_text("== download 1/1\n")
        assert parse_launch(sh(launch_script(training), workspace)) == "waiting_data"
        [summary] = parse_run_list(sh(LIST_SCRIPT, workspace))
        assert summary.phase == "waiting_data" and summary.running
        metrics = parse_run_metrics(str(training.id), sh(metrics_script(str(training.id)), workspace))
        assert metrics is not None and metrics.log_tail == "== download 1/1"
    finally:
        download.kill()
        download.wait()
    # The download died without starting training.
    assert parse_run_list(sh(LIST_SCRIPT, workspace))[0].phase == "failed"


def test_stop_kills_the_whole_run_and_keeps_it_on_the_monitor(workspace: dict[str, str]) -> None:
    training = plan()
    run = prepared(workspace, training)
    (run / "hold").touch()
    sh(launch_script(training), workspace)
    wait_for(run / "swift.env")
    pid = int((run / "train.pid").read_text())
    assert parse_stop(sh(stop_script(str(training.id)), workspace)) == "stopped"
    # The whole process group is gone, swift included, though the hold file was never removed.
    assert subprocess.run(["bash", "-c", f"kill -0 -- -{pid}"], capture_output=True).returncode != 0
    metrics = parse_run_metrics(str(training.id), sh(metrics_script(str(training.id)), workspace))
    assert metrics is not None and (metrics.phase, metrics.exit_code) == ("stopped", None)
    assert "stopped from Hub" in metrics.log_tail
    assert parse_stop(sh(stop_script(str(training.id)), workspace)) == "not_running"
    assert parse_stop(sh(stop_script("no-such-run"), workspace)) == "missing"


def test_stop_cancels_a_run_waiting_for_data(workspace: dict[str, str]) -> None:
    training = plan()
    assert parse_launch(sh(launch_script(training), workspace)) == "need_prepare"
    assert parse_stop(sh(stop_script(str(training.id)), workspace)) == "cancelled"
    [summary] = parse_run_list(sh(LIST_SCRIPT, workspace))
    assert summary.phase == "stopped"


def test_download_job_starts_training_when_requested() -> None:
    job = prepare_launch_script(plan(), "http://hub").split("<<'DATASET_HUB_JOB'\n", 1)[1]
    finish = job[job.index("finish() {"):job.index("trap finish EXIT")]
    assert finish.index("status succeeded") < finish.index("rm -f job.pid") < finish.index("bash start-train.sh")


def test_launch_script_is_valid_bash() -> None:
    subprocess.run(["bash", "-n"], input=launch_script(plan()), text=True, check=True)


def test_split_is_per_document_and_reproducible(tmp_path: Path) -> None:
    write_dataset(tmp_path, pages=50)
    documents = source_documents(tmp_path)
    assert len(documents) == 50 and all(len(samples) == 2 for samples in documents.values())
    source = {"dataset_id": DATASET, "version": "v1", "take_percent": 50, "train": 80, "val": 10, "test": 10}
    first = split_documents(list(documents), source, 42)
    assert first == split_documents(list(reversed(documents)), source, 42)
    assert {name: len(paths) for name, paths in first.items()} == {"train": 21, "val": 2, "test": 2}
    assert split_documents(list(documents), source, 43) != first
    assert len(set().union(*map(set, first.values()))) == 25
    only_val = split_documents(list(documents), {**source, "take_percent": 100, "train": 0, "val": 100, "test": 0}, 1)
    assert (len(only_val["train"]), len(only_val["val"])) == (0, 50)


def test_samples_carry_layout_qa_and_kie(tmp_path: Path) -> None:
    write_dataset(tmp_path, pages=1)
    kie = {"images": [{"id": 1, "file_name": "scan/p0.png"}], "categories": [{"id": 1, "name": "KIE"}], "annotations": [
        {"id": 1, "image_id": 1, "category_id": 1, "text": "INV-7", "document_annotation": {"kind": "kv", "key": "invoice_no"}},
        {"id": 2, "image_id": 1, "category_id": 1, "text": "Acme", "document_annotation": {"kind": "kv", "key": "seller"}}]}
    (tmp_path / "annotations" / "c__kie.json").write_text(json.dumps(kie))
    [samples] = source_documents(tmp_path).values()
    answers = [sample["messages"][1]["content"] for sample in samples]
    assert answers[0] == "answer 0"
    assert samples[0]["messages"][0]["content"] == "<image>Số hoá đơn?"
    assert "invoice_no, seller" in samples[1]["messages"][0]["content"]
    assert json.loads(answers[1]) == {"invoice_no": "INV-7", "seller": "Acme"}
    assert json.loads(answers[2]) == [{"label": "Text", "bbox_2d": [100, 100, 600, 600]}]
    assert all(sample["images"] == [str(tmp_path / "images" / "scan" / "p0.png")] for sample in samples)


def test_config_without_val_leaves_evaluation_to_ms_swift() -> None:
    config = build_config({"model": "m", "output_dir": "x"}, 5, has_val=False)
    assert config == {"model": "m", "seed": 5, "dataset": ["train.jsonl"], "output_dir": "output", "data_seed": 5,
        "split_dataset_ratio": 0}


def test_spatial_kie_trains_extraction_and_box_grounding(tmp_path: Path) -> None:
    from storage_api.training_convert import image_samples

    samples = image_samples(tmp_path / "page.png", {"width": 100, "height": 200}, [{"label": "KIE",
        "text": "Nguyễn An", "bbox": [10, 20, 30, 40], "document_annotation": {"kind": "kie", "key": "customer_name"}}], {})
    assert len(samples) == 2
    assert json.loads(samples[0]["messages"][1]["content"]) == {"customer_name": "Nguyễn An"}
    assert json.loads(samples[1]["messages"][1]["content"]) == [{"label": "customer_name", "bbox_2d": [100, 100, 400, 300], "text": "Nguyễn An"}]


def test_plan_prompts_replace_the_built_in_ones(tmp_path: Path) -> None:
    write_dataset(tmp_path, pages=1)
    kie = {"images": [{"id": 1, "file_name": "scan/p0.png"}], "categories": [{"id": 1, "name": "KIE"}], "annotations": [
        {"id": 1, "image_id": 1, "category_id": 1, "text": "INV-7", "document_annotation": {"kind": "kv", "key": "invoice_no"}}]}
    (tmp_path / "annotations" / "c__kie.json").write_text(json.dumps(kie))
    prompts = {"layout": "Detect regions.", "kie": 'Return {"<key>": "<value>"} for: {keys}'}
    [samples] = source_documents(tmp_path, prompts).values()
    questions = [sample["messages"][0]["content"] for sample in samples]
    assert questions == ["<image>Số hoá đơn?", '<image>Return {"<key>": "<value>"} for: invoice_no', "<image>Detect regions."]
    # Empty prompts keep the built-in wording.
    [samples] = source_documents(tmp_path, {"layout": "", "kie": ""}).values()
    assert samples[2]["messages"][0]["content"].startswith("<image>Phân tích bố cục")


def test_launch_carries_the_plan_prompts() -> None:
    training = plan()
    training = training.model_copy(update={"draft": training.draft.model_copy(update={"kie_prompt": "K: {keys}"})})
    assert '"kie": "K: {keys}"' in launch_script(training)


def test_retrain_preserves_previous_metrics_and_configuration(workspace: dict[str, str]) -> None:
    training = plan()
    run = prepared(workspace, training)
    sh(launch_script(training), workspace)
    wait_for(run / "train.exit")
    time.sleep(0.05)
    (run / "hold").touch()
    sh(launch_script(training), workspace)
    try:
        archived = [item for item in parse_run_list(sh(LIST_SCRIPT, workspace)) if item.name != str(training.id)]
        assert len(archived) == 1 and archived[0].phase == "finished"
        metrics = parse_run_metrics(archived[0].name, sh(metrics_script(archived[0].name), workspace))
        assert metrics is not None and metrics.step == 2 and len(metrics.points) == 2
        assert metrics.config["model"] == "m" and metrics.sources[0].version == "v1.0.0"
    finally:
        (run / "hold").unlink()
        wait_for(run / "train.exit")


def test_concurrent_runs_do_not_share_reserved_gpu(workspace: dict[str, str]) -> None:
    first, second = plan(), plan()
    run1, run2 = prepared(workspace, first), prepared(workspace, second)
    (run1 / "hold").touch()
    sh(launch_script(first), workspace)
    wait_for(run1 / "swift.env")
    try:
        sh(launch_script(second), workspace)
        wait_for(run2 / "train.exit")
        assert (run2 / "train.exit").read_text().strip() == "3"
        assert not (run2 / "swift.env").exists()
    finally:
        (run1 / "hold").unlink()
        wait_for(run1 / "train.exit")
    sh(launch_script(second), workspace)
    wait_for(run2 / "train.exit")
    assert (run2 / "train.exit").read_text().strip() == "0"


def test_cancelled_preparation_cannot_start_training(workspace: dict[str, str]) -> None:
    training = plan()
    sh(launch_script(training), workspace)
    assert parse_stop(sh(stop_script(str(training.id)), workspace)) == "cancelled"
    assert "TRAIN_CANCELLED" in sh(f'bash "{run_dir(workspace, training)}/start-train.sh"', workspace)
    assert not (run_dir(workspace, training) / "train.pid").exists()


def test_single_gpu_clears_inherited_distributed_environment(workspace: dict[str, str]) -> None:
    training = plan()
    run = prepared(workspace, training)
    sh(launch_script(training), {**workspace, "NPROC_PER_NODE": "8", "WORLD_SIZE": "8"})
    wait_for(run / "train.exit")
    assert (run / "swift.env").read_text() == "0 \n"


def test_pages_of_a_document_stay_in_the_same_split(tmp_path: Path) -> None:
    write_dataset(tmp_path, pages=10)
    path = tmp_path / "annotations" / "a__layout.json"
    coco = json.loads(path.read_text())
    for image in coco["images"]:
        image["document_id"] = f"document-{(image['id'] - 1) // 2}"
    path.write_text(json.dumps(coco))
    documents = source_documents(tmp_path)
    assert len(documents) == 5
    assert all(len(samples) == 4 for samples in documents.values())
    splits = split_documents(list(documents), {"dataset_id": DATASET, "version": "v1", "take_percent": 100,
        "train": 60, "val": 20, "test": 20}, 42)
    assert [len(splits[name]) for name in ("train", "val", "test")] == [3, 1, 1]


def test_stop_refuses_a_stale_pid_pointing_at_an_unrelated_process(workspace: dict[str, str]) -> None:
    training = plan()
    run = prepared(workspace, training)
    process = subprocess.Popen(['sleep', '30'])
    try:
        (run / 'train.pid').write_text(str(process.pid))
        with pytest.raises(subprocess.CalledProcessError) as error:
            sh(stop_script(str(training.id)), workspace)
        assert 'Refusing to stop PID' in error.value.stderr
        assert process.poll() is None
    finally:
        process.terminate()
        process.wait()


def test_missing_local_base_model_fails_before_training(workspace: dict[str, str]) -> None:
    training = plan()
    training = training.model_copy(update={'config': {**training.config, 'model': '/missing-hub-model'}})
    run = prepared(workspace, training)
    sh(launch_script(training), workspace)
    wait_for(run / 'train.exit')
    assert (run / 'train.exit').read_text().strip() != '0'
    assert not (run / 'swift.env').exists()
    assert 'Base model folder must contain config.json' in (run / 'train.log').read_text()
