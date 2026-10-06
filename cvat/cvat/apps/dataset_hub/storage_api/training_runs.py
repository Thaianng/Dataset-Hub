"""Training metrics for the monitor screen, read from ms-swift's `logging.jsonl` in the workspace.

ms-swift writes one JSON line per logging step (and per evaluation) to
`runs/<run>/output/v*/logging.jsonl`; Hub reads the newest version directory over `coder ssh`
instead of exposing TensorBoard from the pod.
"""

import json
import re
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

from storage_api.training import TrainingSource

from storage_api.training_prepare import WORKSPACE_ROOT

# Run directories are plan ids or names like "smoke-qwen3.5-0.8b"; anything else never reaches the shell.
RUN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
LOG_LINES = 30
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

# Prints, for the run directory in $1: alive, train.requested, train.exit, prepare state, prepare alive and the
# ms-swift version directory of the current run. A re-run leaves the older `output/v*` in place, so a version
# directory only counts when it is newer than `train.started` (written when the current run started).
_RUN_STATE = """run_state() {
  local run="$1" alive=no requested=no code= prepare= prepare_alive=no version
  if [ -f "$run/train.pid" ] && kill -0 "$(cat "$run/train.pid")" 2>/dev/null; then alive=yes; fi
  if [ "$alive" = yes ] && [ -f "$run/eval.started" ] && [ "$run/eval.started" -nt "$run/train.started" ]; then alive=eval; fi
  [ -f "$run/train.requested" ] && requested=yes
  [ -f "$run/train.exit" ] && code=$(tr -dc 0-9 < "$run/train.exit")
  prepare=$(sed -n 's/.*"state":"\\([a-z]*\\)".*/\\1/p' "$run/status.json" 2>/dev/null | head -n 1)
  if [ -f "$run/job.pid" ] && kill -0 "$(cat "$run/job.pid")" 2>/dev/null; then prepare_alive=yes; fi
  # Newest by mtime: names sort v10 before v2.
  version=$(ls -dt "$run"/output/v*/ 2>/dev/null | head -n 1)
  if [ -n "$version" ] && [ -f "$run/train.started" ] && ! [ "$version" -nt "$run/train.started" ]; then version=; fi
  printf '%s\\t%s\\t%s\\t%s\\t%s\\t%s' "$alive" "$requested" "$code" "$prepare" "$prepare_alive" "${version%/}"
}
"""

LIST_SCRIPT = _RUN_STATE + f"""cd {WORKSPACE_ROOT}/runs 2>/dev/null || exit 0
for run in *; do
  state=$(run_state "$run")
  version=${{state##*$'\\t'}}
  [ -n "$version" ] || [ -f "$run/train.log" ] || [ -f "$run/train.requested" ] || continue
  stamp=$(stat -c %Y "$run/train.requested" "$run/train.log" ${{version:+"$version/logging.jsonl"}} 2>/dev/null | sort -n | tail -n 1)
  last=$([ -n "$version" ] && grep -F '"global_step/max_steps"' "$version/logging.jsonl" 2>/dev/null | tail -n 1 || true)
  printf '%s\\t%s\\t%s\\t%s\\n' "$run" "${{stamp:-0}}" "$state" "$last"
done
"""

RunPhase = Literal["waiting_data", "starting", "training", "evaluating", "finished", "failed", "stopped"]
ACTIVE_PHASES = ("waiting_data", "starting", "training", "evaluating")


def run_phase(alive: bool, requested: bool, exit_code: int | None, prepare_alive: bool, has_points: bool) -> RunPhase:
    if alive:
        return "training" if has_points else "starting"
    if requested:
        # Train was pressed before the data was there; the download starts training when it succeeds.
        return "waiting_data" if prepare_alive else "failed"
    if exit_code is None:
        return "stopped"  # killed, or started by hand without Hub's wrapper
    return "finished" if exit_code == 0 else "failed"


class RunSummary(BaseModel):
    name: str
    updated_at: datetime
    phase: RunPhase
    running: bool
    step: int | None
    max_steps: int | None


class MetricPoint(BaseModel):
    step: int
    epoch: float | None = None
    loss: float | None = None
    eval_loss: float | None = None
    token_acc: float | None = None
    eval_token_acc: float | None = None
    learning_rate: float | None = None
    grad_norm: float | None = None
    memory_gib: float | None = None


class RunMetrics(BaseModel):
    name: str
    phase: RunPhase
    running: bool
    exit_code: int | None
    step: int | None
    max_steps: int | None
    elapsed: str | None
    remaining: str | None
    devices: str | None
    config: dict[str, object]
    sources: list[TrainingSource] = Field(default_factory=list)
    artifact_directory: str = ""
    points: list[MetricPoint]
    best_checkpoint: str | None
    last_checkpoint: str | None
    log_tail: str


