# Infer against any OpenAI-compatible endpoint — branch `huypq/infer`

## Context
The admin-only Infer page (`/infer`, `cvat/cvat-ui/src/components/dataset-hub/pages/InferPage.tsx`) can only call IVP deployments: `POST /v1/mlops/deployments/{id}/infer` → `IvpConnector.infer` (`storage_api/ivp.py:352-380`) posts an OpenAI chat body to IVP's proxy with a `Secret-key` header. Model output is parsed by `storage_api/inference_geometry.py:parse_regions` as a JSON list `[{label, bbox_2d 0-1000, text}]`.

Goal: (1) run inference against any OpenAI-compatible endpoint (`POST {base}/v1/chat/completions`, optional Bearer key) typed per run, plus admin presets from an env var; (2) make the coder vLLM endpoint `https://9222--main--frontier--idp-lab.coder.vts-ai.space` (model id `chandra`, no auth; `GET /v1/models` → 200) selectable with the "OCR this image to HTML, arranged as layout blocks…" prompt, whose output is HTML `<div data-bbox="x0 y0 x1 y1" data-label="…">inner HTML</div>` blocks; (3) auto-detect JSON vs HTML output; (4) stay one-shot (nothing saved).

Decisions made with the user: form field + env presets; auto-detect output; one-shot; branch from `huypq/synthetic-view`; **preset URL env-only, prompt as a code constant**; **max_tokens ceiling 32768** (vLLM `MAX_MODEL_LEN` in `model-registry/serve.sh`).

Verified facts that shape the design:
- `.state/cvat-dev-runtime.env` is the `env_file` of `cvat_server` (`cvat/docker-compose.override.yml:115`, via `CVAT_HUB_ENV_FILE` in `.state/cvat.env`); `UPLOAD_TOKEN`/`IVP_SERVER` live there. `.env` and `.state/` are gitignored → the preset line is documented, not committed.
- Browser → Traefik (no timeout) → cvat nginx (`proxy_read_timeout 600s`) → Django proxy → FastAPI in-process. The only 60 s cut is the external Coder app proxy when the Hub is opened via `8086--main--…coder.vts-ai.space` — cannot be raised in-repo.
- `httpx==0.28.1` is a dependency (`cvat/cvat/apps/dataset_hub/pyproject.toml:11`); `requests` is not.
- `app.py:341-344` stacks `@app.exception_handler(IvpError)` / `(CoderConnectionError)` on one 502 handler.
- `training_admin(request)` (`routers/training.py:34-38`) and `record_audit(actor_id, action, dataset_id, detail)` (`database.py:494`).
- UI: `AnnotationContent` + `hasAnnotationHtml` in `cvat-ui/src/components/common/annotation-content.tsx` (sanitizing allowlist renderer, already imported by `pages/workspace/LabelContent.tsx`); antd `Segmented` used in `pages/tabs/DownloadDatasetDialog.tsx:87`; localStorage precedent `dh-viewer-mode` in `pages/tabs/ViewerTab.tsx:148`; `request()` in `api/client.ts` throws `ApiError` with the FastAPI `detail`, so 422/502 messages land in the existing `infer-input-error` alert.
- Tests: `tests/conftest.py` puts `cvat/cvat/apps/dataset_hub` on `sys.path`; closest precedent `tests/test_training_evaluation.py`. No `.venv` in this checkout: `uv venv .venv && uv pip install -e cvat/cvat/apps/dataset_hub pytest` (uv at `~/.local/bin/uv`).

## Step 0 — branch
`git checkout -b huypq/infer huypq/synthetic-view`.

## Step 1 — Backend

