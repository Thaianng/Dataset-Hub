# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=1.9,<2", "httpx>=0.27", "pillow>=10.1"]
# ///
"""Read-only MCP server that lets Claude inspect Dataset Hub images and their labels.

Configuration (same variables as the Dataset Hub CLI):
    DATASET_HUB_URL       e.g. https://datahub.vts-ai.space
    DATASET_HUB_API_KEY   personal key from Profile -> API key (dh_...)

Every tool only reads. Nothing here changes labels, jobs or datasets.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP, Image
from PIL import Image as PILImage
from PIL import ImageDraw, ImageFont, ImageOps

# Same meaning as storage_api/image_orientation.py: the transposition applied after the image's own EXIF
# orientation so that it matches the frame its labels were drawn in.
TRANSPOSE = {
    2: PILImage.Transpose.FLIP_LEFT_RIGHT, 3: PILImage.Transpose.ROTATE_180,
    4: PILImage.Transpose.FLIP_TOP_BOTTOM, 5: PILImage.Transpose.TRANSPOSE,
    6: PILImage.Transpose.ROTATE_270, 7: PILImage.Transpose.TRANSVERSE, 8: PILImage.Transpose.ROTATE_90,
}
# Claude reads images best up to about 1568 px on the long side; larger only costs tokens.
MAX_SIDE = 1568
MAX_TEXT = 30_000
# httpx logs every request URL at INFO; presigned image URLs carry signatures, keep them out of logs.
logging.getLogger("httpx").setLevel(logging.WARNING)
PALETTE = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#42d4f4", "#f032e6", "#9a6324",
           "#800000", "#469990", "#000075", "#bfef45"]

mcp = FastMCP("dataset-hub", instructions=(
    "Read-only access to Dataset Hub images and labels for label review. Typical flow: find_datasets -> "
    "list_images or search_labels -> get_labels + view_image for each image. view_image draws numbered boxes "
    "that match the numbers in get_labels; use crop_annotation to zoom into one box when text must be read. "
    "Report findings to the user; fixes are made by people in CVAT through the edit links."))


def hub() -> httpx.Client:
    url = os.environ.get("DATASET_HUB_URL", "").rstrip("/")
    key = os.environ.get("DATASET_HUB_API_KEY", "")
    if not url or not key:
        raise RuntimeError("Set DATASET_HUB_URL and DATASET_HUB_API_KEY in the MCP server environment")
    return httpx.Client(base_url=url, headers={"X-API-Key": key}, timeout=httpx.Timeout(60, connect=10))


def call(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    with hub() as client:
        response = client.request(method, path, json=body)
    if response.status_code >= 400:
        detail = response.text[:800]
        try:
            detail = json.dumps(response.json().get("detail", detail), ensure_ascii=False)[:800]
        except (ValueError, AttributeError):
            pass
        raise RuntimeError(f"Dataset Hub {method} {path} -> {response.status_code}: {detail}")
    return response.json()


def text(value: Any) -> str:
    rendered = json.dumps(value, ensure_ascii=False, indent=1, default=str)
    return rendered if len(rendered) <= MAX_TEXT else rendered[:MAX_TEXT] + "\n... (truncated)"


def pick(row: dict[str, Any], keys: list[str]) -> dict[str, Any]:
    return {key: row[key] for key in keys if key in row and row[key] not in (None, [], {})}


@mcp.tool()
def find_datasets(query: str | None = None, limit: int = 20) -> str:
    """Find datasets by name. Returns dataset_id values needed by the other tools."""
    body: dict[str, Any] = {"limit": max(1, min(limit, 100))}
    if query:
        body["query"] = query
    page = call("POST", "/v1/datasets/search", body)
    items = page.get("items", page) if isinstance(page, dict) else page
    keys = ["dataset_id", "slug", "name", "description", "status", "task_categories", "n_images",
            "image_count", "readiness", "updated_at"]
    return text([pick(row, keys) for row in items])


@mcp.tool()
def list_images(dataset_id: str, query: str = "", limit: int = 50, cursor: str | None = None) -> str:
    """List images in a dataset, optionally filtered by file-name text. Pass next_cursor to page."""
    body: dict[str, Any] = {"dataset_id": dataset_id, "query": query, "limit": max(1, min(limit, 200))}
    if cursor:
        body["cursor"] = cursor
    page = call("POST", "/v1/assets/search", body)
    return text({"items": [pick(row, ["content_sha256", "original_name", "original_path", "width", "height", "kind"])
                           for row in page["items"]], "next_cursor": page.get("next_cursor")})


@mcp.tool()
def search_labels(dataset_id: str, category: str = "", text_contains: str = "", limit: int = 50,
                  version: str | None = None, cursor: str | None = None, index_key: str | None = None) -> str:
    """Find images whose labels have a category and/or contain text (at least 3 characters).

    Searches the working copy unless version is given. For the next page pass both next_cursor and
    index_key from the previous result. state='building' means Hub is still indexing; retry later.
    """
    page = call("POST", f"/v1/datasets/{dataset_id}/labels/search", {
        "version": version, "category": category, "text": text_contains, "limit": max(1, min(limit, 100)),
        "cursor": cursor, "index_key": index_key})
    return text({"state": page["state"], "error": page.get("error"), "index_key": page["index_key"],
                 "next_cursor": page.get("next_cursor"),
                 "items": [pick(row, ["content_sha256", "original_name", "width", "height"]) for row in page["items"]]})


def image_labels(dataset_id: str, content_sha256: str, version: str | None) -> dict[str, Any]:
    return call("POST", f"/v1/datasets/{dataset_id}/workspace/images/{content_sha256}",
                {"version": version, "revision": None, "history_cursor": None})


def numbered(workspace: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten every annotation of every label set, numbered from 1 in drawing order."""
    rows: list[dict[str, Any]] = []
    for label_set in workspace["labels"]:
        label = label_set.get("label")
        annotations = label.get("annotations") if isinstance(label, dict) else None
        if not isinstance(annotations, list):
            rows.append({"n": None, "task": label_set["task"], "format": label_set["annotation_format"], "raw": label})
            continue
        for annotation in annotations:
            if not isinstance(annotation, dict):
                continue
            rows.append({"n": len([row for row in rows if row["n"] is not None]) + 1, "task": label_set["task"],
                         "orientation": label_set.get("image_orientation", 1), "annotation": annotation})
    return rows


