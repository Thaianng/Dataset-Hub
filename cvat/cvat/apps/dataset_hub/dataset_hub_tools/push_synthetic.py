"""Push a data-synthetic dataset (raw/<form>/sample_NNNNNN/ layout) into Dataset Hub.

    DATASET_HUB_URL=http://host:8086 DATASET_HUB_API_KEY=dh_... \\
    python -m dataset_hub_tools.push_synthetic --root <dataset dir> \\
        --stage-dir <dir on the same disk> --slug vlm-hard-v1-6 \\
        [--forms FORM ...] [--per-form N] [--limit PAGES] [--dry-run]

Selected samples are staged as a Custom --samples tree (hardlinks, unique
<form>__<sample>_page_NNNN.png names, one <page>.attrs.json per page) and
uploaded by the stock `update_dataset update --label-format custom --samples`.
Per-page generation info lands in image attrs under "synthetic"; the dataset
summary lands in datasets.metadata["synthetic"] (is_synthetic=true). A sample's
KIE answer (fields.json) rides on its first page as "fields", with its schema
as "schema" in the kie-result form ({fields: [{key, type, description, fields}]}):
the schema of kie-result/<form>__<sample>.json when the dataset has one, else
built from fields.json with descriptions from the template's
schema.descriptions.json under --templates (default: scripts/lift/templates
found above --root). Every page carries "kie_boxes", the field locations that
fall on it (JSON Pointer -> [[x0, y0, x1, y1], ...] in 0-1000), when fields.json
has "locations".

The stage dir is never written inside --root. Reuse the same --stage-dir to
resume an interrupted upload. The summary describes the latest push only:
to add forms later, push the union selection.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID, uuid4

PAGE_RE = re.compile(r"^(sample_\d{6}(?:__[\w-]+)?)_page_(\d{4})\.png$")


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def base_form(folder: str) -> str:
    return re.sub(r"__\d+$", "", folder)


@dataclass
class Sample:
    form: str                    # merged form name (raw/<form>__N folders are one form)
    sample: str
    directory: Path
    profile: str | None          # augmentation profile of the recipe batch
    pages: list[tuple[int, str]] = field(default_factory=list)   # (1-based page, png name)


def read_manifest(root: Path) -> dict[tuple[str, str, int], dict]:
    rows = {}
    path = root / "manifest.jsonl"
    if path.is_file():
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    row = json.loads(line)
                    rows[(row["form"], row["sample"], int(row["page"]))] = row
    return rows


def scan(root: Path) -> list[Sample]:
    """Same merge rule as data-synthetic's viewer (webapp/server.py DatasetIndex):
    raw/<form>__N folds into <form> unless its sample ids repeat ones already seen."""
    raw = root / "raw"
    folders = sorted((p for p in raw.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))),
        key=lambda p: (base_form(p.name), int(m.group(1)) if (m := re.search(r"__(\d+)$", p.name)) else 1))
    seen: dict[str, set[str]] = defaultdict(set)
    samples = []
    for folder in folders:
        sample_dirs = sorted(p for p in folder.iterdir() if p.is_dir() and p.name.startswith("sample_"))
        name = base_form(folder.name)
        if any(p.name in seen[name] for p in sample_dirs):
            name = folder.name
        item = read_json(folder / "_item.json")
        env = (item or {}).get("env") or {}
        profile = (Path(env["AUGMENTATIONS_FILE"]).stem if env.get("AUGMENTATIONS_FILE") else "none") if item else None
        for directory in sample_dirs:
            sid = directory.name
            names = set(os.listdir(directory))
            if f"{sid}.labels.json" not in names and f"{sid}.fields.json" not in names:
                continue
            pages = sorted((int(m.group(2)), n) for n in names if (m := PAGE_RE.match(n)) and m.group(1) == sid)
            if pages:
                seen[name].add(sid)
                samples.append(Sample(name, sid, directory, profile, pages))
    return samples


def select(samples: list[Sample], forms: list[str] | None, per_form: int | None, limit: int | None) -> list[Sample]:
    taken: Counter = Counter()
    chosen, pages = [], 0
    for sample in sorted(samples, key=lambda s: (s.form, s.sample)):
        if forms and sample.form not in forms:
            continue
        if per_form is not None and taken[sample.form] >= per_form:
            continue
        if limit is not None and pages + len(sample.pages) > limit:
            break
        taken[sample.form] += 1
        pages += len(sample.pages)
        chosen.append(sample)
    return chosen


def find_templates(root: Path) -> Path | None:
    """scripts/lift/templates of the data-synthetic checkout that holds --root (generated/<name>)."""
    for parent in root.resolve().parents:
        candidate = parent / "scripts" / "lift" / "templates"
        if candidate.is_dir():
            return candidate
    return None


def form_descriptions(templates: Path | None, form: str) -> dict | None:
    """The template's schema.descriptions.json: the fields tree with a "vi | en" line per leaf."""
    if templates is None:
        return None
    return read_json(templates / base_form(form.removeprefix("lift-")) / "schema.descriptions.json")


