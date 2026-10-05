"""Durable per-run publication state and Coder upload jobs; no model weights pass through Hub."""

from datetime import datetime
import json
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from storage_api.coder_client import CoderConnector, CoderWorkspace
from storage_api.ivp import IvpConnector, IvpDeployment, IvpRevision
from storage_api.publish_remote import PublishJob, RemotePublishStatus
from storage_api.training_prepare import WORKSPACE_ROOT
from storage_api.training_runs import RunMetrics, metrics_script, parse_run_metrics


class Publication(BaseModel):
    id: UUID
    run_name: str
    repository: str
    state: Literal["waiting_training", "exporting", "uploading", "uploaded", "ready", "released", "failed", "removed"]
    checkpoint: str | None
    revision_id: str | None
    deployment_id: str | None
    verified_model_version_id: str | None
    verified_at: datetime | None
    released_at: datetime | None
    error: str | None
    created_at: datetime
    updated_at: datetime


def read_publication(conn: Connection, run_name: str) -> Publication | None:
    with conn.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute("SELECT * FROM model_publications WHERE run_name=%s", (run_name,)).fetchone()
    return Publication.model_validate(row) if row else None


def enqueue_publication(conn: Connection, run_name: str, repository: str, checkpoint: str | None) -> Publication:
    conn.execute("INSERT INTO model_publications(id,run_name,repository,checkpoint,state) VALUES (%s,%s,%s,%s,'waiting_training')",
        (uuid4(), run_name, repository, checkpoint))
    result = read_publication(conn, run_name)
    if result is None:
        raise RuntimeError(f"Publication insert disappeared: run={run_name}")
    return result


def remote_directory(publication: Publication) -> str:
    # UUID is the only identifier interpolated into remote shell paths.
    return f"{WORKSPACE_ROOT}/publications/{publication.id}"


def upload_script(publication: Publication, job: PublishJob) -> str:
    source = Path(__file__).with_name("publish_remote.py").read_text()
    requirements = Path(__file__).with_name("publish-requirements.txt").read_text()
    return f"""set -eu
umask 077
DIR={remote_directory(publication)}
mkdir -p "$DIR"
cd "$DIR"
exec 8> publish.lock
if ! flock -n 8; then echo RUNNING; exit 0; fi
IFS= read -r TOKEN
printf '%s' "$TOKEN" > token
unset TOKEN
cat > publish_remote.py <<'HUB_PUBLISH_SOURCE'
{source}
HUB_PUBLISH_SOURCE
cat > requirements.txt <<'HUB_PUBLISH_REQUIREMENTS'
{requirements}
HUB_PUBLISH_REQUIREMENTS
cat > job.json <<'HUB_PUBLISH_JOB'
{job.model_dump_json()}
HUB_PUBLISH_JOB
cat > status.json <<'HUB_PUBLISH_STATE'
{{"state":"exporting","revision_id":null,"error":null}}
HUB_PUBLISH_STATE
cat > upload.sh <<'HUB_PUBLISH_SHELL'
set -euo pipefail
trap 'code=$?; rm -f token; if [ "$code" -ne 0 ]; then echo "Upload process exited with code $code" >&2; fi' EXIT
VENV={WORKSPACE_ROOT}/.publish-venv
exec 7>{WORKSPACE_ROOT}/publish-install.lock
flock 7
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
"$VENV/bin/python" -m pip install --disable-pip-version-check --quiet -r requirements.txt
flock -u 7
"$VENV/bin/python" publish_remote.py
HUB_PUBLISH_SHELL
setsid nohup bash upload.sh > publish.log 2>&1 < /dev/null &
echo STARTED
"""


def upload_status_script(publication: Publication) -> str:
    return f"""set -eu
cd {remote_directory(publication)}
exec 8> publish.lock
if flock -n 8; then
  python3 - <<'HUB_STATE'
import json
from pathlib import Path
state=json.loads(Path('status.json').read_text())
if state['state'] not in ('uploaded','failed'):
    state={{'state':'failed','revision_id':None,'error':'Upload process exited before completing; inspect publish.log'}}
print(json.dumps(state))
HUB_STATE
else
  cat status.json
fi
"""


