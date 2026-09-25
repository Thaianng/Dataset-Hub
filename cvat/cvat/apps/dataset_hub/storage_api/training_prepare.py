"""Download a plan's pinned versions into the shared Coder workspace with the Dataset Hub CLI.

Everything Training puts in the workspace lives under `~/Dataset-Hub` (see hub-infra/training/setup.sh):
the job runs detached in `runs/<plan-id>` and reports through `status.json`; Hub only launches it and
reads that file back over `coder ssh`.
"""

import json
import os
import shlex
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from storage_api.training import TrainingPlan

# Address of this Hub as seen from inside the Coder cluster (the public LAN address is not routable there).
DEFAULT_HUB_URL = "http://ssh-idp-0.ssh-idp-headless.gpu-ssh.svc.cluster.local:8086"
LOG_LINES = 40
# Shell expression, expanded in the workspace; the ms-swift checkout and its .venv sit beside the runs.
WORKSPACE_ROOT = '"$HOME/Dataset-Hub"'

PrepareState = Literal["none", "queued", "running", "succeeded", "failed"]


class PrepareStatus(BaseModel):
    state: PrepareState
    step: str | None
    updated_at: datetime | None
    data_bytes: int | None
    log_tail: str
    started_by: str | None = None
    started_at: datetime | None = None


def hub_url_for_workspace() -> str:
    return os.environ.get("TRAINING_HUB_URL", DEFAULT_HUB_URL).rstrip("/")


def run_directory(plan_id: UUID) -> str:
    return f'{WORKSPACE_ROOT}/runs/{plan_id}'


def _job_script(plan: TrainingPlan, hub_url: str) -> str:
    total = len(plan.sources)
    downloads = []
    for index, source in enumerate(plan.sources, start=1):
        step = f"download {index}/{total}"
        downloads.append(
            f'step={shlex.quote(step)}; status running "$step"\n'
            f'echo "== $step: dataset {source.dataset_id} version "{shlex.quote(source.version)}\n'
            f'"$VENV/bin/dataset-hub" --api-url "$DATASET_HUB_URL" --dataset-id {source.dataset_id} '
            f'download --version {shlex.quote(source.version)} --output data/{source.dataset_id}\n')
    return f"""set -euo pipefail
cd "$(dirname "$0")"
export DATASET_HUB_URL={shlex.quote(hub_url)}
# The CLI reads the key from the environment, keeping it out of process arguments.
export DATASET_HUB_API_KEY="$(sed -n 's/^X-API-Key: //p' .auth-header)"
step=install
status() {{ printf '{{"state":"%s","step":"%s","updated_at":"%s"}}\\n' "$1" "$2" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > .status.tmp; mv .status.tmp status.json; }}
# Status before job.pid goes away: a Train launch that no longer sees the job must see "succeeded".
finish() {{
  code=$?; rm -f .auth-header
  if [ "$code" -eq 0 ]; then status succeeded done; else status failed "$step"; fi
  rm -f job.pid
  if [ "$code" -eq 0 ] && [ -f train.requested ]; then echo "== start training"; bash start-train.sh || true; fi
}}
trap finish EXIT
status running install
echo "== install Dataset Hub CLI"
VENV={WORKSPACE_ROOT}/.cli-venv
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
rm -rf .wheel && mkdir .wheel
(cd .wheel && curl -fsSOJ -H @../.auth-header "$DATASET_HUB_URL/v1/client/python")
"$VENV/bin/python" -m pip install --quiet --disable-pip-version-check --upgrade .wheel/*.whl
{"".join(downloads)}echo "== done"
du -sh data
"""


def launch_script(plan: TrainingPlan, hub_url: str) -> str:
    """Start the job unless one is alive; the run token arrives as the first line of stdin."""
    sources = json.dumps([source.model_dump(mode="json") for source in plan.sources], indent=2)
    return f"""set -eu
RUN={run_directory(plan.id)}
mkdir -p "$RUN" && cd "$RUN" && umask 077
if [ -f job.pid ] && kill -0 "$(cat job.pid)" 2>/dev/null; then echo BUSY; exit 0; fi
# Re-downloading would change the data under a running ms-swift.
if [ -f train.pid ] && kill -0 "$(cat train.pid)" 2>/dev/null; then echo TRAINING; exit 0; fi
IFS= read -r TOKEN
printf 'X-API-Key: %s\\n' "$TOKEN" > .auth-header
unset TOKEN
cat > sources.json <<'DATASET_HUB_SOURCES'
{sources}
DATASET_HUB_SOURCES
cat > prepare.sh <<'DATASET_HUB_JOB'
{_job_script(plan, hub_url)}DATASET_HUB_JOB
printf '{{"state":"queued","step":"queued","updated_at":"%s"}}\\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > status.json
: > prepare.log
setsid nohup bash prepare.sh >> prepare.log 2>&1 < /dev/null &
echo $! > job.pid
echo STARTED
"""


def status_script(plan_id: UUID) -> str:
    return f"""RUN={run_directory(plan_id)}
cd "$RUN" 2>/dev/null || {{ echo '@@none'; exit 0; }}
cat status.json 2>/dev/null || true
echo; echo '@@alive'
if [ -f job.pid ] && kill -0 "$(cat job.pid)" 2>/dev/null; then echo yes; else echo no; fi
echo '@@size'
du -sb data 2>/dev/null | cut -f1 || true
echo '@@log'
tail -n {LOG_LINES} prepare.log 2>/dev/null || true
"""


def parse_status(output: str) -> PrepareStatus:
    if output.strip() == "@@none":
        return PrepareStatus(state="none", step=None, updated_at=None, data_bytes=None, log_tail="")
    head, _, rest = output.partition("@@alive\n")
    alive_line, _, rest = rest.partition("@@size\n")
    size_line, _, log = rest.partition("@@log\n")
    try:
        raw = json.loads(head.strip() or "{}")
    except json.JSONDecodeError:
        raw = {}
    state = raw.get("state") if raw.get("state") in ("queued", "running", "succeeded", "failed") else "none"
    step = raw.get("step") if isinstance(raw.get("step"), str) else None
    # A queued/running job whose process is gone was killed (pod restart, OOM) before it could report.
    if state in ("queued", "running") and alive_line.strip() != "yes":
        state, step = "failed", f"interrupted during {step or 'start'}"
    updated_at = None
    if isinstance(raw.get("updated_at"), str):
        try:
            updated_at = datetime.fromisoformat(raw["updated_at"].replace("Z", "+00:00"))
        except ValueError:
            updated_at = None
    size = size_line.strip()
    return PrepareStatus(state=state, step=step, updated_at=updated_at,
        data_bytes=int(size) if size.isdecimal() else None, log_tail=log.rstrip())
