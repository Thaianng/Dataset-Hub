"""Dataset Hub downloads -> ms-swift JSONL and config.yaml, run inside `runs/<plan-id>` in the workspace.

Hub copies this file into the run directory as `convert.py`; it needs only the standard library so it runs
under any Python there. `hub-plan.json` beside it holds the plan (sources with their split percentages,
seed, the user's ms-swift config) and `data/<dataset_id>/` holds what the Dataset Hub CLI downloaded:
`images/` under original paths and `annotations/*.json` in COCO (every annotation set on Hub is COCO).

Pages with a COCO document_id stay in the same split; otherwise each image is one unit.
All annotation samples for a page stay together. COCO `file_name` is the image's SHA-256 (CVAT exports), a relative path or a
basename (imported QA/KIE), so images are matched on all three.
"""

import hashlib
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

BOX_RESPONSE_PROMPT = ('Trả về JSON là danh sách các vùng, mỗi vùng gồm "label" và '
                       '"bbox_2d" [x1, y1, x2, y2] chuẩn hoá theo thang 0-1000.')
LAYOUT_PROMPT = "Phân tích bố cục trang tài liệu. " + BOX_RESPONSE_PROMPT
KIE_PROMPT = "Trích xuất thông tin từ tài liệu. Trả về JSON với các trường: {keys}."
SPLITS = ("train", "val", "test")


def index_images(images_dir: Path) -> dict[str, Path]:
    index: dict[str, Path] = {}
    basenames: dict[str, list[Path]] = defaultdict(list)
    for path in sorted(images_dir.rglob("*")):
        if not path.is_file():
            continue
        index[hashlib.sha256(path.read_bytes()).hexdigest()] = path
        index[path.relative_to(images_dir).as_posix()] = path
        basenames[path.name].append(path)
    # A basename only identifies an image when no other downloaded image shares it.
    for name, paths in basenames.items():
        if len(paths) == 1:
            index.setdefault(name, paths[0])
    return index


def find_image(index: dict[str, Path], file_name: str) -> Path | None:
    name = file_name.replace("\\", "/")
    while name.startswith("./"):
        name = name[2:]
    name = name.lstrip("/")
    return index.get(file_name) or index.get(name) or index.get(name.rsplit("/", 1)[-1])


def _box(annotation: dict, width: float, height: float) -> list[int] | None:
    bbox = annotation.get("bbox")
    if not (isinstance(bbox, list) and len(bbox) == 4 and width and height):
        return None
    x, y, w, h = bbox
    corners = [x / width, y / height, (x + w) / width, (y + h) / height]
    return [min(1000, max(0, round(value * 1000))) for value in corners]


def image_samples(image_path: Path, image: dict, annotations: list[dict], prompts: dict | None = None) -> list[dict]:
    """Samples for one image: one per QA pair, one KIE extraction, one layout grounding.

    `annotations` come from every annotation set of the image, each with its category name in "label";
    `prompts` may replace the layout and KIE instructions (QA samples ask the labelled question).
    """
    prompts = prompts or {}
    def sample(prompt: str, answer: str) -> dict:
        return {"messages": [{"role": "user", "content": "<image>" + prompt},
                             {"role": "assistant", "content": answer}], "images": [str(image_path)]}

    samples, fields, regions = [], {}, []
    for annotation in annotations:
        document = annotation.get("document_annotation")
        if isinstance(document, dict) and isinstance(annotation.get("text"), str):
            if document.get("kind") == "qa":
                samples.append(sample(str(document.get("key", "")), annotation["text"]))
            else:
                fields[str(document.get("key", ""))] = annotation["text"]
            continue
        box = _box(annotation, image.get("width") or 0, image.get("height") or 0)
        if box is not None:
            region = {"label": annotation["label"], "bbox_2d": box}
            if isinstance(annotation.get("text"), str):
                region["text"] = annotation["text"]
            regions.append(region)
    if fields:
        keys = ", ".join(sorted(fields))
        # replace, not format: a custom prompt may show a JSON example with braces.
        samples.append(sample((prompts.get("kie") or KIE_PROMPT).replace("{keys}", keys), json.dumps(dict(sorted(fields.items())), ensure_ascii=False)))
    if regions:
        # Reading order: top to bottom, then left to right.
        regions.sort(key=lambda region: (region["bbox_2d"][1], region["bbox_2d"][0]))
        samples.append(sample(prompts.get("layout") or LAYOUT_PROMPT, json.dumps(regions, ensure_ascii=False)))
    return samples


