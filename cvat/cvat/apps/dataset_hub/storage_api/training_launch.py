"""Start ms-swift for a plan in its run directory `~/Dataset-Hub/runs/<plan-id>` in the shared workspace.

Hub writes the job files there and leaves; the pod does the rest:
- `convert.py` (training_convert.py) turns the downloaded versions into train/val/test JSONL and
  `config.yaml` = the user's YAML + the dataset/output/seed keys Hub owns.
- `run.sh` picks the plan's GPU count among cards with VRAM used <= 75% and runs `swift sft config.yaml`.
- `start-train.sh` detaches `run.sh`, writing `train.pid`, `train.log` and, when it ends, `train.exit`.

Training needs the data from "Chuẩn bị dữ liệu". When it is not there yet the launch leaves `train.requested`
and the prepare job starts training when its download succeeds, so one click on Train is enough.
"""

import json
from pathlib import Path
from typing import Literal

from storage_api.gpu_status import MAX_USED_FRACTION
from storage_api.training import TrainingPlan
from storage_api.training_prepare import WORKSPACE_ROOT, run_directory

CONVERT_SOURCE = Path(__file__).with_name("training_convert.py")

LaunchOutcome = Literal["started", "waiting_data", "need_prepare", "busy"]
OUTCOMES: dict[str, LaunchOutcome] = {"TRAIN_STARTED": "started", "TRAIN_WAITING": "waiting_data",
    "NEED_PREPARE": "need_prepare", "TRAIN_BUSY": "busy"}


def hub_plan(plan: TrainingPlan) -> dict:
    return {"plan_id": str(plan.id), "name": plan.draft.name, "seed": plan.draft.seed, "gpu_count": plan.draft.gpu_count,
        "evaluation_max_new_tokens": plan.draft.evaluation_max_new_tokens,
        "sources": [source.model_dump(mode="json") for source in plan.sources],
        "prompts": {"layout": plan.draft.layout_prompt, "kie": plan.draft.kie_prompt}, "config": plan.config}


def run_script(gpu_count: int) -> str:
    return f"""#!/usr/bin/env bash
# Written by Dataset Hub. ms-swift takes the card count from NPROC_PER_NODE (torchrun), not from YAML.
set -euo pipefail
cd "$(dirname "$0")"
VENV={WORKSPACE_ROOT}/.venv
echo "== $(date -u +%FT%TZ) convert"
"$VENV/bin/python" convert.py
GPU_COUNT={gpu_count}
# Hold a per-device advisory lock for the lifetime of this run, including model loading.
LOCKS={WORKSPACE_ROOT}/gpu-locks
mkdir -p "$LOCKS"
GPU_ROWS=$(nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader,nounits)
mapfile -t CANDIDATES < <(printf '%s\\n' "$GPU_ROWS" | awk -F', ' '$2 <= $3 * {MAX_USED_FRACTION} {{print $2/$3, $1}}' | sort -n | awk '{{print $2}}')
CARDS=()
for card in "${{CANDIDATES[@]}}"; do
  exec {{gpu_fd}}> "$LOCKS/$card.lock"
  if flock -n "$gpu_fd"; then
    CARDS+=("$card")
    [ "${{#CARDS[@]}}" -lt "$GPU_COUNT" ] || break
  else
    exec {{gpu_fd}}>&-
  fi
done
if [ "${{#CARDS[@]}}" -lt "$GPU_COUNT" ]; then
  echo "Only ${{#CARDS[@]}} unlocked card(s) at or below {MAX_USED_FRACTION:.0%} VRAM, need $GPU_COUNT" >&2; exit 3
fi
export CUDA_VISIBLE_DEVICES="$(IFS=,; echo "${{CARDS[*]}}")"
unset NPROC_PER_NODE WORLD_SIZE RANK LOCAL_RANK NNODES NODE_RANK MASTER_ADDR MASTER_PORT
if [ "$GPU_COUNT" -gt 1 ]; then
  export NPROC_PER_NODE="$GPU_COUNT"
  export MASTER_PORT=$("$VENV/bin/python" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')
fi
echo "== $(date -u +%FT%TZ) CUDA_VISIBLE_DEVICES=$CUDA_VISIBLE_DEVICES NPROC_PER_NODE=${{NPROC_PER_NODE:-1}}"
"$VENV/bin/swift" sft config.yaml
touch eval.started
unset NPROC_PER_NODE WORLD_SIZE RANK LOCAL_RANK NNODES NODE_RANK MASTER_ADDR MASTER_PORT
echo "== $(date -u +%FT%TZ) evaluate held-out test split"
"$VENV/bin/python" evaluate.py > eval.log 2>&1 || echo "Evaluation failed; inspect evaluation.json and eval.log" >&2
"""


