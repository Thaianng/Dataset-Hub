"""Convert paired image/label directories or sample folders into canonical COCO.

Custom bbox coordinates are [left, top, right, bottom] on a 0–1000 scale.
Paired input requires an explicit page key for multi-page documents. Sample
folders map every zero-based JSON page to its one-based page image filename.
OCR/HTML content is stored verbatim in COCO's text field.
"""

import re
import json
import os
import sqlite3
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, JsonValue, model_validator

from storage_client.uploader import IMAGE_SUFFIXES
from storage_client.source_layout import CustomSource
from storage_client.document_labels import DocumentValue

Coordinate = Annotated[FiniteFloat, Field(ge=0, le=1000, strict=True)]
MAX_CONTENT_CHARACTERS = 65535


class CustomBox(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    bbox: tuple[Coordinate, Coordinate, Coordinate, Coordinate] | None = None
    label: str = Field(min_length=1, pattern=r"\S")
    content: str = Field(max_length=MAX_CONTENT_CHARACTERS)

    @model_validator(mode="after")
    def ordered_corners(self) -> "CustomBox":
        if self.bbox is None:
            return self
        left, top, right, bottom = self.bbox
        if left >= right or top >= bottom:
            raise ValueError("bbox must satisfy left < right and top < bottom")
        return self


class CustomPage(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    boxes: list[CustomBox] = Field(default_factory=list)
    fields: list[DocumentValue] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def require_page_records(cls, value: object) -> object:
        if isinstance(value, dict) and not {"boxes", "fields"}.intersection(value):
            raise ValueError("Custom page requires boxes or fields; use an empty array for an unlabeled page")
        return value


class CustomDocument(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    pages: dict[str, CustomPage] = Field(min_length=1)


class CustomSourceIndex(Mapping[str, CustomSource]):
    """Disk-backed source layout lookup used while image batches are committed."""

    def __init__(self, path: Path):
        self.path = path
        self.connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)

    def __getitem__(self, key: str) -> CustomSource:
        row = self.connection.execute(
            "SELECT value FROM custom_sources WHERE relative_path=?", (key,)
        ).fetchone()
        if row is None:
            raise KeyError(key)
        return CustomSource.model_validate_json(row[0])

    def __iter__(self) -> Iterator[str]:
        rows = self.connection.execute(
            "SELECT relative_path FROM custom_sources ORDER BY relative_path"
        )
        for row in rows:
            yield str(row[0])

    def __len__(self) -> int:
        row = self.connection.execute("SELECT count(*) FROM custom_sources").fetchone()
        if row is None:
            raise RuntimeError(f"Custom source index count failed: path={self.path}")
        return int(row[0])


@dataclass(frozen=True)
class CustomConversion:
    image_root: Path
    shards: tuple[Path, ...]
    sources: CustomSourceIndex
    image_count: int
    box_count: int
    document_count: int
    categories: tuple[str, ...]


class CustomShardWriter:
    def __init__(self, directory: Path, shard_size: int):
        if shard_size < 1:
            raise ValueError(f"Custom annotation shard size must be positive: value={shard_size}")
        self.directory = directory
        self.shard_size = shard_size
        self.images: list[JsonValue] = []
        self.annotations: list[JsonValue] = []
        self.categories: dict[str, int] = {}
        self.paths: list[Path] = []
        self.image_count = 0
        self.box_count = 0
        self.all_categories: set[str] = set()

    def add(self, image_path: Path, page: CustomPage, source: CustomSource) -> None:
        if len(self.images) == self.shard_size:
            self.flush()
        with Image.open(image_path) as image:
            width, height = image.size
            image.verify()
        image_id = len(self.images) + 1
        self.images.append({"id": image_id, "file_name": image_path.name, "width": width,
            "height": height, "custom_source": source.model_dump(mode="json", exclude={"attrs"})})
        self.image_count += 1
        for category, payload in page_annotations(page, width, height):
            category_id = self.categories.setdefault(category, len(self.categories) + 1)
            self.all_categories.add(category)
            self.annotations.append({"id": len(self.annotations) + 1, "image_id": image_id,
                "category_id": category_id, **payload})
            self.box_count += 1

    def flush(self) -> None:
        if not self.images:
            return
        path = self.directory / f"custom-{len(self.paths) + 1:06d}.coco.json"
        document = {"images": self.images, "annotations": self.annotations,
            "categories": [{"id": identifier, "name": name}
                for name, identifier in self.categories.items()]}
        path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        self.paths.append(path)
        self.images = []
        self.annotations = []
        self.categories = {}


def initialize_source_index(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=NORMAL")
    connection.execute("CREATE TABLE custom_sources(relative_path TEXT PRIMARY KEY, value TEXT NOT NULL)")
    connection.execute("CREATE TABLE image_names(name TEXT PRIMARY KEY, stem TEXT UNIQUE NOT NULL, relative_path TEXT NOT NULL, matched INTEGER NOT NULL DEFAULT 0)")
    return connection


def store_source(connection: sqlite3.Connection, source: CustomSource) -> None:
    connection.execute("INSERT INTO custom_sources(relative_path,value) VALUES(?,?)",
        (source.relative_path, source.model_dump_json()))
    changed = connection.execute("UPDATE image_names SET matched=1 WHERE relative_path=?", (source.relative_path,))
    if changed.rowcount != 1:
        raise ValueError(f"Custom source image was not indexed: relative_path={source.relative_path!r}")


def read_attrs_sidecar(image: Path) -> dict[str, JsonValue]:
    sidecar = image.with_name(f"{image.stem}.attrs.json")
    if not sidecar.is_file():
        return {}
    value = json.loads(sidecar.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Attrs sidecar must be a JSON object: {sidecar}")
    return value


def iter_files(source: Path) -> Iterator[Path]:
    for root, directories, files in os.walk(source):
        directories.sort()
        for name in sorted(files):
            yield Path(root) / name


def build_image_index(source: Path, connection: sqlite3.Connection) -> None:
    found = 0
    for path in iter_files(source):
        if path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        relative = path.relative_to(source).as_posix()
        try:
            connection.execute("INSERT INTO image_names(name,stem,relative_path) VALUES(?,?,?)",
                (path.name, Path(relative).with_suffix("").as_posix(), relative))
        except sqlite3.IntegrityError as error:
            raise ValueError(f"Ambiguous image name: {path}; use unique image filenames") from error
        found += 1
    if found == 0:
        raise ValueError(f"No supported images found: {source}")
    connection.commit()


def finish_conversion(
    image_root: Path, index_path: Path, connection: sqlite3.Connection,
    writer: CustomShardWriter, document_count: int,
) -> CustomConversion:
    unmatched = connection.execute(
        "SELECT relative_path FROM image_names WHERE matched=0 ORDER BY relative_path LIMIT 1"
    ).fetchone()
    if unmatched is not None:
        raise ValueError(f"Image has no matching Custom page: {image_root / str(unmatched[0])}")
    connection.commit()
    connection.close()
    writer.flush()
    if not writer.paths:
        raise ValueError(f"No Custom annotation pages found: {image_root}")
    return CustomConversion(image_root, tuple(writer.paths), CustomSourceIndex(index_path),
        writer.image_count, writer.box_count, document_count, tuple(sorted(writer.all_categories)))


def stream_samples_to_coco(source: Path, output: Path, shard_size: int) -> CustomConversion:
    if not source.is_dir():
        raise ValueError(f"Sample directory does not exist: {source}")
    output.mkdir(parents=True, exist_ok=True)
    index_path = output / "custom-sources.sqlite"
    connection = initialize_source_index(index_path)
    build_image_index(source, connection)
    writer = CustomShardWriter(output, shard_size)
    document_count = 0
    for path in iter_files(source):
        if not path.name.endswith(".labels.json"):
            continue
        document_count += 1
        document = CustomDocument.model_validate_json(path.read_bytes())
        stem = path.name.removesuffix(".labels.json")
        relative_label = path.relative_to(source).as_posix()
        sibling_images = {candidate.stem: candidate for candidate in path.parent.iterdir()
            if candidate.is_file() and candidate.suffix.lower() in IMAGE_SUFFIXES}
        for key in sorted(document.pages, key=int):
            if not re.fullmatch(r"0|[1-9][0-9]*", key):
                raise ValueError(f"Custom page keys must be zero-based integers: file={path}, page={key!r}")
            pattern = f"{stem}_page_{int(key) + 1:04d}"
            image = sibling_images.get(pattern)
            if image is None:
                raise ValueError(f"Missing image for Custom page: labels={path}, page={key}, expected={pattern}.*")
            source_info = CustomSource(relative_path=image.relative_to(source).as_posix(),
                sample_path=path.parent.relative_to(source).as_posix(), label_path=relative_label,
                document_id=relative_label.removesuffix(".labels.json"), page_index=int(key),
                page_count=len(document.pages), attrs=read_attrs_sidecar(image))
            store_source(connection, source_info)
            writer.add(image, document.pages[key], source_info)
        connection.commit()
    if document_count == 0:
        raise ValueError(f"No sample *.labels.json documents found: {source}")
    return finish_conversion(source, index_path, connection, writer, document_count)


def stream_custom_to_coco(
    images: Path, labels: Path, page: str | None, output: Path, shard_size: int,
) -> CustomConversion:
    if not images.is_dir() or not labels.is_dir():
        raise ValueError(f"Custom input requires two directories: images={images}, labels={labels}")
    output.mkdir(parents=True, exist_ok=True)
    index_path = output / "custom-sources.sqlite"
    connection = initialize_source_index(index_path)
    build_image_index(images, connection)
    writer = CustomShardWriter(output, shard_size)
    document_count = 0
    for path in iter_files(labels):
        if path.suffix.lower() != ".json":
            continue
        relative_label = path.relative_to(labels).as_posix()
        key = relative_label.removesuffix(".labels.json") if relative_label.endswith(".labels.json") else relative_label.removesuffix(".json")
        image_row = connection.execute(
            "SELECT relative_path FROM image_names WHERE stem=?", (key,)
        ).fetchone()
        if image_row is None:
            raise ValueError(f"Label must match exactly one image by relative stem: labels={path}, stem={key}")
        relative_image = str(image_row[0])
        document_count += 1
        document = CustomDocument.model_validate_json(path.read_bytes())
        if page is None and len(document.pages) != 1:
            raise ValueError(f"Multiple pages in {path}: {list(document.pages)}; supply --custom-page explicitly")
        selected = page if page is not None else next(iter(document.pages))
        selected_page = document.pages.get(selected)
        if selected_page is None:
            raise ValueError(f"Page {selected!r} missing in {path}; available pages={list(document.pages)}")
        if not re.fullmatch(r"0|[1-9][0-9]*", selected):
            raise ValueError(f"Custom page keys must be zero-based integers: file={path}, page={selected!r}")
        image = images / relative_image
        source_info = CustomSource(relative_path=relative_image,
            sample_path=image.parent.relative_to(images).as_posix(), label_path=relative_label,
            document_id=key, page_index=int(selected), page_count=len(document.pages))
        store_source(connection, source_info)
        writer.add(image, selected_page, source_info)
        if document_count % 1000 == 0:
            connection.commit()
    return finish_conversion(images, index_path, connection, writer, document_count)


def custom_to_coco(images: Path, labels: Path, page: str | None) -> dict[str, JsonValue]:
    """Validate the entire input before upload, matching relative stems exactly."""
    if not images.is_dir() or not labels.is_dir():
        raise ValueError(f"Custom input requires two directories: images={images}, labels={labels}")
    image_paths: dict[str, Path] = {}
    names: set[str] = set()
    for path in sorted(images.rglob("*")):
        if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
            key = path.relative_to(images).with_suffix("").as_posix()
            if key in image_paths or path.name in names:
                raise ValueError(f"Ambiguous image name: {path}; use unique image filenames")
            image_paths[key] = path
            names.add(path.name)
    if not image_paths:
        raise ValueError(f"No supported images found: {images}")
    files = sorted(labels.rglob("*.json"))
    if not files:
        raise ValueError(f"No Custom JSON labels found: {labels}")
    entries: list[tuple[Path, CustomPage, CustomSource]] = []
    matched: set[str] = set()
    for path in files:
        relative = path.relative_to(labels).as_posix()
        key = relative.removesuffix(".labels.json") if relative.endswith(".labels.json") else relative.removesuffix(".json")
        image_path = image_paths.get(key)
        if image_path is None or key in matched:
            raise ValueError(f"Label must match exactly one image by relative stem: labels={path}, stem={key}")
        document = CustomDocument.model_validate_json(path.read_bytes())
        if page is None and len(document.pages) != 1:
            raise ValueError(f"Multiple pages in {path}: {list(document.pages)}; supply --custom-page explicitly for the matching image")
        selected = page if page is not None else next(iter(document.pages))
        if selected not in document.pages:
            raise ValueError(f"Page {selected!r} missing in {path}; available pages={list(document.pages)}")
        matched.add(key)
        if not re.fullmatch(r"0|[1-9][0-9]*", selected):
            raise ValueError(f"Custom page keys must be zero-based integers: file={path}, page={selected!r}")
        entries.append((image_path, document.pages[selected], CustomSource(
            relative_path=image_path.relative_to(images).as_posix(),
            sample_path=image_path.parent.relative_to(images).as_posix(), label_path=relative,
            document_id=key, page_index=int(selected), page_count=len(document.pages),
        )))
    return pages_to_coco(entries)


def samples_to_coco(source: Path) -> dict[str, JsonValue]:
    """Match zero-based JSON pages to one-based <document>_page_NNNN images.

    Every image under the sample root must belong to exactly one document page.
    Input PDFs must already be rendered to page images, as in the sample layout.
    """
    if not source.is_dir():
        raise ValueError(f"Sample directory does not exist: {source}")
    paths = sorted(path for path in source.rglob("*") if path.is_file())
    documents = [path for path in paths if path.name.endswith(".labels.json")]
    if not documents:
        raise ValueError(f"No sample *.labels.json documents found: {source}")
    images = {path for path in paths if path.suffix.lower() in IMAGE_SUFFIXES}
    names: set[str] = set()
    for image in sorted(images):
        if image.name in names:
            raise ValueError(f"Ambiguous image name: {image}; use unique sample-prefixed filenames")
        names.add(image.name)
    pdfs = [path for path in paths if path.suffix.lower() == ".pdf"]
    if pdfs:
        raise ValueError(f"Custom samples require rendered page images, not raw PDF files: {pdfs[0]}")
    images_by_directory: dict[Path, list[Path]] = {}
    for image in sorted(images):
        images_by_directory.setdefault(image.parent, []).append(image)
    matched: set[Path] = set()
    entries: list[tuple[Path, CustomPage, CustomSource]] = []
    for path in documents:
        document = CustomDocument.model_validate_json(path.read_bytes())
        stem = path.name.removesuffix(".labels.json")
        pattern = re.compile(re.escape(stem) + r"_page_([0-9]+)")
        numbered: dict[int, Path] = {}
        for image in images_by_directory.get(path.parent, []):
            match = pattern.fullmatch(image.stem)
            if match is None:
                continue
            number = int(match.group(1))
            if number < 1 or number in numbered:
                raise ValueError(f"Invalid or duplicate page image number: {image}")
            numbered[number] = image
        for key in document.pages:
            if not re.fullmatch(r"0|[1-9][0-9]*", key):
                raise ValueError(f"Custom page keys must be zero-based integers: file={path}, page={key!r}")
        for key in sorted(document.pages, key=int):
            image = numbered.get(int(key) + 1)
            if image is None:
                raise ValueError(f"Missing image for Custom page: labels={path}, page={key}, expected={stem}_page_{int(key)+1:04d}.*")
            if image in matched:
                raise ValueError(f"Image belongs to multiple label pages: {image}")
            matched.add(image)
            relative_label = path.relative_to(source).as_posix()
            entries.append((image, document.pages[key], CustomSource(
                relative_path=image.relative_to(source).as_posix(),
                sample_path=path.parent.relative_to(source).as_posix(), label_path=relative_label,
                document_id=relative_label.removesuffix(".labels.json"),
                page_index=int(key), page_count=len(document.pages),
            )))
    unmatched = images - matched
    if unmatched:
        raise ValueError(f"Image has no matching Custom page: {sorted(unmatched)[0]}")
    return pages_to_coco(entries)


def pages_to_coco(entries: list[tuple[Path, CustomPage, CustomSource]]) -> dict[str, JsonValue]:
    """Convert validated page bindings using each image's actual dimensions."""
    coco_images: list[JsonValue] = []
    annotations: list[JsonValue] = []
    categories: dict[str, int] = {}
    for image_path, page, source in entries:
        with Image.open(image_path) as image:
            width, height = image.size
            image.verify()
        image_id = len(coco_images) + 1
        coco_images.append({"id": image_id, "file_name": image_path.name, "width": width, "height": height,
            "custom_source": source.model_dump(mode="json", exclude={"attrs"})})
        for category, payload in page_annotations(page, width, height):
            category_id = categories.setdefault(category, len(categories) + 1)
            annotations.append({"id": len(annotations) + 1, "image_id": image_id,
                "category_id": category_id, **payload})
    return {"images": coco_images, "annotations": annotations,
        "categories": [{"id": identifier, "name": name} for name, identifier in categories.items()]}


def page_annotations(page: CustomPage, width: int, height: int) -> list[tuple[str, dict[str, JsonValue]]]:
    """Keep spatial boxes and non-spatial key/value or question/answer records distinct."""
    result: list[tuple[str, dict[str, JsonValue]]] = []
    fields = list(page.fields)
    for box in page.boxes:
        if box.bbox is None:
            fields.append(DocumentValue(kind="kie", key=box.label, value=box.content))
        else:
            left, top, right, bottom = box.bbox
            bbox = [left * width / 1000, top * height / 1000,
                (right - left) * width / 1000, (bottom - top) * height / 1000]
            result.append((box.label, {"bbox": bbox, "area": bbox[2] * bbox[3], "iscrowd": 0, "text": box.content}))
    for field in fields:
        result.append((field.kind.upper(), {"text": field.value,
            "document_annotation": {"kind": field.kind, "key": field.key}}))
    return result