def advance_publication(conn: Connection, publication: Publication, coder: CoderConnector,
                        workspace: CoderWorkspace, ivp: IvpConnector) -> None:
    if publication.state == "waiting_training":
        metrics = parse_run_metrics(publication.run_name,
            coder.run(workspace, metrics_script(publication.run_name), timeout=30, stdin_text=None))
        if metrics is None:
            raise ValueError(f"Training run is missing: {publication.run_name}")
        if metrics.running:
            return
        if metrics.phase != "finished":
            raise ValueError(f"Only successful training runs can be published: run={publication.run_name}, phase={metrics.phase}")
        checkpoint = publication.checkpoint or metrics.best_checkpoint or metrics.last_checkpoint
        if not checkpoint:
            raise ValueError(f"Finished training run has no checkpoint: {publication.run_name}")
        if not metrics.artifact_directory:
            raise ValueError(f"Training run has no artifact directory: {publication.run_name}")
        job = PublishJob(repository=publication.repository, checkpoint=checkpoint,
            run_directory=metrics.artifact_directory, server=ivp.server, alias=f"hub-{publication.id}",
            lineage={"run": publication.run_name, "publication": str(publication.id),
                "config": json.dumps(metrics.config), "sources": json.dumps([s.model_dump(mode="json") for s in metrics.sources])})
        conn.execute("UPDATE model_publications SET checkpoint=%s,metrics=%s,updated_at=now() WHERE id=%s",
            (checkpoint, Jsonb(metrics.model_dump(mode="json")), publication.id))
        conn.commit()
        output = coder.run(workspace, upload_script(publication, job), timeout=30,
            stdin_text=ivp.token.get_secret_value() + "\n")
        if output.strip() not in ("STARTED", "RUNNING"):
            raise ValueError(f"Unexpected upload launch response: {output[-500:]}")
        conn.execute("UPDATE model_publications SET state='exporting',error=NULL,updated_at=now() WHERE id=%s", (publication.id,))
    else:
        status = RemotePublishStatus.model_validate_json(coder.run(workspace,
            upload_status_script(publication), timeout=30, stdin_text=None))
        if status.state == "uploaded":
            if not status.revision_id:
                raise ValueError("IVP upload completed without a revision id")
            revision = ivp.revision(publication.repository, status.revision_id)
            if revision.status != "COMPLETED" or revision.manifest.file_count == 0:
                raise ValueError(f"Uploaded revision is not complete: {revision.revision_id}, status={revision.status}")
        conn.execute("UPDATE model_publications SET state=%s,revision_id=%s,error=%s,updated_at=now() WHERE id=%s",
            (status.state, status.revision_id, status.error, publication.id))
    conn.commit()


def release_script(publication: Publication) -> str:
    return f"""set -eu
cd {remote_directory(publication)}
{WORKSPACE_ROOT}/.publish-venv/bin/python - <<'HUB_RELEASE'
from pathlib import Path
from publish_remote import PublishJob, release_checkpoint
directory=Path.cwd()
job=PublishJob.model_validate_json((directory/'job.json').read_text())
if job.checkpoint != {publication.checkpoint!r} or job.repository != {publication.repository!r}:
    raise ValueError('Publication artifact identity changed; refusing release')
release_checkpoint(job,directory)
print('RELEASED')
HUB_RELEASE
"""


def validate_release(publication: Publication, revision: IvpRevision, deployment: IvpDeployment) -> None:
    if (publication.state != "ready" or not publication.verified_at or not publication.checkpoint
            or publication.repository != revision.repository or publication.revision_id != revision.revision_id
            or publication.deployment_id != deployment.id or revision.status != "COMPLETED"
            or revision.manifest.file_count == 0 or deployment.status != "RUNNING"
            or deployment.model_version_id != revision.id or publication.verified_model_version_id != revision.id):
        raise ValueError("Upload, running deployment and successful inference must match this exact revision before release")