**a. `storage_api/inference_geometry.py`** (~+35 lines)
- Replace the two fence `startswith` branches with `_FENCE = re.compile(r"```[a-zA-Z]*\n(.*?)\n?```\Z", re.S)` → covers ```` ```html ````. JSON behaviour unchanged.
- After stripping: `if value.startswith("<") or "data-bbox=" in value: return parse_html_regions(value)`.
- `parse_html_regions(value) -> list[PredictedRegion]`: regex-scan `<(/?)div\b([^>]*)>`; for each opening div with `data-bbox` parse attrs order-independently (`([\w-]+)\s*=\s*"([^"]*)"` / single-quote variant), `data-bbox` split on `[\s,]+` → 4 floats, `data-label` (html.unescape); walk following div tags counting depth to the matching `</div>`; `text` = raw inner HTML stripped or None. Missing/short bbox, missing label, unmatched close → `ValueError`. `PredictedRegion` keeps 0-1000 + positive-area validation. No blocks → `[]`.

**b. `storage_api/ivp.py`** (net ~0)
- Extract lines 355-371 (image data-URL validation + content list) into module-level `user_content(body: InferRequest) -> JsonValue`; `IvpConnector.infer` calls it. `InferRequest.max_tokens` → `Field(ge=1, le=32768)`.

