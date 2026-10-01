"""Launch and read durable evaluation reports in the existing training workspace."""

from pathlib import Path

from storage_api.training_launch import _heredoc
from storage_api.training_prepare import WORKSPACE_ROOT
from storage_api.training_runs import RUN_NAME


def evaluator_files_script() -> str:
    source = Path(__file__).parent
    return "mkdir -p storage_api\n: > storage_api/__init__.py\n" + "".join(
        _heredoc(target, (source / filename).read_text(), f"HUB_EVAL_SOURCE_{index}")
        for index, (target, filename) in enumerate((
            ("evaluate.py", "training_eval_remote.py"),
            ("storage_api/evaluation_metrics.py", "evaluation_metrics.py"),
            ("storage_api/inference_geometry.py", "inference_geometry.py"),
        ))
    )


EVALUATIONS_SCRIPT = f"""{WORKSPACE_ROOT}/.venv/bin/python - <<'HUB_EVALUATIONS'
import json
from pathlib import Path
root=Path.home()/'Dataset-Hub/runs'
reports=[]
for path in sorted(root.glob('*/evaluation.json')):
    report=json.loads(path.read_text())
    report['run_name']=path.parent.name
    if report['state']=='running':
        alive=False
        for pid_file in ('train.pid','eval.pid'):
            pid_path=path.parent/pid_file
            if pid_path.exists():
                pid=pid_path.read_text().strip()
                process=Path('/proc')/pid/'cwd'
                if pid.isdecimal() and process.exists() and process.resolve()==path.parent.resolve():
                    alive=True
        if not alive:
            from datetime import UTC, datetime
            report.update(state='failed', completed_at=datetime.now(UTC).isoformat(),
                error='Evaluation process exited before completing. Inspect eval.log and rerun evaluation.')
            temporary=path.with_suffix('.tmp')
            temporary.write_text(json.dumps(report))
            temporary.replace(path)
    reports.append(report)
print(json.dumps(reports, ensure_ascii=False))
HUB_EVALUATIONS
"""


def launch_evaluation_script(name: str, card: int) -> str:
    if not RUN_NAME.fullmatch(name) or card < 0:
        raise ValueError(f"Invalid evaluation run or GPU: run={name!r}, gpu={card}")
    return f"""set -eu
cd {WORKSPACE_ROOT}/runs/{name}
exec 8> eval.lock
flock -n 8 || {{ echo 'Evaluation is already running' >&2; exit 4; }}
if [ -f train.pid ] && kill -0 "$(cat train.pid)" 2>/dev/null; then
  echo 'Training or automatic evaluation is still running' >&2; exit 4
fi
exec 7>{WORKSPACE_ROOT}/gpu-locks/{card}.lock
flock -n 7 || {{ echo 'GPU {card} is reserved by another run' >&2; exit 4; }}
{evaluator_files_script()}
rm -f evaluation.json
touch eval.started
setsid nohup bash -c 'export CUDA_VISIBLE_DEVICES={card}; unset NPROC_PER_NODE WORLD_SIZE RANK LOCAL_RANK NNODES NODE_RANK MASTER_ADDR MASTER_PORT; {WORKSPACE_ROOT}/.venv/bin/python evaluate.py' > eval.log 2>&1 < /dev/null &
echo $! > eval.pid
echo STARTED
"""