def source_documents(source_dir: Path, prompts: dict | None = None) -> dict[Path, list[dict]]:
    """Samples of one downloaded dataset version, grouped by image across all its annotation sets."""
    index = index_images(source_dir / "images")
    images: dict[Path, dict] = {}
    document_ids: dict[Path, str] = {}
    annotations: dict[Path, list[dict]] = defaultdict(list)
    for coco_path in sorted((source_dir / "annotations").glob("*.json")):
        coco = json.loads(coco_path.read_text(encoding="utf-8"))
        names = {category["id"]: category["name"] for category in coco.get("categories", [])}
        paths = {}
        for image in coco.get("images", []):
            path = find_image(index, str(image.get("file_name", "")))
            if path is not None:
                paths[image.get("id")] = path
                document_id = image.get("document_id")
                if isinstance(document_id, str) and document_id:
                    if path in document_ids and document_ids[path] != document_id:
                        raise ValueError(f"Conflicting document_id for image: {path}")
                    document_ids[path] = document_id
                # Keep the image entry that carries a size: only layout boxes need it.
                if path not in images or not images[path].get("width"):
                    images[path] = image
        for annotation in coco.get("annotations", []):
            path = paths.get(annotation.get("image_id"))
            if path is not None:
                annotations[path].append({**annotation, "label": names.get(annotation.get("category_id"), "object")})
    documents = {}
    for path, image in images.items():
        samples = image_samples(path, image, annotations[path], prompts)
        if samples:
            group = source_dir / ".document-groups" / hashlib.sha256(document_ids[path].encode()).hexdigest() if path in document_ids else path
            documents.setdefault(group, []).extend(samples)
    return documents


def split_documents(documents: list[Path], source: dict, seed: int) -> dict[str, list[Path]]:
    """Take `take_percent` of the documents, then split them train/val/test, reproducibly per seed."""
    ordered = sorted(documents)
    random.Random(f"{seed}:{source['dataset_id']}:{source['version']}").shuffle(ordered)
    taken = ordered[:max(1, round(len(ordered) * source["take_percent"] / 100))] if ordered else []
    val_count = round(len(taken) * source["val"] / 100)
    test_count = round(len(taken) * source["test"] / 100)
    if source["train"] == 0:
        val_count = len(taken) - test_count
    return {"val": taken[:val_count], "test": taken[val_count:val_count + test_count],
            "train": taken[val_count + test_count:]}


def build_config(user_config: dict, seed: int, has_val: bool) -> dict:
    config = dict(user_config)
    config.setdefault("seed", seed)
    config.update({"dataset": ["train.jsonl"], "output_dir": "output", "data_seed": seed, "split_dataset_ratio": 0})
    if has_val:
        config["val_dataset"] = ["val.jsonl"]
    return config


def main(run: Path) -> int:
    plan = json.loads((run / "hub-plan.json").read_text(encoding="utf-8"))
    model = plan["config"]["model"]
    if model.startswith(("/", "~/", "./", "../")):
        model_path = Path(model).expanduser().resolve()
        if not (model_path / "config.json").is_file():
            raise ValueError(f"Base model folder must contain config.json on the training server: {model_path}")
        plan = {**plan, "config": {**plan["config"], "model": str(model_path)}}
    rows: dict[str, list[dict]] = {name: [] for name in SPLITS}
    manifest = []
    for source in plan["sources"]:
        source_dir = run / "data" / source["dataset_id"]
        documents = source_documents(source_dir, plan.get("prompts"))
        splits = split_documents(list(documents), source, plan["seed"])
        manifest.append({"source": source, "splits": {name: sorted({image
            for key in splits[name] for sample in documents[key] for image in sample["images"]}) for name in SPLITS}})
        for name in SPLITS:
            for path in splits[name]:
                rows[name].extend(documents[path])
        print(f"{source['dataset_id']} {source['version']}: documents={len(documents)} "
              + " ".join(f"{name}={len(splits[name])}" for name in SPLITS), flush=True)
    for name in SPLITS:
        (run / f"{name}.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows[name]),
            encoding="utf-8")
    (run / "split-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    print("samples " + " ".join(f"{name}={len(rows[name])}" for name in SPLITS), flush=True)
    if not rows["train"]:
        print("No training samples: check the annotation sets and the train percentage", file=sys.stderr)
        return 4
    # JSON is valid YAML, and ms-swift reads config.yaml with a YAML loader.
    config = build_config(plan["config"], plan["seed"], bool(rows["val"]))
    (run / "config.yaml").write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(__file__).resolve().parent))