**c. New `storage_api/openai_infer.py`** (~80 lines)
- `class InferError(RuntimeError)`.
- `HTML_LAYOUT_PROMPT = """OCR this image to HTML, arranged as layout blocks…"""` (the user's text verbatim). `PROMPT_TEMPLATES = {"html-layout": HTML_LAYOUT_PROMPT}`.
- `class Endpoint(BaseModel)`: `name` (1-80), `url` (`^https?://`, ≤2000), `model` (1-200), `api_key: SecretStr | None`, `task: InferTask | None`, `prompt: str | None` (≤16000; a value that is a `PROMPT_TEMPLATES` key resolves to that template in a `field_validator`), `max_tokens: int | None` (1-32768).
- `class EndpointChoice(BaseModel)`: `name, url, model, task, prompt, max_tokens` (no key; mirrors `DeploymentChoice`).
- `configured_endpoints() -> list[Endpoint]`: env `INFER_ENDPOINTS` (JSON list); empty → `[]`; invalid → `InferError("INFER_ENDPOINTS is not a valid JSON list of endpoints: …")`.
- `chat_completions_url(url)`: strip `/`; unchanged if it ends with `/chat/completions`; `+ "/chat/completions"` if it ends with `/v1`; else `+ "/v1/chat/completions"`.
- `infer_endpoint(endpoint, body: InferRequest) -> InferResult`: `content = user_content(body)`; headers `Authorization: Bearer` only when a key is set; `httpx.post(chat_completions_url(endpoint.url), json={"model": endpoint.model, "messages": [{"role": "user", "content": content}], "max_tokens": body.max_tokens, "temperature": body.temperature, "stream": False}, headers=…, timeout=600, follow_redirects=False)`; `raise_for_status`; `ChatResponse.model_validate_json`; `HTTPStatusError | TransportError | ValidationError` → `InferError` with status + body[:1000], key redacted; empty completion → `InferError`; `regions = parse_regions(text) if body.task != "question-answering" else []`; return `InferResult(text, elapsed_ms, regions)`.
- `# ponytail:` note: synchronous call; if runs routinely exceed the external 60 s proxy, the upgrade is an async job + polling.

**d. `storage_api/routers/mlops.py`** (~+30 lines)
- `class EndpointInferRequest(InferRequest)`: `preset: str | None`, `url: str | None` (`^https?://`, ≤2000), `model: str | None` (≤200), `api_key: str | None` (≤4096); validator: `preset` or (`url` and `model`), else `ValueError("Choose a preset or enter both endpoint URL and model")`. When `preset` is set, server values win.
- `GET /v1/mlops/endpoints` → `list[EndpointChoice]` (`training_admin`; `model_dump(exclude={"api_key"})`).
- `POST /v1/mlops/infer` → `InferResult`: `training_admin`; resolve preset by name (404 if unknown) or build `Endpoint(name="custom", url, model, api_key=SecretStr(...) if api_key else None)`; `try infer_endpoint except (ValueError, OSError) → HTTPException(422)`; `record_audit(user.user_id, "model.inferred", None, {"endpoint": url, "model": model, "preset": preset, "elapsed_ms": …})`.

**e. `storage_api/app.py`** (+2 lines): import `InferError`; stack `@app.exception_handler(InferError)` on `mlops_service_error` (502).

**f. Config/docs**
- `cvat/hub-infra/README.md` (~line 34): bullet `INFER_ENDPOINTS` (optional JSON list `[{name,url,model,api_key?,task?,prompt?,max_tokens?}]`; `prompt` may be literal text or the template key `html-layout`) with the exact sample line for the coder/chandra preset: `{"name":"VTS-AI Parsing","url":"https://9222--main--frontier--idp-lab.coder.vts-ai.space","model":"chandra","task":"document-layout","prompt":"html-layout","max_tokens":30000}` (30000 leaves room for the ~2k prompt+image tokens inside the 32768 context; confirm in Step 4).
- Add that line to `.state/cvat-dev-runtime.env` (gitignored) so the running stack has the preset.

## Step 2 — UI (`cvat/cvat-ui/src/components/dataset-hub/`)

**a. `api/client.ts`** (+8 lines next to `inferIvpModel`): `InferBody` type (reused by `inferIvpModel`); `InferEndpoint = { name; url; model; task: InferTask | null; prompt: string | null; max_tokens: number | null }`; `getInferEndpoints()` → `GET /v1/mlops/endpoints`; `inferEndpoint(body: InferBody & { preset; url; model; api_key })` → `POST /v1/mlops/infer`.

**b. `pages/InferPage.tsx`** (~+60/-5)
- State: `mode: "ivp" | "endpoint"` (initial `"endpoint"` when `?endpoint=` present); `endpointUrl`/`endpointModel` from localStorage `dh-infer-endpoint-url|model`; `apiKey` (never persisted); `endpoints = useQuery(["mlops","endpoints"], getInferEndpoints, enabled admin, staleTime Infinity)`.
- `applyPreset(item)`: set url/model (+localStorage); if `item.task` set task + prompt; if `item.max_tokens` set maxTokens. `selectPreset(name)` → `history.replace("/infer?endpoint=…")`; a `useEffect` applies the deep-linked preset once `endpoints.data` loads. Editing url/model clears the preset.
- `ready = mode === "endpoint" ? url && model : deployment RUNNING && openai_compatible`.
- "Model triển khai" card: `<Segmented block data-testid="infer-mode" options=[Deployment IVP | Endpoint OpenAI]>` spanning both columns; ivp mode renders the existing Select/meta/buttons untouched; endpoint mode renders `.infer-endpoint-fields`: preset `Select` (`data-testid="infer-endpoint-preset"`, presets + "Tuỳ chỉnh"), `Input` URL (`infer-endpoint-url`, placeholder `https://host[/v1]`), `Input` model (`infer-endpoint-model`), `Input.Password` API key (`infer-endpoint-key`, `autoComplete="off"`, hint "không lưu").
- `infer()`: endpoint mode → `inferEndpoint({...body, preset: presetName || null, url: presetName ? null : url, model: presetName ? null : model, api_key: apiKey || null})`; ivp mode unchanged (publications invalidation only there).
- `max_tokens` InputNumber `max={32768}`.
- Copy: spinner text → "Đang chờ phản hồi từ model…"; submit hint mode-aware ("Nhập URL và model của endpoint"); box-format hint adds `hoặc HTML các khối <div data-bbox="x1 y1 x2 y2" data-label="…">`; raw summary "JSON kết quả" → "Kết quả thô"; the "quay lại để giải phóng checkpoint" footer only in ivp mode. One hint line in endpoint mode: "Qua Coder, phản hồi dài hơn 60 s sẽ bị cắt (504)."

**c. `pages/InferBoxes.tsx`** (+6/-2): import `AnnotationContent, { hasAnnotationHtml }`; wrap each entry in a `<div>`; keep the `<button>` for label + bbox; render `region.text` as a sibling `<div className="infer-box-text"><AnnotationContent …/></div>` when `hasAnnotationHtml`, else `<p className="infer-box-text">` (tables inside `<button>` are invalid HTML).

**d. `pages/infer.css`** (+4 rules): `.infer-endpoint-fields { grid-column: 1 / -1; display: grid; grid-template-columns: repeat(2, minmax(0,1fr)); gap: 12px }`, its `label` styling (match existing `.infer-model-select`), single column under the existing 980px media query, `.infer-box-text { font-size: 12px }`.

## Step 3 — Tests
- New `tests/test_infer_endpoints.py` (~70 lines, pure unit like `test_training_evaluation.py`):
  - `parse_regions` HTML: basic block; attribute order swapped; single-quoted attrs; comma bbox; ```` ```html ```` fence; `<table>` inside a block keeps inner HTML; nested plain `<div>` stays in parent text; out-of-range bbox → `ValueError`; 3-number bbox → `ValueError`; no blocks → `[]`; JSON regression (`[{"label":"Text","bbox_2d":[0,0,100,100]}]` and ```` ```json ```` fence).
  - `chat_completions_url` three cases.
  - `configured_endpoints`: unset → `[]`; valid JSON with key → `SecretStr`; `"prompt": "html-layout"` resolves to `HTML_LAYOUT_PROMPT`; `"nope"` → `InferError`.
  - `EndpointInferRequest`: preset-only ok; url+model ok; neither → error; `ftp://` → error; `max_tokens=32768` ok, `40000` → error.
  - `infer_endpoint` with `monkeypatch.setattr(openai_infer.httpx, "post", fake)`: Bearer header only when key set; body has `model`, `stream: False`; an HTML completion yields regions; 500 → `InferError`.