def _description(node) -> str | None:
    if isinstance(node, list):
        node = node[0] if node else None
    if isinstance(node, dict):
        node = node.get("__desc")
    if not isinstance(node, str) or not node.strip():
        return None
    return node.split(" | ", 1)[0].strip()[:300]      # the Vietnamese half; kie-result caps descriptions at 300


def _field(key: str, shape, values: list, described) -> dict:
    """One kie-result field: the shape (blank schema or value) sets the kind, values tell boolean from string."""
    present = [value for value in values if value not in (None, "")]
    entry = {"key": key}
    if isinstance(shape, dict):
        entry["type"] = "object"
        rows = [value for value in present if isinstance(value, dict)]
        entry["fields"] = _fields(shape, rows, described)
    elif isinstance(shape, list) and shape and isinstance(shape[0], dict):
        entry["type"] = "table"
        rows = [row for value in present if isinstance(value, list) for row in value if isinstance(row, dict)]
        entry["fields"] = _fields(shape[0], rows, described[0] if isinstance(described, list) and described else described)
    elif isinstance(shape, list) or any(isinstance(value, list) for value in present):
        entry["type"] = "list"
    elif any(isinstance(value, bool) for value in present):
        entry["type"] = "boolean"
    else:
        entry["type"] = "string"
    description = _description(described)
    if description:
        entry["description"] = description
    return entry


def _fields(shape: dict, rows: list[dict], described) -> list[dict]:
    keys = [key for key in shape if key != "__desc"]
    keys += [key for row in rows for key in row if key not in keys and key != "__desc"]
    described = described if isinstance(described, dict) else {}
    return [_field(key, shape.get(key, next((row[key] for row in rows if key in row), None)),
                   [row[key] for row in rows if key in row], described.get(key)) for key in keys]


def kie_schema(fields: dict, descriptions: dict | None) -> dict | None:
    """fields.json -> kie-result schema. Its blank `schema` gives the shape (keys of empty tables too);
    the answer tells booleans apart; schema.descriptions.json adds one line per field."""
    answer = fields.get("fields")
    if not isinstance(answer, dict):
        return None
    shape = fields.get("schema") if isinstance(fields.get("schema"), dict) else answer
    result = _fields(shape, [answer], descriptions)
    return {"fields": result} if result else None


def kie_result_schema(root: Path, stem: str) -> dict | None:
    """The schema of kie-result/<form>__<sample>.json (descriptions included), when the dataset ships one."""
    result = read_json(root / "kie-result" / f"{stem}.json")
    schema = result.get("schema") if isinstance(result, dict) else None
    return schema if isinstance(schema, dict) and isinstance(schema.get("fields"), list) and schema["fields"] else None


def kie_boxes(fields: dict | None, page: int) -> dict | None:
    """fields.json locations on one page: {pointer: [{page: "0", bbox}]} -> {pointer: [[x0, y0, x1, y1], ...]}."""
    locations = (fields or {}).get("locations")
    if not isinstance(locations, dict):
        return None
    boxes = {}
    for pointer, entries in locations.items():
        found = [entry["bbox"] for entry in entries if isinstance(entry, dict) and str(entry.get("page")) == str(page - 1)
                 and isinstance(entry.get("bbox"), list) and len(entry["bbox"]) == 4]
        if found:
            boxes[pointer] = found
    return boxes or None


