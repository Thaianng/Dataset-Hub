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

Installation, configuration, public URLs, SSO, deployment updates and backups are
covered in the canonical [deployment guide](../../DEPLOYMENT.md).

The tracked entry point is `cvat/docker-compose.yml` plus
`cvat/hub-infra/compose.yml`, using Compose project `cvat`. There are 15 default
services. `cvat_server` hosts Django and Hub FastAPI; `storage-api` is the
compatibility Nginx gateway. Optional native CVAT workers use profile
`optional-workers`.

`cvat_db` runs PostgreSQL 17 with separate `cvat` and `dataset_hub_storage`
databases and the `dataset_hub` role. Its external volume is selected by
`HUB_POSTGRES_VOLUME`; new volumes initialize both databases. The `postgres`
network alias preserves Hub connection URLs.

The UI shares the native CVAT session. `/api/dataset-hub/v1/*` verifies the
session and CSRF token before calling Hub in process; `/v1/*` retains API-key
access. Linking preserves Hub user UUIDs, token hashes, ownership and membership.
The connector account must be an active linked Hub administrator.

For token-only users, **Thiết lập đăng nhập** links credentials to the existing
Hub account rather than creating a new owner. The endpoint is
`POST /v1/admin/users/{user_id}/password-login`. Public registration is disabled.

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
Versions drain saved changes and freeze the current images. CVAT labels enter a
version only after their job passes acceptance; unfinished jobs stay in Live for
editing and history. Version publication is a separate administrator decision.
Hub membership authorizes native CVAT task/job access: viewers read, editors
annotate, and removed members lose access immediately. Dataset deletion is
serialized with provisioning and checkpoints and removes mapped CVAT tasks.

Supported exchanges are image detection boxes and segmentation polygons,
including multiple polygons grouped into one object. Unsupported geometry,
tracks, rotation, occlusion, and z-order fail explicitly at synchronization.
Custom label attributes (select, radio, checkbox, number, text) round-trip as
COCO `annotations[].attributes`, with definitions in `categories[].attributes`.
RLE masks are not imported. Interrupted provisioning with existing annotations
requires reconciliation instead of overwriting annotation work.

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