- `cvat/tests/dataset-hub-browser/tests/mlops.spec.ts` (+2 lines): add `'endpoints'` to the ordinary-user 403 list; admin `GET …/mlops/endpoints` → 200.

## Step 4 — Verification
```
uv venv .venv && uv pip install -e cvat/cvat/apps/dataset_hub pytest
.venv/bin/python -m pytest -q tests/test_infer_endpoints.py tests/test_training_evaluation.py
```
- UI type-check with the throwaway Docker tsc build used on the synthetic-view branch (`.state/Dockerfile.synthetic-view-types` pattern) on the touched files.
- Add the `INFER_ENDPOINTS` line to `.state/cvat-dev-runtime.env`; rebuild/recreate `cvat_server` and `cvat_ui` (`docker compose --env-file .state/cvat.env -f cvat/docker-compose.yml -f cvat/docker-compose.override.yml build cvat_server cvat_ui && … up -d --no-deps cvat_server cvat_ui`).
- From inside `cvat_server`: `python -c "import httpx; print(httpx.get('https://9222--main--frontier--idp-lab.coder.vts-ai.space/v1/models', follow_redirects=False).status_code)"` → 200 (container egress differs from the workspace).
- API: `GET /api/dataset-hub/v1/mlops/endpoints` as admin → the preset without key; `POST /v1/mlops/infer` with the preset, task `document-layout`, one page PNG from `vlm-hard-v1.6` → regions with labels from the 11-label set and HTML `text`; confirm vLLM accepts `max_tokens` 30000 (lower the sample if it rejects); `POST` with `url`+`model` custom → same result; bad URL → 502 with a readable message; non-admin → 403.
- Browser `/infer?endpoint=VTS-AI%20Parsing`: mode switches to Endpoint, fields prefilled, prompt prefilled, max tokens 30000; run on a page → boxes drawn, HTML (incl. tables) rendered under each box; "Kết quả thô" shows the HTML; IVP mode still lists deployments and works as before.

