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

The entry point is `cvat/docker-compose.yml` plus its automatically loaded
`cvat/docker-compose.override.yml`. All active services use project `cvat`.
From the repository root, use `make up`, `make down`, `make status`, or `make logs`.
Existing Hub/NiFi volumes and the shared `dataset-hub_default` network are external;
Compose preserves them on shutdown. The CVAT volumes must also be retained.

Extra native CVAT workers use profile `optional-workers`;
start that profile when enabling their quality, consensus, webhook or other queues.
Backend/CLI source lives under `cvat/cvat/apps/dataset_hub`; `storage-api` is only
the compatibility Nginx gateway, not another backend.

Required environment variables:

- `CVAT_PROXY_SECRET`: a random secret for the internal authenticated session bridge.
- `CVAT_HUB_ENV_FILE`: absolute path to the Hub database, S3, and worker environment file.
  Keep it limited to application settings; do not copy image PATH/Python variables.
- `CVAT_CSRF_TRUSTED_ORIGINS`: space-separated exact HTTPS UI origins when using an external TLS proxy.
- `CVAT_ACCESS_TOKEN`: a CVAT administrator personal access token used by Hub.
- `CVAT_DOCKER_SOCKET`: Docker socket path, when different from `/var/run/docker.sock`.

Optional, in the `CVAT_HUB_ENV_FILE`:

- `INFER_ENDPOINTS`: JSON list of OpenAI-compatible endpoints offered as presets on the Infer page,
  `[{"name", "url", "model", "api_key"?, "task"?, "prompt"?, "max_tokens"?}]`. `url` is the server base
  (`/v1/chat/completions` is appended); `prompt` is literal text or the template key `html-layout`;
  `api_key` stays on the server. A `key-information-extraction` preset needs no prompt: the page renders
  the KIE model's training prompt from the field schema typed by the user (`storage_api/kie_prompts/`).
  Example with the vLLM layout model and the KIE model:
  `INFER_ENDPOINTS=[{"name":"VTS-AI Parsing","url":"https://p9222-vtdnpsbng3l4tfenyxoh4lyung.apps.uavx.vts-ai.space","model":"chandra","task":"document-layout","prompt":"html-layout","max_tokens":16384},{"name":"VTS-AI KIE","url":"https://p9225-r47zcpry3gvinjy5m5vdddn2vu.apps.uavx.vts-ai.space","model":"qwen35-4b-kie","task":"key-information-extraction","max_tokens":16384}]`
- `KIE_PROMPT_LANGUAGE`: language of the KIE prompt rendered for `key-information-extraction` runs: `vi`
  (default), `en`, or `auto` (Vietnamese diacritics in the schema pick `vi`).
- `INFER_CONCURRENCY`: images the Infer page's dataset batch runs send to endpoints at once, across all
  server processes (default 2, max 16). Finished runs are saved as a pending-review COCO annotation set
  (`source_system=model-infer`) on the dataset.

The CVAT connector administrator must also have an active linked Hub admin
account. Bootstrap the CVAT administrator using its normal management command,
issue a personal access token, then log in through the browser and link the
existing Hub administrator API token. Subsequent accounts are created in the
Hub admin page. Public registration is disabled server-side.

For existing token-only users, the administrator selects **Thiết lập đăng nhập**
on the existing account and supplies CVAT credentials. This updates the same Hub
user without changing its UUID, API token, dataset ownership, or membership.
The corresponding endpoint is `POST /v1/admin/users/{user_id}/password-login`.

```sh
docker compose --env-file .state/cvat.env \
  -f cvat/docker-compose.yml -f cvat/docker-compose.override.yml build
docker compose --env-file .state/cvat.env \
  -f cvat/docker-compose.yml -f cvat/docker-compose.override.yml up -d --wait
```

The UI listens on `0.0.0.0:8086`; open `http://<server-ip>:8086/datasets`.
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

The dev server uses `.state/cvat-dev-runtime.env`, selected by
`CVAT_HUB_ENV_FILE`, and the existing `dataset_hub_storage` database and S3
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
