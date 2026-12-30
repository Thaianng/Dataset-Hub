"""Download a few random images of a dataset together with exactly their labels."""

import json
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from uuid import UUID

from PIL import Image

from storage_client.api import StorageApiConnector, StorageApiError
from storage_client.dataset_downloader import _download_tasks, _safe_destination
from storage_client.image_paths import canonical_image_path
from storage_client.image_rotation import rotated_file

# The server opens every label file the images of one request use; some hold tens of MB.
LABEL_BATCH = 10
IMAGE_KEYS = ("file_name", "filename", "image", "images", "image_path", "img_path", "path", "assets", "target_image")
Json = dict[str, object]


@dataclass(frozen=True)
class SampleSummary:
    dataset_id: UUID
    dataset_version: str | None
    seed: int
    n_images: int
    n_unlabeled_images: int
    labels: dict[str, int]
    partial_documents: int
    output: Path


@dataclass(frozen=True)
class LabelEntry:
    digest: str
    annotation_set_id: str
    label: Json
    definitions: Json
    # The orientation (EXIF code) the image was shown with when these labels were drawn.
    orientation: int = 1


def _label_entries(connector: StorageApiConnector, dataset_id: UUID, version: str | None,
                   images: list[Json]) -> Iterator[tuple[str, str, LabelEntry]]:
    """(task, format, entry) for every label row; images sharing label files are read together."""
    ordered = sorted((image for image in images if image["annotation_set_ids"]), key=lambda image: sorted(image["annotation_set_ids"]))
    for start in range(0, len(ordered), LABEL_BATCH):
        page = connector.post(f"/v1/datasets/{dataset_id}/samples/labels",
            {"hashes": [image["content_sha256"] for image in ordered[start:start + LABEL_BATCH]], "version": version})
        for item in page["items"]:
            for row in item["labels"]:
                label = row["label"] if isinstance(row["label"], dict) else {"label": row["label"]}
                yield row["task"], row["annotation_format"], LabelEntry(item["content_sha256"], row["annotation_set_id"],
                    label, row["attribute_definitions"] or {}, row["image_orientation"])


def shown_orientations(images: list[Json], entries: list[LabelEntry]) -> dict[str, int]:
    """How to turn each stored image so its boxes fit.

    An image turned after its labels were saved keeps the orientation of those labels; the dataset's
    current correction applies to images without boxes.
    """
    result = {image["content_sha256"]: image["orientation"] for image in images}
    drawn: dict[str, int] = {}
    for entry in entries:
        if not any(item.get("bbox") or item.get("segmentation") for item in entry.label.get("annotations", [])):
            continue
        if drawn.setdefault(entry.digest, entry.orientation) != entry.orientation:
            raise RuntimeError(f"Label sets of one image were drawn at different orientations; sample with another --seed: "
                f"image={entry.digest}, orientations={sorted((drawn[entry.digest], entry.orientation))}")
    return result | drawn


def coco_document(entries: list[LabelEntry], files: dict[str, str],
                  sizes: dict[str, tuple[int, int]]) -> tuple[Json, int]:
    """One COCO file for the sampled images, whichever stored label files they came from.

    Every stored file numbers its images and categories itself, so images are matched by content and
    categories by name. ``sizes`` holds the images whose pixels were turned. The second value counts document answers that also cover pages outside the sample.
    """
    images: dict[str, Json] = {}
    source_images: dict[tuple[str, object], str] = {}
    for entry in entries:
        source_images[entry.annotation_set_id, entry.label["image"]["id"]] = entry.digest
        size = dict(zip(("width", "height"), sizes.get(entry.digest, ())))
        images.setdefault(entry.digest, {**entry.label["image"], **size, "id": len(images) + 1, "file_name": files[entry.digest]})
    categories: dict[str, Json] = {}
    annotations: list[Json] = []
    documents: set[tuple[str, object]] = set()
    partial = 0
    for entry in entries:
        for source in entry.label["annotations"]:
            annotation = {key: value for key, value in source.items() if key != "category_name"}
            annotation["image_id"] = images[entry.digest]["id"]
            scope = source.get("document_scope")
            if isinstance(scope, dict):
                # The server repeats a document answer for each of its pages.
                if (entry.annotation_set_id, source["id"]) in documents:
                    continue
                documents.add((entry.annotation_set_id, source["id"]))
                pages = [images[digest]["id"] for page in scope["image_ids"]
                         if (digest := source_images.get((entry.annotation_set_id, page))) is not None]
                partial += len(pages) < len(scope["image_ids"])
                annotation |= {"image_id": pages[0], "document_scope": {**scope, "image_ids": pages}}
            name = source.get("category_name")
            if isinstance(name, str):
                category = categories.setdefault(name, {"id": len(categories) + 1, "name": name})
                if entry.definitions.get(name):
                    category["attributes"] = entry.definitions[name]
                annotation["category_id"] = category["id"]
            annotations.append({**annotation, "id": len(annotations) + 1})
    return {"images": list(images.values()), "categories": list(categories.values()), "annotations": annotations}, partial