# Runs from the launch below or from the end of prepare.sh; the lock keeps the two from both starting a run.
START_SCRIPT = """#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
exec 9> train.lock
flock 9
if [ -f train.pid ] && kill -0 "$(cat train.pid)" 2>/dev/null; then echo TRAIN_BUSY; exit 0; fi
[ -f train.requested ] || { echo TRAIN_CANCELLED; exit 0; }
rm -f train.requested train.exit
: > train.log
touch train.started
setsid nohup bash -c 'bash run.sh; echo $? > train.exit' >> train.log 2>&1 < /dev/null 9>&- &
echo $! > train.pid
echo TRAIN_STARTED
"""


def _heredoc(path: str, content: str, marker: str) -> str:
    assert marker not in content
    return f"cat > {path} <<'{marker}'\n{content}{'' if content.endswith(chr(10)) else chr(10)}{marker}\n"


def launch_script(plan: TrainingPlan) -> str:
    """Write the job files and start training now, after the running download, or report that data is missing."""
    from storage_api.training_evaluation import evaluator_files_script

    return f"""set -eu
RUN={run_directory(plan.id)}
mkdir -p "$RUN" && cd "$RUN" && umask 077
exec 9> train.lock
flock 9
if [ -f train.pid ] && kill -0 "$(cat train.pid)" 2>/dev/null; then echo TRAIN_BUSY; exit 0; fi
# Keep completed attempts addressable in the monitor; checkpoints stay at their original paths.
if [ -f train.log ] && [ ! -f train.requested ]; then
  archive=$(mktemp -d "../{plan.id}--$(date -u +%Y%m%dT%H%M%S)--XXXXXX")
  for file in train.log train.exit train.started hub-plan.json config.yaml sources.json split-manifest.json evaluation.json evaluation-predictions.jsonl eval.log; do
    if [ -f "$file" ]; then cp -p "$file" "$archive/"; fi
  done
  mkdir "$archive/output"
  latest=$(ls -dt "$PWD"/output/v*/ 2>/dev/null | head -n 1 || true)
  if [ -n "$latest" ] && [ "$latest" -nt train.started ]; then
    ln -s "${{latest%/}}" "$archive/output/$(basename "$latest")"
  fi
  rm -f train.log train.exit train.pid
fi
rm -f evaluation.json eval.started eval.pid
{evaluator_files_script()}
{_heredoc("hub-plan.json", json.dumps(hub_plan(plan), ensure_ascii=False, indent=2), "DATASET_HUB_PLAN")}\
{_heredoc("convert.py", CONVERT_SOURCE.read_text(encoding="utf-8"), "DATASET_HUB_CONVERT")}\
{_heredoc("run.sh", run_script(plan.draft.gpu_count), "DATASET_HUB_RUN")}\
{_heredoc("start-train.sh", START_SCRIPT, "DATASET_HUB_START")}\
touch train.requested train.started
flock -u 9
if [ -f job.pid ] && kill -0 "$(cat job.pid)" 2>/dev/null; then echo TRAIN_WAITING; exit 0; fi
if grep -q '"state":"succeeded"' status.json 2>/dev/null; then bash start-train.sh; exit 0; fi
echo NEED_PREPARE
"""


def parse_launch(output: str) -> LaunchOutcome:
    for word in reversed(output.split()):
        if word in OUTCOMES:
            return OUTCOMES[word]
    raise ValueError(f"unexpected launch output: {output[-300:]!r}")