@mcp.tool()
def get_labels(dataset_id: str, content_sha256: str, version: str | None = None) -> str:
    """Return the labels of one image, numbered the same way view_image draws them.

    Includes who saved each label revision, its review status and CVAT links to fix it.
    Pass version to read a frozen version instead of the working copy.
    """
    workspace = image_labels(dataset_id, content_sha256, version)
    url = os.environ.get("DATASET_HUB_URL", "").rstrip("/")
    entries = []
    for row in numbered(workspace):
        if row["n"] is None:
            entries.append({"task": row["task"], "format": row["format"], "label": row["raw"]})
            continue
        annotation = row["annotation"]
        entries.append({"n": row["n"], "task": row["task"],
                        "category": annotation.get("category_name", annotation.get("category_id")),
                        **pick(annotation, ["bbox", "attributes", "text", "transcription", "iscrowd"]),
                        "has_polygon": bool(annotation.get("segmentation"))})
    return text({
        "revisions": [pick(row, ["annotation_set_id", "task", "source_system", "created_by", "created_at",
                                 "review_status", "annotation_format", "image_orientation"]) for row in workspace["labels"]],
        "annotations": entries,
        "cvat_links": [{**pick(target, ["task", "task_id", "job_id", "frame"]), "url": url + target["url"]}
                       for target in workspace.get("edit_targets", [])],
    })


def fetch_image(content_sha256: str) -> tuple[PILImage.Image, str]:
    """The image upright per its own EXIF, at full-resolution pixel size, and where it came from."""
    meta = call("GET", f"/v1/images/{content_sha256}")
    try:
        with httpx.Client(timeout=httpx.Timeout(120, connect=10), follow_redirects=True) as client:
            response = client.get(meta["url"])
        response.raise_for_status()
        if hashlib.sha256(response.content).hexdigest() != content_sha256:
            raise RuntimeError(f"Downloaded bytes do not match content_sha256={content_sha256}")
        image = PILImage.open(io.BytesIO(response.content))
        image.load()
        return ImageOps.exif_transpose(image), "original"
    except httpx.HTTPError:
        pass
    # The presigned object URL may not be reachable from this machine; the thumbnail always goes through Hub.
    with hub() as client:
        response = client.get(f"/v1/images/{content_sha256}/thumbnail")
    if response.status_code >= 400:
        raise RuntimeError(f"Cannot download image {content_sha256}: {response.status_code}")
    image = PILImage.open(io.BytesIO(response.content))
    image.load()  # Hub thumbnails are already EXIF-upright.
    # Scale up so label coordinates, which are in full-resolution pixels, still line up.
    factor = max(meta["width"], meta["height"]) / max(image.size)
    image = image.resize((round(image.width * factor), round(image.height * factor)))
    return image, "LOW-RES THUMBNAIL (original not reachable); do not judge small text from it"


def polygons(annotation: dict[str, Any]) -> list[list[tuple[float, float]]]:
    segmentation = annotation.get("segmentation")
    if not isinstance(segmentation, list):
        return []
    shapes = []
    for flat in segmentation:
        if isinstance(flat, list) and len(flat) >= 6 and all(isinstance(value, (int, float)) for value in flat):
            shapes.append([(flat[i], flat[i + 1]) for i in range(0, len(flat) - 1, 2)])
    return shapes


def bbox(annotation: dict[str, Any]) -> tuple[float, float, float, float] | None:
    box = annotation.get("bbox")
    if isinstance(box, list) and len(box) == 4 and all(isinstance(value, (int, float)) for value in box):
        return box[0], box[1], box[0] + box[2], box[1] + box[3]
    points = [point for shape in polygons(annotation) for point in shape]
    if points:
        return min(x for x, _ in points), min(y for _, y in points), max(x for x, _ in points), max(y for _, y in points)
    return None


