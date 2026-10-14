import json
from pathlib import Path

import pytest
from PIL import Image
from pydantic import JsonValue, ValidationError

from storage_client.custom_labels import (
    custom_to_coco,
    samples_to_coco,
    stream_custom_to_coco,
    stream_samples_to_coco,
)


def make_input(root: Path, pages: dict[str, JsonValue]) -> tuple[Path, Path]:
    images, labels = root / "images", root / "labels"
    images.mkdir()
    labels.mkdir()
    Image.new("RGB", (1200, 1600)).save(images / "page.jpeg")
    (labels / "page.labels.json").write_text(json.dumps({"pages": pages}))
    return images, labels


def test_custom_scales_xyxy_and_preserves_ocr_html(tmp_path: Path) -> None:
    text = "<table><tr><td>Tiếng Việt</td></tr></table>"
    images, labels = make_input(tmp_path, {"0": {"boxes": [{"bbox": [100, 200, 900, 950], "label": "Table", "content": text}]}})
    document = custom_to_coco(images, labels, None)
    assert document["images"][0]["file_name"] == "page.jpeg"
    assert document["annotations"][0]["bbox"] == [120, 320, 960, 1200]
    assert document["annotations"][0]["text"] == text
    assert document["categories"] == [{"id": 1, "name": "Table"}]


def test_custom_preserves_large_table_content(tmp_path: Path) -> None:
    text = "<table>" + "<tr><td>cell</td></tr>" * 1500 + "</table>"
    images, labels = make_input(tmp_path, {"0": {"boxes": [{
        "bbox": [100, 200, 900, 950], "label": "Table", "content": text,
    }]}})

    document = custom_to_coco(images, labels, None)

    assert len(text) > 4096
    assert document["annotations"][0]["text"] == text


def test_custom_requires_explicit_page_and_matching_image(tmp_path: Path) -> None:
    images, labels = make_input(tmp_path, {"0": {"boxes": []}, "1": {"boxes": []}})
    with pytest.raises(ValueError, match="Multiple pages"):
        custom_to_coco(images, labels, None)
    assert custom_to_coco(images, labels, "0")["annotations"] == []
    with pytest.raises(ValueError, match="missing"):
        custom_to_coco(images, labels, "2")
    (images / "page.jpeg").rename(images / "different.jpeg")
    with pytest.raises(ValueError, match="match exactly one"):
        custom_to_coco(images, labels, "0")


@pytest.mark.parametrize("bbox", [[-1, 0, 1000, 1000], [0, 0, 1001, 1000], [5, 0, 2, 3], [0, 0, 0, 3]])
def test_custom_rejects_invalid_boxes_before_upload(tmp_path: Path, bbox: list[int]) -> None:
    images, labels = make_input(tmp_path, {"0": {"boxes": [{"bbox": bbox, "label": "Table", "content": ""}]}})
    with pytest.raises(ValidationError):
        custom_to_coco(images, labels, None)


def test_samples_map_all_pages_and_documents_with_actual_image_dimensions(tmp_path: Path) -> None:
    for sample, dimensions in [("sample_a", [(100, 200), (300, 400)]), ("sample_b", [(500, 600)])]:
        directory = tmp_path / sample
        directory.mkdir()
        pages = {}
        for number, size in enumerate(dimensions):
            Image.new("RGB", size).save(directory / f"{sample}_page_{number+1:04d}.png")
            pages[str(number)] = {"boxes": [{"bbox": [100, 200, 900, 950], "label": "Text", "content": f"{sample}:{number}"}]}
        (directory / f"{sample}.labels.json").write_text(json.dumps({"pages": pages}))
    document = samples_to_coco(tmp_path)
    assert [image["file_name"] for image in document["images"]] == ["sample_a_page_0001.png", "sample_a_page_0002.png", "sample_b_page_0001.png"]
    assert [box["bbox"] for box in document["annotations"]] == [[10, 40, 80, 150], [30, 80, 240, 300], [50, 120, 400, 450]]
    assert [box["text"] for box in document["annotations"]] == ["sample_a:0", "sample_a:1", "sample_b:0"]
    assert len(document["categories"]) == 1
    assert document["images"][1]["custom_source"] == {
        "relative_path": "sample_a/sample_a_page_0002.png", "sample_path": "sample_a",
        "label_path": "sample_a/sample_a.labels.json", "document_id": "sample_a/sample_a",
        "page_index": 1, "page_count": 2,
    }