def metrics_script(name: str) -> str:
    if not RUN_NAME.fullmatch(name):
        raise ValueError(f"invalid run name: {name!r}")
    return _RUN_STATE + f"""cd {WORKSPACE_ROOT}/runs 2>/dev/null || {{ echo '@@missing'; exit 0; }}
[ -d {name} ] || {{ echo '@@missing'; exit 0; }}
state=$(run_state {name})
version=${{state##*$'\\t'}}
[ -n "$version" ] || [ -f {name}/train.log ] || [ -f {name}/train.requested ] || {{ echo '@@missing'; exit 0; }}
cd {name}
echo '@@state'
echo "$state"
echo '@@devices'
grep -m 1 -o 'CUDA_VISIBLE_DEVICES=[^ ]* NPROC_PER_NODE=[^ ]*' train.log 2>/dev/null || true
echo '@@plan'
if [ -f hub-plan.json ]; then cat hub-plan.json; fi
echo; echo '@@directory'; pwd
echo '@@args'
[ -z "$version" ] || cat "../$version/args.json" 2>/dev/null | tr -d '\\n' || true
echo; echo '@@logging'
[ -z "$version" ] || cat "../$version/logging.jsonl" 2>/dev/null || true
echo '@@log'
log=train.log; [ -f train.requested ] && log=prepare.log
tail -c 20000 "$log" 2>/dev/null | tr '\\r' '\\n' | grep -v -E 'it/s\\]$|s/it\\]$|^[[:space:]]*$' | tail -n {LOG_LINES} || true
"""


StopOutcome = Literal["stopped", "cancelled", "not_running", "missing"]
STOP_OUTCOMES: dict[str, StopOutcome] = {"STOPPED": "stopped", "CANCELLED": "cancelled", "NOT_RUNNING": "not_running",
    "MISSING": "missing"}
STOP_GRACE_SECONDS = 30


def deletion_check_script(name: str) -> str:
    """Check every background phase before removing a run from the catalog."""
    if not RUN_NAME.fullmatch(name):
        raise ValueError(f"invalid run name: {name!r}")
    return f"""python3 - <<'HUB_TRAINING_DELETE_CHECK'
from pathlib import Path
root = Path.home() / 'Dataset-Hub' / 'runs' / '{name}'
if (root / 'launch.pending').exists():
    print('ACTIVE')
    raise SystemExit(0)
for filename in ('train.pid', 'job.pid', 'eval.pid', 'sync.pid'):
    path = root / filename
    if path.exists():
        pid = path.read_text().strip()
        if not pid.isdecimal():
            raise ValueError(f'Invalid process ID in {{path}}')
        cwd = Path('/proc') / pid / 'cwd'
        if cwd.exists() and cwd.resolve() == root.resolve():
            print('ACTIVE')
            break
else:
    print('IDLE')
HUB_TRAINING_DELETE_CHECK
"""


def stop_script(name: str) -> str:
    """Stop a run: SIGTERM to its whole process group (torchrun, workers), SIGKILL after a grace period.

    `start-train.sh` starts the run under `setsid`, so the pid in train.pid leads its own process group.
    A run still waiting for its data is cancelled by dropping `train.requested`.
    """
    if not RUN_NAME.fullmatch(name):
        raise ValueError(f"invalid run name: {name!r}")
    return f"""cd {WORKSPACE_ROOT}/runs/{name} 2>/dev/null || {{ echo MISSING; exit 0; }}
exec 9> train.lock
flock 9
note() {{ echo "== $(date -u +%FT%TZ) $1" >> train.log; }}
if ! {{ [ -f train.pid ] && kill -0 "$(cat train.pid)" 2>/dev/null; }}; then
  if [ -f train.requested ]; then rm -f train.requested; note "cancelled from Hub before training started"; echo CANCELLED
  else echo NOT_RUNNING; fi
  exit 0
fi
pid=$(cat train.pid)
# Never signal an unrelated process after a stale PID was reused.
if [ "$(readlink "/proc/$pid/cwd")" != "$(pwd -P)" ] || [ "$(ps -o pgid= -p "$pid" | tr -d ' ')" != "$pid" ]; then
  echo "Refusing to stop PID $pid: it does not belong to run {name}" >&2; exit 4
fi
kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid"
i=0
while kill -0 -- "-$pid" 2>/dev/null && [ "$i" -lt {STOP_GRACE_SECONDS * 5} ]; do sleep 0.2; i=$((i + 1)); done
kill -KILL -- "-$pid" 2>/dev/null || true
# No exit code: the monitor shows a run without one as stopped rather than failed with 143.
rm -f train.exit train.pid
note "stopped from Hub"
echo STOPPED
"""


def parse_stop(output: str) -> StopOutcome:
    for word in reversed(output.split()):
        if word in STOP_OUTCOMES:
            return STOP_OUTCOMES[word]
    raise ValueError(f"unexpected stop output: {output[-300:]!r}")