## Risks / notes
- **60 s external proxy** on the Coder origin: long pages may 504 in the browser while the server finishes anyway. Not fixable in-repo; noted in the UI hint. Upgrade path: async job + polling.
- **SSRF**: admin-only, `follow_redirects=False`, scheme-restricted; the server will POST a chat body to any http(s) host. Accepted (admins already deploy arbitrary images via IVP).
- `api_key` never logged or returned; error bodies redact it.
- Model HTML is rendered only through the existing sanitizing `AnnotationContent` (no `<img>`, no attributes), same as label content today.

Skipped: saving runs as annotation sets, DB-stored endpoints, async inference, a dedicated HTML task. Add when needed.

## Path policy
No environment-specific URL in the repo: the coder endpoint lives only in `.state/cvat-dev-runtime.env` (documented sample in `cvat/hub-infra/README.md`). The prompt text is a generic constant.

## Follow-up — runaway pages and dataset batch runs (done)

**Runaway pages.** On some pages the layout model repeats itself until `max_tokens`. The preset now uses 16384 tokens,
matching `IDP-Training-Pipeline/deployment`. When `finish_reason == "length"`, `parse_regions(text, truncated=True)`
drops the unclosed last block instead of rejecting the reply. The result is flagged `truncated`, and the UI shows a warning.

**Batch runs saved to the Hub** (endpoint mode of `/infer`, admin-only):
- `infer_runs` and `infer_run_items` (`schema.sql`); helpers in `storage_api/db/infer_runs.py`. Counts are aggregated from items.
- `storage_api/infer_worker.py`: `INFER_CONCURRENCY` slot threads (default 2). Each slot holds an advisory lock, so the
  limit is global across uvicorn processes. Each slot claims one image at a time, ordered by `priority DESC`,
  then run age, then name. Opening an image calls `POST …/items/{sha}/prioritize`, so it runs at the next free slot.
  A failed image retries 3 times. A claim older than 15 minutes is taken over.
- When a run has no open images, it moves to `merging`. Done images become one COCO set: pixel xywh, the block's HTML in
  top-level `text`, and categories taken from the labels returned. It is committed with
  `source_system=model-infer`, `review_status=pending` and `metadata.infer_run_id`, under
  `object-detection` (layout or object) or `text-detection`. It is accepted or rejected in the image inspector.
- No key is stored: a preset run re-reads its key from `INFER_ENDPOINTS`, and a typed endpoint runs without one.
- Routes: `POST/GET /v1/mlops/infer-runs`, `GET /v1/mlops/infer-runs/{id}` (with items),
  `GET …/items/{sha}` (regions and raw text), `POST …/items/{sha}/prioritize`, `POST …/cancel`.
- Limit: one annotation set holds at most 10000 images, so larger datasets are rejected for now.

Verified on `vlm-hard-v1-6-sample` (10 pages): all done, 2 truncated with partial blocks kept, the prioritized image
claimed first, at most 2 in flight, and the set visible in the image workspace with HTML text.

## Follow-up — phone photos and PDFs (done)

**EXIF orientation.** Browsers rotate a photo by its EXIF orientation, but vLLM receives the raw pixels, so boxes on
phone photos came out sideways. `ivp.upright()` now applies `ImageOps.exif_transpose` before the image is sent, which
covers both single and batch inference. The model's boxes therefore refer to the upright image. The hub stores the raw
image and its raw size, so `build_coco` maps each box back to the raw frame with `raw_frame_bbox(bbox, orientation)`
before converting it to pixels. The orientation is stored per item (`infer_run_items.orientation`).

**Images and PDFs from the batch panel.** "Thêm và chạy" adds the chosen files to the dataset through the same path as
the dataset's update dialog, then starts a run on those images only:
1. `getWorkingState` (refuses if an update or revert is in progress).
2. Images: `uploadDirect` + `commitIngest`, in chunks of 20. A quarantined image stops the flow.
3. PDFs: `uploadDirect`, then `POST /v1/ingest/pdf-split`. Each page is rendered at the chosen `dpi` (default 200, 72–600; a field next to the file picker) and committed as an image;
   the response now lists the page hashes (`content_sha256s`).