def link(source: Path, target: Path) -> None:
    if target.exists():
        return
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def stage(root: Path, chosen: list[Sample], stage_dir: Path, templates: Path | None = None) -> dict:
    """Write the Custom samples tree and return metadata["synthetic"]."""
    if stage_dir.resolve().is_relative_to(root.resolve()):
        raise ValueError("--stage-dir must be outside --root")
    descriptions: dict[str, dict | None] = {}
    manifest = read_manifest(root)
    meta = read_json(root / "dataset.json", {}) or {}
    hardness = read_json(root / "hardness.json", {}) or {}
    recipe = (root / "recipe.yaml").read_text(encoding="utf-8") if (root / "recipe.yaml").is_file() else ""
    name = meta.get("dataset") or root.name
    labels: Counter = Counter()
    forms: dict[str, dict] = {}
    filters: dict[str, set] = defaultdict(set)
    totals = Counter()
    for sample in chosen:
        sid, folder = sample.sample, sample.directory
        stem = f"{sample.form}__{sid}"
        target = stage_dir / sample.form / sid
        target.mkdir(parents=True, exist_ok=True)
        document = read_json(folder / f"{sid}.labels.json")
        fields = read_json(folder / f"{sid}.fields.json")
        truth = "both" if document and fields else "kie" if fields else "parsing"
        if fields and sample.form not in descriptions:
            descriptions[sample.form] = form_descriptions(templates, sample.form)
        schema = (kie_result_schema(root, stem) or kie_schema(fields, descriptions[sample.form])) if fields else None
        document = document or {"pages": {}}
        for page, _ in sample.pages:      # kie-only samples and short label files get empty pages
            document["pages"].setdefault(str(page - 1), {"boxes": []})
        (target / f"{stem}.labels.json").write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        degradation = read_json(folder / f"{sid}_degradation.json", {}) or {}
        ops = {Path(op.get("pngPath", "")).name: op.get("ops") for op in degradation.get("operations") or []}
        blocks = ((read_json(folder / f"{sid}.data.json", {}) or {}).get("labelMeta") or {}).get("pages") or {}
        boxes = 0
        for page, png in sample.pages:
            row = manifest.get((base_form(sample.form), sid, page)) or {}
            page_boxes = document["pages"][str(page - 1)].get("boxes") or []
            boxes += len(page_boxes)
            labels.update(box.get("label") for box in page_boxes)
            info = {
                "dataset": name, "form": sample.form, "sample": sid, "page": page,
                "pages": len(sample.pages), "truth": truth, "profile": sample.profile,
                "characteristics": row.get("characteristics") or [], "exhibits": row.get("exhibits") or [],
                "degradations": row.get("degradations") or [], "warp": bool(row.get("geometryWarp")),
                "degradation_ops": ops.get(png), "skipped": bool(degradation.get("skipped")),
                "augraphy_profile": degradation.get("augraphy_profile"),
                "blocks": blocks.get(str(page - 1)),
                # Document-level truth (~28 KB): first page only, not repeated per page.
                "fields": (fields or {}).get("fields") if page == sample.pages[0][0] else None,
                "schema": schema if page == sample.pages[0][0] else None,
                "kie_boxes": kie_boxes(fields, page),
            }
            info = {key: value for key, value in info.items() if value is not None}
            link(folder / png, target / f"{stem}_page_{page:04d}.png")
            (target / f"{stem}_page_{page:04d}.attrs.json").write_text(
                json.dumps({"synthetic": info}, ensure_ascii=False), encoding="utf-8")
            filters["degradations"].update(info["degradations"])
            filters["characteristics"].update(info["characteristics"])
        entry = forms.setdefault(sample.form, {"form": sample.form, "truth": set(), "samples": 0, "pages": 0,
                                               "boxes": 0, "profiles": set()})
        entry["truth"].add(truth)
        entry["samples"] += 1
        entry["pages"] += len(sample.pages)
        entry["boxes"] += boxes
        if sample.profile:
            entry["profiles"].add(sample.profile)
            filters["profiles"].add(sample.profile)
        totals.update(documents=1, pages=len(sample.pages), boxes=boxes)
    by_form = hardness.get("byForm") or {}
    table = []
    for form, entry in sorted(forms.items()):
        truth = entry["truth"]
        score = by_form.get(base_form(form)) or {}
        # ponytail: one row per form rides in every catalog row (~90 KB for vlm-hard-v1.6, 509 forms);
        # drop profiles/scores here if the dataset list gets slow.
        table.append({**entry, "truth": truth.pop() if len(truth) == 1 else "mixed", "profiles": sorted(entry["profiles"]),
                      **{key: score[key] for key in ("content_score", "teds_s") if key in score}})
    label_profile = re.search(r"^labelProfile:\s*(\S+)", recipe, re.M)
    summary = {
        "source": "data-synthetic", "name": name, "gitSha": meta.get("gitSha"),
        "startedAt": meta.get("startedAt"), "finishedAt": meta.get("finishedAt"),
        "labelProfile": label_profile.group(1) if label_profile else None,
        "totals": dict(totals), "labels": dict(labels.most_common()),
        "hardness": {key: hardness[key] for key in ("model", "content_score", "teds_s", "bbox_f1_at_75", "table_score")
                     if key in hardness} or None,
        "filters": {"forms": sorted(forms), **{key: sorted(filters[key]) for key in ("degradations", "characteristics", "profiles")}},
        "forms": table,
    }
    return {key: value for key, value in summary.items() if value is not None}


