# Synthetic dataset view — branch `huypq/synthetic-view`

## Context
Synthetic datasets produced by the data-synthetic generator (e.g. `vlm-hard-v1.6`) carry far more per-page information than labeled datasets: form, augmentation profile, exact degradation parameters, characteristics/exhibits, KIE field truth, layout block names, plus dataset-level recipe, label counts and hardness scores. Dataset-Hub only knows `datasets.is_synthetic`. Goal: ingest selected synthetic datasets into Dataset-Hub through the normal API (decided by user) and surface that extra info inside the existing detail page, viewer and image inspector, without new backend endpoints, dependencies or a separate UI.

Decisions already made with the user:
- Ingest into the DB (images via S3, boxes as a COCO annotation set via the stock "Custom" converter, which already matches data-synthetic's `labels.json` shape). Dataset-level summary in `datasets.metadata.synthetic`; per-page info in `image_aliases.attrs.synthetic`.
- Cards appear in `/datasets` as a normal DB dataset (purple Synthetic tag already exists); detail page gets a synthetic tab + viewer filters + inspector section.
- Push script lives in `cvat/cvat/apps/dataset_hub/dataset_hub_tools/push_synthetic.py` with subset flags (`--forms`, `--per-form`, `--limit`); first run is a subset, full run later.

Verified constraints that shape the design:
- `storage_client/custom_labels.py:172-186` requires unique image basenames across the `--samples` tree; raw folders repeat `sample_000001_page_0001.png` per form → stage files as `<form>__<sample>_page_NNNN.png` (same naming as the dataset's own `images/`).
- `storage_client/uploader.py:96-108` `walk_images` uses `follow_symlinks=False` → **staging must hardlink (os.link, copyfile fallback), not symlink.**
- KIE-only samples (e.g. `raw/lift-a-1x/sample_000001` in vlm-hard-v1.6) have no `.labels.json`; `finish_conversion` (custom_labels.py:193-197) rejects images without a label page → stage an empty `{"pages":{"0":{"boxes":[]},...}}` for them.
- `DatasetCatalogItem extends DatasetResponse` (models.py:194) so `metadata` ships in every list row → keep `metadata.synthetic` compact (~90 KB for vlm-hard-v1.6, 509 merged forms).
- `POST /v1/assets/search` already supports `attrs_contains` (JSONB `@>`, `storage_api/db/search.py:66-68`); `SearchRequest` in `api/types.ts:502-511` already has the field. No backend change needed for filtering.

## Features (what a synthetic dataset adds over a normal one)
Everything below appears only when `metadata.synthetic` / `attrs.synthetic` exist; normal datasets look exactly as before.

- **Synthetic tab** (sidebar group "Dữ liệu", after the viewer tab, `?tab=synthetic`):
  - *Tổng quan*: documents, pages, boxes, forms; hardness model, content score, TEDS-S, BBox F1@0.75.
  - *Thành phần*: layout label counts, augmentation profiles, degradations, characteristics.
  - *Form (n)*: one row per form with truth, samples, pages, boxes, profiles, per-form content score and TEDS-S. Clicking a form opens the Data tab already filtered to it (`?tab=viewer&form=<form>`).
- **Data tab filters**: under "Lọc", four selects — form, degradation, profile, characteristic — sent as `attrs_contains` and counted in the filter badge.
- **Data tab views**: a "Synthetic" column in "Bảng" (`form · p<page>` + degradation pills) and a purple `form · p<page>` caption under each tile in "Lưới".
- **Image inspector**: a "Thông tin tổng hợp" block with form/sample/page/truth/profile, chips (degradations purple, geometry warp gold, characteristics/exhibits cyan, or "trang sạch"), the exact degradation parameters table (or skipped/none), the augraphy profile, and collapsible "Khối bố cục" (layout blocks) and "Trường KIE" (field truth, first page only).
- **Info tab**: the raw `synthetic` blob is hidden from custom metadata (it is shown in the Synthetic tab instead).
- **List**: the dataset card carries the existing purple Synthetic tag (`is_synthetic`).
- **CLI**: any `--samples` upload may put `<image stem>.attrs.json` beside a page; its object is merged into that image's attrs (not into COCO). `push_synthetic` uses this.

Caveat: hardness tiles and per-form scores come from the source `hardness.json` (whole dataset); counts cover only the pushed pages, so a subset push mixes the two.

## Step 0 — branch
`git checkout -b huypq/synthetic-view` from `main`.

## Step 1 — Generic attrs sidecar in the Custom converter (client only, ~8 lines)
Rule: in `--samples` mode, `<image stem>.attrs.json` next to a page image is merged top-level into that image's `CommitItem.attrs`; it is excluded from COCO shards (server reads `custom_source` from shards/attrs at `storage_api/db/cvat.py:16,263` and `archive_review_import.py:68`, so that shape stays unchanged).

- `storage_client/source_layout.py`: add `attrs: dict[str, JsonValue] = Field(default_factory=dict)` to `CustomSource` (import `JsonValue` from pydantic, as `annotation_uploader.py:9` does). Round-trips through the sqlite index via `model_dump_json`/`model_validate_json` unchanged. Check nothing hashes `CustomSource` (frozen model with a dict field is fine unless hashed).
- `storage_client/custom_labels.py`: in `stream_samples_to_coco` (lines 232-235) read `image.with_name(f"{image.stem}.attrs.json")` if it exists and pass `attrs=`; at lines 125 and 403 use `source.model_dump(mode="json", exclude={"attrs"})`.
- `storage_client/uploader.py:377-379`: build attrs as `{**source.attrs, "relative_path": ..., "custom_source": source.model_dump(mode="json", exclude={"attrs"})}` (sidecar first so the CLI's own keys win).
- Docs: one sentence in the `update_dataset.py` docstring (after line 30) and one paragraph in `CLI_GUIDE.md` §7.

## Step 2 — `dataset_hub_tools/push_synthetic.py` (new, ~150 lines, stdlib + `storage_client.api`)
Args: `--root`, `--api-url` (env `DATASET_HUB_URL`), `--api-key` (env `DATASET_HUB_API_KEY`), `--dataset-id` (default uuid4), `--slug`, `--pretty-name` (default dataset name), `--forms` (repeatable), `--per-form`, `--limit` (page cap), `--stage-dir` (required; must be on the same filesystem as `--root` for hardlinks; never written inside `--root`), `--dry-run`, pass-through `--batch-size`, `--concurrency`, `--annotation-shard-size`.

Pure functions (testable without network): `read_manifest`, `scan`, `select`, `stage` (staging also returns the summary, so box/label counts describe exactly what was staged). Port the manifest/forms logic from data-synthetic's `webapp/server.py` (`DatasetIndex`, `dataset_detail`; copy ~40 lines; do not import across repos).

Flow:
1. `manifest.jsonl` → rows keyed `(form, sample, page)`.
2. Each `raw/<dir>/_item.json`: `base_form = re.sub(r"__\d+$", "", dir)`; per form collect `profile = Path(env.AUGMENTATIONS_FILE).stem`, characteristics; map `(base_form, sample) → sample_dir`, first wins (as `DatasetIndex`).
3. Select by `--forms`, first `--per-form` samples per form (sorted), stop at `--limit` pages.
4. Stage `<stage>/<form>/<form>__<sample>/`:
   - `<form>__<sample>_page_NNNN.png` → `os.link`, `except OSError: shutil.copyfile`; skip if present (idempotent; keeps mtime so the CLI checkpoint digest is stable).
   - `<form>__<sample>.labels.json` → copy of raw labels, or synthesized empty pages when absent.
   - `<form>__<sample>_page_NNNN.attrs.json` → `{"synthetic": {...}}` (schema below).
5. `metadata.synthetic` from `dataset.json`, `recipe.yaml` (regex for `labelProfile:` and item `truth:`; no PyYAML), `label-counts.json`, `hardness.json`, restricted to selected forms.
6. `StorageApiConnector` → `POST /v1/datasets` `{dataset_id, slug, pretty_name, is_synthetic: true, task_categories: ["object-detection"], tags: ["synthetic", name], description, metadata: {synthetic}}`; if the id already exists, `PATCH` metadata instead (PATCH replaces metadata wholesale, `db/datasets.py:95-119`).
7. Run the stock update flow as a subprocess (same pattern as `tests/test_custom_samples_integration.py:40-45`): `python -m dataset_hub_tools.update_dataset --api-url … --dataset-id … update --label-format custom --samples <stage> [--dry-run] …`. `--dry-run` stages and prints the plan, skips dataset creation.

Per-page `attrs.synthetic`:
```json
{"synthetic": {"dataset": "vlm-hard-v1.6", "form": "lift-tsr-a01", "sample": "sample_000001", "page": 1,
  "truth": "parsing|kie|both", "profile": "heavy", "characteristics": ["TSR-A01"], "exhibits": [],
  "degradations": ["blur"], "warp": false,
  "degradation_ops": {"blur_sigma": 0.8, "...": 0} , "skipped": false, "augraphy_profile": "default",
  "blocks": [{"name": "Bảng dịch vụ", "type": "Table"}], "fields": {"...": "..."}}}
```
`degradation_ops` = `ops` of the `operations[]` entry whose `pngPath` basename matches the page, else null. `blocks` = `data.json` `labelMeta.pages[k]`. `fields` = `fields.json["fields"]`, **page 1 only** (document-level, ~28 KB; avoid per-page duplication).

`metadata.synthetic` (compact; omit null keys):
```json
{"source": "data-synthetic", "name": "vlm-hard-v1.6", "gitSha": "…", "startedAt": "…", "finishedAt": "…",
 "labelProfile": "dla", "totals": {"documents": 0, "pages": 0, "boxes": 0}, "labels": {"Paragraph": 0},
 "hardness": {"model": "chandra", "content_score": 0, "teds_s": 0, "bbox_f1_at_75": 0, "table_score": 0},
 "filters": {"forms": [], "degradations": [], "characteristics": [], "profiles": []},
 "forms": [{"form": "…", "truth": "parsing", "samples": 0, "pages": 0, "boxes": 0, "profiles": ["medium"], "content_score": 0, "teds_s": 0}]}
```
`# ponytail:` note on `forms`: ~90 KB at full scale rides in every catalog row; drop per-form hardness/profiles if that bites.

## Step 3 — UI (`cvat/cvat-ui/src/components/dataset-hub/`)
a. `pages/workspace/synthetic.ts` (new, ~35 lines): `SyntheticSummary`, `SyntheticPage` types; `syntheticSummary(metadata)`; `pageSynthetic(item: AliasItem): SyntheticPage | null`; `syntheticAttrs({form, degradation, profile, characteristic})` → `{synthetic: {...}}` or null (array containment `{"degradations":["blur"]}` works with `@>`).

b. `pages/DatasetDetailPage.tsx`: add `"synthetic"` to `TabKey` (L31-40) and `{ key: "synthetic", label: "Synthetic", icon: "spark", iconColor: "#6d28d9" }` to the "Dữ liệu" group (L43-66, after viewer). `const synthetic = syntheticSummary(dataset.metadata)`; filter the item out of the SideNav groups (L318) when null. `openDefaultTab` also deletes `form`; add `openFormInViewer(form)` mirroring `openVersionInViewer` (tab=viewer, form=X). Content switch: render `<SyntheticTab synthetic onOpenForm>` (empty state if `?tab=synthetic` on a non-synthetic dataset); pass `synthetic` and `initialForm={searchParams.get("form") ?? ""}` to `ViewerTab`.

c. `pages/tabs/SyntheticTab.tsx` + `synthetic-tab.css` (new): `DatasetTabHeader` (title "Synthetic", description `name · gitSha[:7] · labelProfile`); stat tiles via existing `.metadata-derived-grid` (documents, pages, boxes, forms, content_score, teds_s); label counts, profiles, degradations and characteristics in the existing `.metadata-taxonomy-grid` / `.metadata-value-list`; forms table in `.dataset-viewer-scroll > table.dataset-viewer-table` with rows as `<button data-testid="synthetic-form-<form>">` → `onOpenForm`. No sorting. Wrapper reuses `.metadata-panel` / `.metadata-content` / `.metadata-section` from the Info tab; `synthetic-tab.css` has 2 rules.

d. `pages/tabs/ViewerTab.tsx`: props `synthetic`, `initialForm`. State `syn = {form: initialForm, degradation, profile, characteristic}`; `search` gains `attrs` (initialised from `initialForm`). `queryFn` (L151-154) adds `attrs_contains: search.attrs`; `onSubmit` sets `attrs: syntheticAttrs(syn)`; `advancedCount` counts non-empty syn values. Inside `#viewer-advanced` (after L317), when `synthetic`: four `<select data-testid="viewer-synthetic-form|degradation|profile|characteristic">` fed from `synthetic.filters.*`. Table: extra "Synthetic" column (`form · p<page>` + degradation pills) when `synthetic`; `GridCell` gets a `<small>` caption line from `pageSynthetic(item)`.

e. `pages/workspace/ImageInspector.tsx`: at the end of the sidebar (outside the labels spinner, since it needs no fetch), when `pageSynthetic(item)`: a `.hub-object-properties` block `data-testid="image-synthetic"` titled "Thông tin tổng hợp" with form/sample/page/truth/profile line, chips (degradations, warp, characteristics, exhibits as antd `Tag`), degradation-ops key/value table or "trang sạch", `<details>` "Khối bố cục" (blocks) and "Trường KIE" (fields) as `<pre>` JSON. Small rules for chips, ops table, grid caption and the filter selects in `data-workspace.css`.

f. `pages/tabs/InfoTab.tsx:89`: filter `key !== "synthetic"` out of `customMetadataEntries`.

## Step 4 — Tests (repo `tests/`)
- `tests/test_custom_labels.py`: `test_samples_merge_attrs_sidecar(tmp_path)` — one page + `.attrs.json` → `conversion.sources[rel].attrs` equals sidecar; shard image `custom_source` has no `attrs` key.
- `tests/test_push_synthetic.py` (new): tiny fixture tree (2 forms, one KIE-only, 1×1 PNGs, `manifest.jsonl`, `_item.json`, `_degradation.json`) → `scan()` + `select()` + `stage()`, then run the stock converter on the staged tree; assert staged names, synthesized empty labels, sidecar content, `filters.forms`.
- `tests/test_custom_samples_integration.py`: add one `.attrs.json` and assert `asset["attrs"]["synthetic"]` (live-stack only).
- Playwright: skipped.

## Step 5 — Verification (local stack is up at http://localhost:8086; key = `.env` `ADMIN_API_KEY` or a UI-issued key)
```
cd cvat/cvat/apps/dataset_hub
python -m pytest ../../../../tests/test_custom_labels.py ../../../../tests/test_push_synthetic.py
DATASET_HUB_URL=http://localhost:8086 DATASET_HUB_API_KEY=… python -m dataset_hub_tools.push_synthetic \
  --root <synthetic-data>/vlm-hard-v1.6 --stage-dir <same-disk>/stage-vlm-hard-v1.6 --slug vlm-hard-v1.6-sample \
  --forms lift-tsr-a01 --forms lift-a-1x --forms lift-tsr-d01-table --per-form 2 --dry-run   # then without --dry-run
```
Then in the browser (`/datasets/<id>?tab=synthetic`): tiles + forms table; row click → viewer with `?form=`; viewer selects filter (confirm via `POST /v1/assets/search {attrs_contains:{synthetic:{degradations:["blur"]}}}`); table column + grid caption; inspector shows boxes (COCO) and the "Thông tin tổng hợp" block; InfoTab no longer dumps the blob; list card shows the Synthetic tag. Rebuild UI (`make build`/`make up`) as the Makefile prescribes.

## Risks / notes
- 100-shard cap per update: 82,887 pages ÷ 1000 = 83 shards; `--annotation-shard-size` passed through.
- Checkpoint sqlite lands next to the stage dir (`update_dataset.py:97`); reuse the same `--stage-dir` to resume, new dir = new operation.
- Repeated sample ids across `__N` folders: first wins, log and skip.
- KIE-only pages land unlabeled (empty boxes) and count toward "Chưa có nhãn".
- Full ingest ≈ 110 GB PNG through S3; run the subset first.

Skipped: PyYAML, sortable forms table, Playwright spec, KIE fields as annotations, labels-html/content-html views. Add when needed.

## Path policy
No code, test or doc in this repo hardcodes a path to the data-synthetic repo or to a synthetic dataset. The dataset root and stage dir are CLI arguments; tests build a fixture in `tmp_path`. Absolute paths inside the source data (e.g. `pngPath` in `_degradation.json`, `recipePath` in `dataset.json`) are matched by basename or dropped, never stored.
