"""Convert paired image/label directories or sample folders into canonical COCO.

Custom bbox coordinates are [left, top, right, bottom] on a 0–1000 scale.
Paired input requires an explicit page key for multi-page documents. Sample
folders map every zero-based JSON page to its one-based page image filename.
OCR/HTML content is stored verbatim in COCO's text field.
"""

import re
from pathlib import Path
from typing import Annotated

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, JsonValue, model_validator

from storage_client.uploader import IMAGE_SUFFIXES
from storage_client.source_layout import CustomSource

Coordinate = Annotated[FiniteFloat, Field(ge=0, le=1000, strict=True)]


class CustomBox(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    bbox: tuple[Coordinate, Coordinate, Coordinate, Coordinate]
    label: str = Field(min_length=1, pattern=r"\S")
    content: str = Field(max_length=4096)

    @model_validator(mode="after")
    def ordered_corners(self) -> "CustomBox":
        left, top, right, bottom = self.bbox
        if left >= right or top >= bottom:
            raise ValueError("bbox must satisfy left < right and top < bottom")
        return self


class CustomPage(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    boxes: list[CustomBox]


class CustomDocument(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    pages: dict[str, CustomPage] = Field(min_length=1)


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
            "custom_source": source.model_dump(mode="json")})
        for box in page.boxes:
            if box.label not in categories:
                categories[box.label] = len(categories) + 1
            left, top, right, bottom = box.bbox
            bbox = [left * width / 1000, top * height / 1000, (right - left) * width / 1000, (bottom - top) * height / 1000]
            annotations.append({"id": len(annotations) + 1, "image_id": image_id,
                "category_id": categories[box.label], "bbox": bbox, "area": bbox[2] * bbox[3],
                "iscrowd": 0, "text": box.content})
    return {"images": coco_images, "annotations": annotations,
        "categories": [{"id": identifier, "name": name} for name, identifier in categories.items()]}