def push(arguments: argparse.Namespace, summary: dict) -> None:
    from storage_client.api import StorageApiConnector

    api = StorageApiConnector(arguments.api_url, arguments.max_attempts, arguments.api_key)
    dataset_id = str(arguments.dataset_id)
    existing = api.get_optional(f"/v1/datasets/{dataset_id}")
    if existing is None:
        api.post("/v1/datasets", {
            "dataset_id": dataset_id, "slug": arguments.slug, "pretty_name": arguments.pretty_name or summary["name"],
            "is_synthetic": True, "task_categories": ["object-detection"], "tags": ["synthetic"],
            "annotations_creators": ["machine-generated"],
            "description": f"Synthetic {summary['name']} (data-synthetic {str(summary.get('gitSha') or '')[:7]})".strip(),
            "metadata": {"synthetic": summary}})
    else:
        api.patch(f"/v1/datasets/{dataset_id}", {"is_synthetic": True,
            "metadata": {**(existing.get("metadata") or {}), "synthetic": summary}})


def update_command(arguments: argparse.Namespace) -> list[str]:
    return [sys.executable, "-m", "dataset_hub_tools.update_dataset", "--api-url", arguments.api_url or "http://dry-run",
            "--dataset-id", str(arguments.dataset_id), "update", "--label-format", "custom",
            "--samples", str(arguments.stage_dir), "--batch-size", str(arguments.batch_size),
            "--concurrency", str(arguments.concurrency), "--annotation-shard-size", str(arguments.annotation_shard_size),
            *(["--dry-run"] if arguments.dry_run else [])]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, required=True, help="data-synthetic dataset directory (contains raw/)")
    parser.add_argument("--stage-dir", type=Path, required=True, help="Staging tree; same disk as --root, outside it")
    parser.add_argument("--templates", type=Path, help="data-synthetic scripts/lift/templates (schema.descriptions.json); "
                        "default: found above --root")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--pretty-name")
    parser.add_argument("--dataset-id", type=UUID, default=None, help="Default: new UUID")
    parser.add_argument("--api-url", default=os.environ.get("DATASET_HUB_URL"))
    parser.add_argument("--api-key", default=os.environ.get("DATASET_HUB_API_KEY"))
    parser.add_argument("--forms", action="append", help="Form to include; repeat. Default: all")
    parser.add_argument("--per-form", type=int, help="First N samples per form")
    parser.add_argument("--limit", type=int, help="Stop before exceeding this many pages")
    parser.add_argument("--dry-run", action="store_true", help="Stage and validate locally; no network")
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--annotation-shard-size", type=int, default=1000)
    parser.add_argument("--max-attempts", type=int, default=5)
    arguments = parser.parse_args()
    if not (arguments.root / "raw").is_dir():
        parser.error(f"No raw/ directory under --root: {arguments.root}")
    if not arguments.dry_run and not (arguments.api_url and arguments.api_key):
        parser.error("Set DATASET_HUB_URL and DATASET_HUB_API_KEY (or --api-url/--api-key)")
    arguments.dataset_id = arguments.dataset_id or uuid4()
    chosen = select(scan(arguments.root), arguments.forms, arguments.per_form, arguments.limit)
    if not chosen:
        parser.error("No samples selected")
    templates = arguments.templates or find_templates(arguments.root)
    if arguments.templates and not arguments.templates.is_dir():
        parser.error(f"--templates is not a directory: {arguments.templates}")
    summary = stage(arguments.root, chosen, arguments.stage_dir, templates)
    print(json.dumps({"dataset_id": str(arguments.dataset_id), "stage_dir": str(arguments.stage_dir),
                      "totals": summary["totals"], "forms": len(summary["forms"])}, ensure_ascii=False), flush=True)
    if not arguments.dry_run:
        push(arguments, summary)
    # The key travels by environment, not argv, so it does not show up in ps.
    environment = {**os.environ, "DATASET_HUB_API_KEY": arguments.api_key or ""}
    package_root = str(Path(__file__).resolve().parents[1])
    environment["PYTHONPATH"] = os.pathsep.join(filter(None, [package_root, environment.get("PYTHONPATH")]))
    subprocess.run(update_command(arguments), check=True, env=environment)


if __name__ == "__main__":
    main()