def _phase(state: str, has_points: bool, last: dict[str, object]) -> tuple[RunPhase, int | None]:
    """Read wrapper state; a terminal ms-swift summary also identifies completed manual runs."""
    fields = (state.split("\t") + [""] * 6)[:6]
    exit_code = int(fields[2]) if fields[2].isdecimal() else None
    if fields[0] == "eval":
        return "evaluating", exit_code
    if fields[0] == "no" and fields[1] == "no" and exit_code is None and {"train_runtime", "train_loss"} <= last.keys():
        return "finished", None
    return run_phase(fields[0] == "yes", fields[1] == "yes", exit_code, fields[4] == "yes", has_points), exit_code


def _steps(value: object) -> tuple[int | None, int | None]:
    if isinstance(value, str) and "/" in value:
        done, _, total = value.partition("/")
        if done.isdecimal() and total.isdecimal():
            return int(done), int(total)
    return None, None


def _float(row: dict, key: str) -> float | None:
    value = row.get(key)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def parse_run_list(output: str) -> list[RunSummary]:
    runs = []
    for line in output.splitlines():
        # name, stamp, the six run_state fields, last logging line
        parts = line.split("\t", 8)
        if len(parts) != 9 or not RUN_NAME.fullmatch(parts[0]) or not parts[1].isdecimal():
            continue
        try:
            last = json.loads(parts[8] or "{}")
        except json.JSONDecodeError:
            last = {}
        step, max_steps = _steps(last.get("global_step/max_steps") if isinstance(last, dict) else None)
        phase, _ = _phase("\t".join(parts[2:8]), bool(parts[7]), last if isinstance(last, dict) else {})
        runs.append(RunSummary(name=parts[0], updated_at=datetime.fromtimestamp(int(parts[1]), UTC), phase=phase,
            running=phase in ACTIVE_PHASES, step=step, max_steps=max_steps))
    return sorted(runs, key=lambda run: (not run.running, -run.updated_at.timestamp()))


# Hyper-parameters worth showing next to the curves; args.json holds several hundred keys.
CONFIG_KEYS = ("model", "tuner_type", "lora_rank", "learning_rate", "num_train_epochs", "per_device_train_batch_size",
    "gradient_accumulation_steps", "max_length", "max_pixels", "dataset", "val_dataset", "torch_dtype")


def parse_run_metrics(name: str, output: str) -> RunMetrics | None:
    if output.strip() == "@@missing":
        return None
    sections: dict[str, list[str]] = {}
    current = None
    for line in output.splitlines():
        if line.startswith("@@") and line[2:] in ("state", "devices", "args", "logging", "log", "plan", "directory"):
            current = line[2:]
            sections[current] = []
        elif current is not None:
            sections[current].append(line)
    try:
        args = json.loads("".join(sections.get("args", [])) or "{}")
    except json.JSONDecodeError:
        args = {}
    plan = json.loads("\n".join(sections.get("plan", [])) or "{}")
    points: list[MetricPoint] = []
    latest_metric: dict[str, object] = {}
    step = max_steps = None
    elapsed = remaining = best = last = None
    for line in sections.get("logging", []):
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue  # the line being written right now
        best = row.get("best_model_checkpoint") or best
        last = row.get("last_model_checkpoint") or last
        done, total = _steps(row.get("global_step/max_steps"))
        if done is None:
            continue
        latest_metric = row
        step, max_steps = done, total
        elapsed = row.get("elapsed_time") or elapsed
        remaining = row.get("remaining_time") or remaining
        points.append(MetricPoint(step=done, epoch=_float(row, "epoch"), loss=_float(row, "loss"),
            eval_loss=_float(row, "eval_loss"), token_acc=_float(row, "token_acc"),
            eval_token_acc=_float(row, "eval_token_acc"), learning_rate=_float(row, "learning_rate"),
            grad_norm=_float(row, "grad_norm"), memory_gib=_float(row, "memory(GiB)")))
    devices = " ".join(sections.get("devices", [])).strip() or None
    phase, exit_code = _phase("".join(sections.get("state", [])), bool(points), latest_metric)
    return RunMetrics(name=name, phase=phase, running=phase in ACTIVE_PHASES, exit_code=exit_code, step=step,
        max_steps=max_steps, elapsed=elapsed, remaining=remaining, devices=devices,
        config={**plan.get("config", {}), **{key: args[key] for key in CONFIG_KEYS if key in args}}, points=points,
        sources=[TrainingSource.model_validate({key: source[key] for key in TrainingSource.model_fields})
            for source in plan.get("sources", [])], artifact_directory="".join(sections.get("directory", [])),
        best_checkpoint=best, last_checkpoint=last,
        log_tail=_ANSI.sub("", "\n".join(sections.get("log", []))).strip())
