# Dataset Hub with CVAT

Dataset Hub owns datasets, membership, ingest, prelabel, and immutable versions.
The Hub screens are part of the CVAT React application and share its header,
router, and login session. Annotation is one feature within Dataset Hub.
CVAT is pinned to `v2.74.1` in `cvat/`.

Hub backend source lives in `cvat/cvat/apps/dataset_hub/storage_api`; Hub UI
source lives in `cvat/cvat-ui/src/components/dataset-hub`. Client and CLI
packages live alongside the backend as `storage_client` and `dataset_hub_tools`.
Install the Python package with
`.venv/bin/python -m pip install --no-deps -e cvat/cvat/apps/dataset_hub`
after installing root `requirements.txt`. CLI usage: `.venv/bin/python -m
dataset_hub_tools.upload_images --help`.
CVAT ASGI hosts both Django and the Hub FastAPI application in one server.
Hub retains its PostgreSQL schema, S3 objects, Iceberg catalog, and API contracts.

## Runtime

The tracked entry point is `cvat/docker-compose.yml` plus
`cvat/hub-infra/compose.yml`. All active services use project `cvat`.
There are 15 default services, including the database, queues, workers,
ingestion and analytics used by the current application. The Hub API runs
inside `cvat_server`; `storage-api` is a compatibility Nginx gateway.

`cvat_db` runs PostgreSQL 17 with two databases: `cvat` for native annotation
state and `dataset_hub_storage` for the Hub registry and Iceberg catalog. Both
use the `dataset_hub` role and `HUB_POSTGRES_PASSWORD`. The `postgres` network
alias preserves existing Hub connection URLs. Port 5432 is published on all
IPv4 interfaces. The shared instance retains the external `HUB_POSTGRES_VOLUME`;
new volumes initialize both databases through the PostgreSQL entrypoint.

Docker with Compose 2.24.4 or newer, Python 3.10+ and Make are required.
From a fresh checkout:

```sh
make setup
# Fill the reported S3 and external model-service settings in .env.
make setup
make deploy
```

The first `setup` creates `.env` from `.env.example`, generates local secrets,
and reports missing external settings without starting containers. The completed
`setup` validates Compose and the Docker socket, and creates missing external
networks and volumes. `deploy` builds the custom images and starts the stack.
The first startup creates a CVAT administrator, links its Hub identity, saves
the connector token in `.env`, and initializes NiFi ingestion. Existing accounts,
tokens and NiFi flows are retained. Initial login credentials are
`ADMIN_USERNAME` / `ADMIN_PASSWORD` in `.env`; they are never printed.

All application, integration and Compose settings live in the same private `.env`
(mode 600). `make setup` imports the old `.state/cvat.env` and its Hub environment
on the first run, preserving existing settings and NiFi mounts. For that migration,
provide the existing raw `ADMIN_API_KEY`; setup refuses a mismatched bootstrap
hash. Subsequent commands no longer read the old environment files.
Changed environment files are backed up under `.state/backups/`; operational
configuration is separate from the old test/build artifacts in `.state`.

Daily commands:

| Command | Purpose |
| --- | --- |
| `make up` | Validate, prepare resources and start with the latest `.env` |
| `make deploy` | Build and recreate all changed server/worker images |
| `make doctor` | Check Docker, Compose, configuration and persistent resources |
| `make status` | Show containers |
| `make logs` | Follow backend and UI logs |
| `make down` | Stop containers while retaining data |

The backend healthcheck waits for the Hub HTTP service; the compatibility gateway
starts after this check passes. `make up` also verifies the administrator API and
the CVAT connector token after startup.
Use `make up` after changing a token; changing `.env` requires container recreation,
not an image build. `ENV_FILE=/absolute/path/runtime.env make ...` selects another
environment file. The direct equivalent uses `HUB_ENV_FILE` for container settings:

```sh
HUB_ENV_FILE="$PWD/.env" docker compose --env-file .env \
  -f cvat/docker-compose.yml -f cvat/hub-infra/compose.yml up -d --wait
```

Hub/NiFi volumes remain external and are retained even with Compose volume removal.
Native CVAT volumes must also be retained: do not use `down -v` for this stack.

Extra native CVAT workers use profile `optional-workers`;
start that profile when enabling their quality, consensus, webhook or other queues.
Relevant deployment settings in `.env`:

- `CVAT_PROXY_SECRET`: a random secret for the internal authenticated session bridge.
- `CVAT_PUBLIC_URL`: exact HTTP/HTTPS UI origin; setup derives CSRF and proxy defaults.
- `CVAT_CSRF_TRUSTED_ORIGINS`: space-separated exact HTTPS UI origins when using an external TLS proxy.
- `CVAT_ACCESS_TOKEN`: the connector administrator token, generated on first startup.
- `CVAT_DOCKER_SOCKET`: Docker socket path, when different from `/var/run/docker.sock`.

Optional, in the `CVAT_HUB_ENV_FILE`:

- `INFER_ENDPOINTS`: JSON list of OpenAI-compatible endpoints offered as presets on the Infer page,
  `[{"name", "url", "model", "api_key"?, "task"?, "prompt"?, "max_tokens"?}]`. `url` is the server base
  (`/v1/chat/completions` is appended); `prompt` is literal text or the template key `html-layout`;
  `api_key` stays on the server. Example for a vLLM layout model:
  `INFER_ENDPOINTS=[{"name":"VTS-AI Parsing","url":"https://9222--main--frontier--idp-lab.coder.vts-ai.space","model":"chandra","task":"document-layout","prompt":"html-layout","max_tokens":16384}]`