def label_records(entries: list[LabelEntry], names: dict[str, str]) -> list[Json]:
    """Rows of the other formats, pointing at the downloaded files instead of the names used at upload."""
    records: list[Json] = []
    seen: set[tuple[str, str]] = set()
    for entry in entries:
        record = dict(entry.label)
        for key in IMAGE_KEYS:
            value = record.get(key)
            if isinstance(value, str):
                record[key] = names.get(value, value)
            elif isinstance(value, list):
                record[key] = [names.get(item, item) if isinstance(item, str) else item for item in value]
                # The server repeats a record for each image it uses.
                identity = (entry.annotation_set_id, json.dumps(entry.label, sort_keys=True))
                if len(value) > 1 and identity in seen:
                    break
                seen.add(identity)
        else:
            records.append(record)
    return records


def _uploaded_names(images: list[Json], files: dict[str, str]) -> dict[str, str]:
    """Names labels may use for an image; a name shared by two sampled images is left out."""
    names: dict[str, set[str]] = {}
    for image in images:
        path, name = image["original_path"], image["original_name"]
        for value in {path, name, PurePosixPath(name).name} - {None}:
            names.setdefault(value, set()).add(files[image["content_sha256"]])
    return {name: next(iter(paths)) for name, paths in names.items() if len(paths) == 1}


def download_samples(dataset_id: UUID, output_dir: Path, api_url: str, api_key: str, count: int, seed: int,
                     dataset_version: str | None = None, labeled_only: bool = True,
                     concurrency: int = 16, max_attempts: int = 5) -> SampleSummary:
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError(f"Output directory is not empty, choose another one so samples do not mix: {output_dir}")
    connector = StorageApiConnector(api_url, max_attempts, api_key)
    try:
        images = connector.post(f"/v1/datasets/{dataset_id}/samples",
            {"count": count, "seed": seed, "version": dataset_version, "labeled_only": labeled_only})["items"]
    except StorageApiError as error:
        if error.status in {404, 405} and '"Not Found"' in str(error):
            raise RuntimeError("This Dataset Hub server does not support sample downloads yet; ask for a server update") from error
        raise
    if not images:
        raise RuntimeError(f"No {'labeled ' if labeled_only else ''}images to sample: dataset_id={dataset_id}, version={dataset_version}")
    files = {image["content_sha256"]: canonical_image_path(image["content_sha256"], image["mime"]) for image in images}
    _download_tasks(((image["url"], _safe_destination(output_dir, files[image["content_sha256"]]), image["content_sha256"], 1)
                     for image in images), concurrency, max_attempts)
    # In sample order, so the same seed writes the same files.
    position = {image["content_sha256"]: index for index, image in enumerate(images)}
    rows = sorted(_label_entries(connector, dataset_id, dataset_version, images),
        key=lambda row: (position[row[2].digest], row[0], row[2].annotation_set_id))
    orientations = shown_orientations(images, [entry for _, _, entry in rows])
    sizes: dict[str, tuple[int, int]] = {}
    for digest, orientation in orientations.items():
        if orientation != 1:
            path = output_dir / files[digest]
            rotated = path.with_name(f".{path.name}.part")
            rotated.write_bytes(rotated_file(path.read_bytes(), orientation))
            os.replace(rotated, path)
            with Image.open(path) as shown:
                sizes[digest] = shown.size

    tasks: dict[tuple[str, bool], list[LabelEntry]] = {}
    for task, label_format, entry in rows:
        tasks.setdefault((task, label_format == "coco"), []).append(entry)
    counts: dict[str, int] = {}
    labeled: set[str] = set()
    partial = 0
    for (task, coco), entries in tasks.items():
        folder = output_dir / "annotations" / task
        folder.mkdir(parents=True, exist_ok=True)
        if coco:
            document, cut = coco_document(entries, files, sizes)
            partial += cut
            labeled |= {entry.digest for entry in entries if entry.label["annotations"]}
            counts[task] = counts.get(task, 0) + len(document["annotations"])
            (folder / "labels.json").write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            records = label_records(entries, _uploaded_names(images, files))
            labeled |= {entry.digest for entry in entries}
            counts[task] = counts.get(task, 0) + len(records)
            (folder / "labels.jsonl").write_text("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records), encoding="utf-8")
    (output_dir / "manifest.json").write_text(json.dumps({
        "dataset_id": str(dataset_id), "dataset_version": dataset_version, "seed": seed,
        "images": [{"file": files[image["content_sha256"]], "original_name": image["original_name"],
            "original_path": image["original_path"], "content_sha256": image["content_sha256"],
            "orientation": orientations[image["content_sha256"]], "labeled": image["content_sha256"] in labeled} for image in images],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return SampleSummary(dataset_id=dataset_id, dataset_version=dataset_version, seed=seed, n_images=len(images),
        n_unlabeled_images=len(images) - len(labeled), labels=counts, partial_documents=partial, output=output_dir)