def colour(name: Any) -> str:
    return PALETTE[int(hashlib.md5(str(name).encode()).hexdigest(), 16) % len(PALETTE)]


def encode(image: PILImage.Image, max_side: int) -> Image:
    image = image.convert("RGB")
    scale = max_side / max(image.size)
    if scale < 1:
        image = image.resize((round(image.width * scale), round(image.height * scale)), PILImage.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=88)
    return Image(data=buffer.getvalue(), format="jpeg")


@mcp.tool(structured_output=False)
def view_image(dataset_id: str, content_sha256: str, version: str | None = None, draw_labels: bool = True,
               crop_annotation: int | None = None, max_side: int = MAX_SIDE) -> list[Any]:
    """Show an image the way annotators saw it, with numbered label boxes drawn on top.

    Numbers match get_labels. crop_annotation=n zooms into annotation n (with some margin) so small
    text can be read; the crop is drawn without overlays. Rotation and mirroring are corrected the
    same way Hub and CVAT show the image.
    """
    workspace = image_labels(dataset_id, content_sha256, version)
    rows = [row for row in numbered(workspace) if row["n"] is not None]
    orientations = {row.get("image_orientation", 1) for row in workspace["labels"]} or {1}
    if len(orientations) > 1:
        raise RuntimeError(f"Label revisions disagree on image orientation: {sorted(orientations)}")
    image, source = fetch_image(content_sha256)
    orientation = orientations.pop()
    if orientation in TRANSPOSE:
        image = image.transpose(TRANSPOSE[orientation])
    note = f"{source}, {image.width}x{image.height} px, orientation {orientation}, {len(rows)} annotations"

    if crop_annotation is not None:
        match = next((row for row in rows if row["n"] == crop_annotation), None)
        if match is None or (box := bbox(match["annotation"])) is None:
            raise RuntimeError(f"Annotation {crop_annotation} has no box; valid numbers are 1..{len(rows)}")
        x0, y0, x1, y1 = box
        margin = max(12.0, 0.15 * max(x1 - x0, y1 - y0))
        region = (max(0, int(x0 - margin)), max(0, int(y0 - margin)),
                  min(image.width, int(x1 + margin)), min(image.height, int(y1 + margin)))
        crop = image.crop(region)
        if max(crop.size) < 800:
            factor = 800 / max(crop.size)
            crop = crop.resize((round(crop.width * factor), round(crop.height * factor)), PILImage.Resampling.LANCZOS)
        annotation = match["annotation"]
        legend = {"n": crop_annotation, "category": annotation.get("category_name"), "box_in_crop": [
            round(x0 - region[0]), round(y0 - region[1]), round(x1 - region[0]), round(y1 - region[1])],
            **pick(annotation, ["attributes", "text", "transcription"])}
        return [encode(crop, max_side), f"{note}. Crop of annotation {crop_annotation}:\n{text(legend)}"]

    if draw_labels and rows:
        image = image.convert("RGB")
        overlay = PILImage.new("RGBA", image.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        width = max(2, round(max(image.size) / 500))
        font = ImageFont.load_default(size=max(14, round(max(image.size) / 70)))
        for row in rows:
            annotation = row["annotation"]
            tint = colour(annotation.get("category_name", annotation.get("category_id")))
            shapes = polygons(annotation)
            for shape in shapes:
                draw.polygon(shape, outline=tint, width=width)
            box = bbox(annotation)
            if box is None:
                continue
            if not shapes:
                draw.rectangle(box, outline=tint, width=width)
            tag = str(row["n"])
            left, top, right, bottom = draw.textbbox((box[0], box[1]), tag, font=font)
            lift = bottom - top + 4
            anchor = (box[0], box[1] - lift if box[1] - lift >= 0 else box[1])
            left, top, right, bottom = draw.textbbox(anchor, tag, font=font)
            draw.rectangle((left - 2, top - 2, right + 2, bottom + 2), fill=tint)
            draw.text(anchor, tag, fill="white", font=font)
        image = PILImage.alpha_composite(image.convert("RGBA"), overlay)
    legend = [{"n": row["n"], "category": row["annotation"].get("category_name"),
               **pick(row["annotation"], ["attributes", "text", "transcription"])} for row in rows]
    return [encode(image, max_side), f"{note}. Legend:\n{text(legend)}"]


@mcp.prompt()
def review_image_labels(dataset_id: str, content_sha256: str) -> str:
    """Checklist for reviewing the labels of one image."""
    return f"""Review the labels of image {content_sha256} in dataset {dataset_id}.

1. Call get_labels, then view_image to see the numbered boxes.
2. For each annotation check: right category; box tight around the object (not cut off, not loose);
   any text attribute matches the image character for character (diacritics, digits, spacing).
   Use view_image with crop_annotation=n whenever text is small.
3. Look for objects that should have a label but have none, and for duplicate boxes.
4. Reply with a table: n | category | verdict (ok / wrong category / bad box / wrong text / duplicate) | detail.
   Then list missing objects, then the CVAT link to fix them. Say "uncertain" rather than guessing."""


if __name__ == "__main__":
    mcp.run()