- `INFER_CONCURRENCY`: images the Infer page's dataset batch runs send to endpoints at once, across all
  server processes (default 2, max 16). Results remain in the review queue until verified. Verified images are saved as an accepted COCO annotation set
  (`source_system=model-infer`) on the dataset.

The connector administrator must have an active linked Hub admin account.
The initial startup establishes this link automatically. Existing installations
keep their current connector account and login credentials. Subsequent accounts
are created in the Hub admin page. Public registration is disabled server-side.

For existing token-only users, the administrator selects **Thiết lập đăng nhập**
on the existing account and supplies CVAT credentials. This updates the same Hub
user without changing its UUID, API token, dataset ownership, or membership.
The corresponding endpoint is `POST /v1/admin/users/{user_id}/password-login`.

The UI listens on `0.0.0.0:${CVAT_UI_PORT}` (8086 by default).
Set `CVAT_PUBLIC_URL` to the address users open, then visit its `/datasets` path.
Both the UI router and Django accept the dev server hostname/IP. Route `/api/dataset-hub/v1/*` verifies
the CVAT session and CSRF token before calling Hub in process.
The same server exposes `/v1/*` for existing integrations.
Direct backend clients continue to use their existing `X-API-Key` tokens.
Linking preserves the Hub user UUID, token hash, ownership, and membership.

## Annotation contract

Provisioning persists task membership before attaching S3 CAS object keys to
the server-managed CVAT Cloud Storage binding. The binding reads the Hub S3
endpoint, bucket, region, and credentials from the server environment; callers
cannot supply storage settings. Cloud Storage create/update/delete APIs and
the UI management routes are disabled, including Django admin registration.
CVAT reads media from S3 and builds local/cache chunks as needed. Run
`cvat_worker_chunks` and `cvat_worker_export` with the same custom server image.
Existing tasks created from remote URLs retain their original local media;
new tasks use cloud storage without copying the original objects into CVAT.
Each request assigns up to the selected capacity; subsequent requests assign
remaining images. CVAT imports accepted COCO as editable shapes. A background
worker checks saved revisions every three seconds and synchronizes changed jobs
as immutable annotation sets. Drafts remain pending; Acceptance / Completed jobs
are accepted. Editing annotations or label definitions reopens accepted jobs.
The annotation toolbar and Hub show synchronization progress and errors.
Versions drain saved changes and freeze the current images and labels, including
unfinished jobs. Version publication is a separate administrator decision.
Hub membership authorizes native CVAT task/job access: viewers read, editors
annotate, and removed members lose access immediately. Dataset deletion is
serialized with provisioning and checkpoints and removes mapped CVAT tasks.

Supported exchanges are image detection boxes and segmentation polygons,
including multiple polygons grouped into one object. Unsupported geometry,
tags, tracks, rotation, attributes, occlusion, and z-order fail explicitly at
synchronization. RLE masks are not imported. Interrupted provisioning with existing
annotations requires reconciliation instead of overwriting annotation work.
Historical Label Studio mappings retain cleanup; their checkpoint path applies
only to datasets without CVAT tasks. New UI provisioning uses CVAT.

## Isolated integration checks

The dev server uses `.env` and the existing `dataset_hub_storage` database and S3
prefix. No dataset bytes or ownership records are copied. The `storage-api` service
is an Nginx gateway to CVAT, preserving port 8001 and internal callbacks.
The previous isolated database and `.state/cvat-test-runtime.env` remain
available for tests; use isolated resources for destructive checks.

`tests/test_cvat_integration.py` documents its credential-file environment
variables and creates temporary resources that it cleans up. Run it against
the isolated stack:

```sh
CVAT_INTEGRATION_ADMIN=.state/cvat-bootstrap.json \
CVAT_INTEGRATION_DATASET=.state/cvat-e2e.json \
CVAT_INTEGRATION_URL=http://localhost:8086 \
CVAT_INTEGRATION_HUB_URL=http://localhost:8086 \
.venv/bin/python -m pytest tests/test_cvat_integration.py -q
```

The browser check in `cvat/tests/dataset-hub-browser/tests/cvat.spec.ts` uses the isolated dataset
credential file `.state/cvat-e2e.json` and checks login, Hub navigation, native
job/canvas loading, and return to Hub. From `cvat/tests/dataset-hub-browser`,
run `npm ci`, then `npx playwright install chromium` and `npm test`.
For the current dev dataset, run `CVAT_DEV_DATASET_ID=<dataset UUID> npm test -- dev-cutover.spec.ts`.
Run `CVAT_CLOUD_TEST=1 npm test -- cloud-storage.spec.ts` to check S3, the project link,
and the annotation canvas using a temporary dataset that the test deletes afterward.
Set `CVAT_BROWSER_URL` to the UI URL; it defaults to `http://localhost:8086`.
Keep credential files under `.state/` with mode 600; do not commit them.

Deployment checks use real Compose parsing, temporary Docker resources and an
isolated PostgreSQL/CVAT administrator bootstrap:

```sh
HUB_RUNTIME_INTEGRATION=1 .venv/bin/python -m pytest tests/test_hub_runtime.py -q
```
