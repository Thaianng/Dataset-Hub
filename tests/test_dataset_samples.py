"""Labels of a sampled dataset: merged COCO, renamed JSONL records and image orientation."""
import io

import pytest
from PIL import Image

from storage_client.dataset_sampler import LabelEntry, coco_document, label_records, shown_orientations
from storage_client.image_rotation import DrawnLabels, matching_orientation, rotated_file

A, B, C = "a" * 64, "b" * 64, "c" * 64
FILES = {A: "images/a.png", B: "images/b.png", C: "images/c.png"}


def entry(digest, set_id, image_id, annotations, orientation=1, definitions=None):
    image = {"id": image_id, "file_name": f"old-{digest[0]}.png", "width": 40, "height": 30}
    return LabelEntry(digest, set_id, {"image": image, "annotations": annotations}, definitions or {}, orientation)


def box(number, image_id, category_id, name, **fields):
    return {"id": number, "image_id": image_id, "category_id": category_id, "category_name": name, "bbox": [1, 2, 3, 4], **fields}


def test_coco_files_that_reuse_the_same_ids_are_merged():
    # Both files call their image 1 and their category 1, but mean different things.
    quality = [{"name": "quality"}]
    document, partial = coco_document([
        entry(A, "one", 1, [box(1, 1, 1, "title", attributes={"quality": "clear"})], definitions={"title": quality}),
        entry(B, "two", 1, [box(1, 1, 1, "stamp"), box(2, 1, 2, "title")]),
        entry(C, "two", 2, []),
    ], FILES, {B: (30, 40)})
    assert partial == 0
    assert [(image["id"], image["file_name"], image["width"], image["height"]) for image in document["images"]] == [
        (1, "images/a.png", 40, 30), (2, "images/b.png", 30, 40), (3, "images/c.png", 40, 30)]
    assert document["categories"] == [{"id": 1, "name": "title", "attributes": quality}, {"id": 2, "name": "stamp"}]
    assert [(item["id"], item["image_id"], item["category_id"]) for item in document["annotations"]] == [(1, 1, 1), (2, 2, 2), (3, 2, 1)]
    assert document["annotations"][0]["attributes"] == {"quality": "clear"}
    assert "category_name" not in document["annotations"][0]


def test_document_answer_is_kept_once_and_limited_to_sampled_pages():
    answer = {"id": 9, "image_id": 1, "category_id": 1, "category_name": "total", "text": "12",
        "document_scope": {"image_ids": [1, 2, 3], "document_id": "d"}}
    document, partial = coco_document([entry(A, "one", 1, [answer]), entry(C, "one", 3, [answer])], FILES, {})
    assert partial == 1  # page 2 was not sampled
    assert [(item["image_id"], item["document_scope"]) for item in document["annotations"]] == [
        (1, {"image_ids": [1, 2], "document_id": "d"})]


def test_records_point_at_downloaded_files():
    names = {"old-a.png": "images/a.png", "old-b.png": "images/b.png"}
    pair = {"images": ["old-a.png", "old-b.png"], "question": "same?"}
    assert label_records([LabelEntry(A, "s", {"file_name": "old-a.png", "text": "x"}, {}), LabelEntry(A, "p", pair, {}),
            LabelEntry(B, "p", pair, {})], names) == [
        {"file_name": "images/a.png", "text": "x"}, {"images": ["images/a.png", "images/b.png"], "question": "same?"}]


def test_image_is_turned_the_way_its_boxes_were_drawn():
    images = [{"content_sha256": digest, "orientation": 6} for digest in (A, B, C)]
    # A: turned after its labels were saved. B: no boxes. C: boxes drawn on the turned image.
    entries = [entry(A, "s", 1, [box(1, 1, 1, "x")], 1), entry(B, "s", 2, [], 1), entry(C, "s", 3, [box(2, 3, 1, "x")], 6)]
    assert shown_orientations(images, entries) == {A: 1, B: 6, C: 6}
    with pytest.raises(RuntimeError, match="different orientations"):
        shown_orientations(images, [*entries, entry(A, "t", 1, [box(1, 1, 1, "x")], 6)])


@pytest.mark.parametrize("kind", ["PNG", "JPEG", "TIFF"])
def test_rotated_file_keeps_the_format(kind):
    picture = Image.new("RGB", (40, 30), "white")
    picture.paste("black", (0, 0, 16, 16))
    stored = io.BytesIO()
    picture.save(stored, format=kind)
    with Image.open(io.BytesIO(rotated_file(stored.getvalue(), 6))) as shown:
        assert (shown.format, shown.size) == (kind, (30, 40))
        assert max(shown.getpixel((25, 4))) < 40 and min(shown.getpixel((4, 4))) > 215  # top left went to top right


def drawn(source, at, orientation, task="object-detection", kind="coco"):
    return DrawnLabels(task, kind, source, f"2026-01-{at:02}", orientation)


@pytest.mark.parametrize(("current", "labels", "expected"), [
    (6, [], (6, True)),
    (6, [drawn("cli", 1, 1)], (1, True)),  # turned after the upload: the boxes still fit the stored file
    (1, [drawn("cvat", 1, 6)], (6, True)),  # turned back after the checkpoint
    (6, [drawn("cvat", 2, 6), drawn("cvat", 1, 1), drawn("cli", 3, 1)], (6, True)),  # the last checkpoint decides
    (6, [drawn("cli", 1, 1, "image-classification", "jsonl")], (6, True)),  # no boxes
    (6, [drawn("cvat", 1, 1), drawn("cvat", 2, 6, "image-segmentation")], (6, False)),
])
def test_orientation_follows_the_labels_that_hold_boxes(current, labels, expected):
    assert matching_orientation(current, labels) == expected