@pytest.mark.parametrize("problem", ["missing_image", "extra_image", "duplicate_page", "invalid_key"])
def test_samples_reject_incomplete_or_ambiguous_page_mapping(tmp_path: Path, problem: str) -> None:
    Image.new("RGB", (80, 60)).save(tmp_path / "sample_page_0001.png")
    pages = {"0": {"boxes": []}}
    expected = "Missing image"
    if problem == "missing_image":
        pages["1"] = {"boxes": []}
    elif problem == "extra_image":
        Image.new("RGB", (80, 60)).save(tmp_path / "sample_page_0002.png")
        expected = "no matching Custom page"
    elif problem == "duplicate_page":
        Image.new("RGB", (80, 60)).save(tmp_path / "sample_page_1.jpg")
        expected = "duplicate page"
    else:
        pages = {"01": {"boxes": []}}
        expected = "zero-based integers"
    (tmp_path / "sample.labels.json").write_text(json.dumps({"pages": pages}))
    with pytest.raises(ValueError, match=expected):
        samples_to_coco(tmp_path)


def test_nested_source_identity_is_independent_of_upload_root(tmp_path: Path) -> None:
    import shutil

    source = tmp_path / "first"
    sample = source / "batch" / "sample"
    sample.mkdir(parents=True)
    Image.new("RGB", (80, 60)).save(sample / "doc_page_0001.png")
    (sample / "doc.labels.json").write_text(json.dumps({"pages": {"0": {"boxes": []}}}))
    moved = tmp_path / "second"
    shutil.copytree(source, moved)
    before = samples_to_coco(source)
    assert before == samples_to_coco(moved)
    assert before["images"][0]["custom_source"]["document_id"] == "batch/sample/doc"
    assert before["images"][0]["custom_source"]["relative_path"] == "batch/sample/doc_page_0001.png"


def test_streams_samples_into_bounded_shards_and_disk_source_index(tmp_path: Path) -> None:
    source = tmp_path / "samples"
    for index in range(5):
        sample = source / f"sample-{index}"
        sample.mkdir(parents=True)
        Image.new("RGB", (100, 200)).save(sample / f"document-{index}_page_0001.png")
        (sample / f"document-{index}.labels.json").write_text(json.dumps({"pages": {"0": {
            "boxes": [{"bbox": [0, 0, 1000, 1000], "label": "table", "content": "<table></table>"}]
        }}}))

    result = stream_samples_to_coco(source, tmp_path / "output", 2)

    assert result.image_count == result.box_count == result.document_count == 5
    assert len(result.shards) == 3
    assert [len(json.loads(path.read_text())["images"]) for path in result.shards] == [2, 2, 1]
    assert result.sources["sample-3/document-3_page_0001.png"].document_id == "sample-3/document-3"


def test_streams_paired_custom_directories_into_bounded_shards(tmp_path: Path) -> None:
    images, labels = tmp_path / "images", tmp_path / "labels"
    images.mkdir()
    labels.mkdir()
    for index in range(3):
        Image.new("RGB", (100, 200)).save(images / f"page-{index}.png")
        (labels / f"page-{index}.labels.json").write_text(json.dumps({"pages": {"0": {"boxes": []}}}))

    result = stream_custom_to_coco(images, labels, None, tmp_path / "output", 2)

    assert result.image_count == 3
    assert len(result.shards) == 2
    assert result.sources["page-2.png"].label_path == "page-2.labels.json"


def test_samples_attrs_sidecar_reaches_image_attrs_not_coco(tmp_path: Path) -> None:
    from storage_client.uploader import custom_attrs

    sample = tmp_path / "samples" / "doc"
    sample.mkdir(parents=True)
    Image.new("RGB", (100, 200)).save(sample / "doc_page_0001.png")
    (sample / "doc.labels.json").write_text(json.dumps({"pages": {"0": {"boxes": []}}}))
    extra = {"synthetic": {"form": "f", "degradations": ["blur"]}, "relative_path": "spoofed"}
    (sample / "doc_page_0001.attrs.json").write_text(json.dumps(extra))

    result = stream_samples_to_coco(tmp_path / "samples", tmp_path / "output", 10)

    source = result.sources["doc/doc_page_0001.png"]
    assert source.attrs == extra
    image = json.loads(result.shards[0].read_text())["images"][0]
    assert "attrs" not in image["custom_source"]
    attrs = custom_attrs("doc/doc_page_0001.png", source)
    assert attrs["synthetic"] == extra["synthetic"]
    assert attrs["relative_path"] == "doc/doc_page_0001.png"
    assert "attrs" not in attrs["custom_source"]