4. `applyWorkspaceUpdate` adds the new images to the dataset's working copy.
5. `POST /v1/mlops/infer-runs` with `content_sha256s` set, so only these images are run. A hash outside the dataset → 422.

**PDF in the playground.** Superseded by the playground queue below.

## Follow-up — review workspace (done)

The Infer page now opens on **"Duyệt kết quả"**. The old form and result stay under **"Playground"** (`?view=playground`).
The review tab is laid out like the IDP Form Management screen:

- **Run bar:** pick the dataset and run, see progress, cancel. "Lần chạy mới" opens a drawer with the endpoint form,
  "run the whole dataset", and "upload and run".
- **File list (left):**
  - Filters (all / new / edited / verified) with counts, and a search box.
  - PDF pages are grouped under their file.
  - × removes an image from the run and from the dataset working copy (`remove_hashes`).
- **Canvas (center):**
  - Zoom and fit.
  - Boxes can be moved, resized (8 handles) and drawn ("Vẽ box").
  - A click on a box scrolls its card in the right panel into view and highlights it.
- **Inspector (right):**
  - Resizable, 280 px up to 70% of the window; the width is remembered.
  - One card per block: label, coordinates, HTML text and a rendered preview.
  - Buttons: Lưu, Khôi phục, Duyệt / Bỏ duyệt, Xoá.
- **Keys:** ←/→ change file, ↑/↓ change block, C verifies, Del deletes a block, Ctrl+S saves.

**Saving.** A run no longer commits its predictions. The predictions stay in `infer_run_items.regions`, and edits go to
`edited_regions`. `PATCH /v1/mlops/infer-runs/{run}/items/{sha}` takes one of these: `regions`, `revert`, or `review_status`
(`new` / `edited` / `verified` / `removed`). Only verified images reach the dataset. The worker keeps one
**accepted** annotation set per run (`infer_runs.verified_set_id`):
- Newly verified images are merged into the current set (`supersedes`).
- If a saved image leaves "verified" (edited, un-verified or removed), the worker rebuilds the set with all verified
  images, then rejects the old set. Rejected sets are hidden.
- `n_verified` and `n_saved` show the progress; `sync_error` shows a failed save, which is retried after 60 s.

Verified live on a 2-page PDF run:
- Verify → accepted set.
- Edit and verify page 2 → merged into that set.
- Un-verify page 1 → new set with page 2 only; the old set is rejected.
- Bad PATCH bodies → 422; verifying an unfinished image → 409.

Runs from before this change still have their pending prediction set (`annotation_set_id`).

## Follow-up — playground runs whole PDFs (done)

The Playground now runs every page of a PDF, the way the IDP webapp does. Nothing is saved to a dataset.

- **Upload once:** `POST /v1/mlops/playground/pdf` (admin, multipart `file`) checks the PDF and returns
  `{id, name, n_pages}`.
  - The file is kept in `$TMPDIR/dataset-hub-playground/<sha256>.pdf`.
  - Files older than 6 hours are deleted on the next upload.
  - This replaces `POST /v1/mlops/pdf-page`, which re-uploaded the PDF for every page.
- **Read pages:** `GET /v1/mlops/playground/pdf/{id}/pages/{n}` returns the page as a PNG at `?dpi=` (default 200, 72–600; the playground has a DPI field), the same image the
  model gets in a batch run. With `?width=` it returns a JPEG thumbnail instead. An expired file → 404.
- **Queue (in the browser):**
  - Two pages run at a time; the page on screen goes first when a slot frees up.
  - A new file starts at once when the model and prompt are ready.
  - "Dừng" drops the waiting pages; each page can be re-run on its own.
- **Viewer:**
  - A thumbnail rail (toggle, remembered) shows each page's state.
  - ‹ › and ←/→ change page.
  - The right panel switches between "Hiển thị" (blocks, linked to the boxes) and "Raw" (the model's text).

The temporary files are local to one server container, so with several `cvat_server` replicas the page route would need
sticky sessions or shared storage.
