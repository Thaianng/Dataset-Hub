import json

import pytest

from storage_api.coco_to_labelstudio import (
    CocoDocument,
    CocoPreannotationError,
    build_coco_preannotations,
    coco_references,
    parse_coco_documents,
)

CONTENT_HASH = "a" * 64


def parse(document: dict[str, object]) -> list[CocoDocument]:
    return parse_coco_documents([json.dumps(document).encode("utf-8")])


def test_converts_coco_bbox_to_labelstudio_percentages() -> None:
    documents = parse(
        {
            "images": [{"id": 1, "file_name": "train/car.png"}],
            "categories": [{"id": 4, "name": "car"}],
            "annotations": [
                {"id": 8, "image_id": 1, "category_id": 4, "bbox": [20, 10, 40, 20]}
            ],
        }
    )

    converted = build_coco_preannotations(
        documents,
        {"train/car.png": CONTENT_HASH},
        {CONTENT_HASH: (200, 100)},
        "object-detection",
        {CONTENT_HASH},
    )

    assert coco_references(documents) == {"train/car.png"}
    assert converted.categories == ["car"]
    assert converted.used_categories == ["car"]
    assert converted.region_count == 1
    result = converted.results_by_content_sha256[CONTENT_HASH][0]
    assert result["type"] == "rectanglelabels"
    assert result["value"] == {
        "x": 10.0,
        "y": 10.0,
        "width": 20.0,
        "height": 20.0,
        "rotation": 0,
        "rectanglelabels": ["car"],
    }


def test_converts_each_coco_polygon_to_a_labelstudio_region() -> None:
    documents = parse(
        {
            "images": [{"id": 1, "file_name": CONTENT_HASH}],
            "categories": [{"id": 2, "name": "road"}],
            "annotations": [
                {
                    "id": 9,
                    "image_id": 1,
                    "category_id": 2,
                    "segmentation": [[0, 0, 100, 0, 100, 50], [10, 10, 20, 10, 20, 20]],
                }
            ],
        }
    )

    converted = build_coco_preannotations(
        documents,
        {CONTENT_HASH: CONTENT_HASH},
        {CONTENT_HASH: (100, 50)},
        "image-segmentation",
        {CONTENT_HASH},
    )

    assert converted.region_count == 2
    assert converted.results_by_content_sha256[CONTENT_HASH][0]["value"] == {
        "points": [[0.0, 0.0], [100.0, 0.0], [100.0, 100.0]],
        "polygonlabels": ["road"],
    }


def test_rejects_rle_instead_of_silently_dropping_segmentation() -> None:
    documents = parse(
        {
            "images": [{"id": 1, "file_name": CONTENT_HASH}],
            "categories": [{"id": 2, "name": "road"}],
            "annotations": [
                {
                    "id": 9,
                    "image_id": 1,
                    "category_id": 2,
                    "segmentation": {"counts": [1, 2], "size": [10, 10]},
                }
            ],
        }
    )

    with pytest.raises(CocoPreannotationError, match="RLE"):
        build_coco_preannotations(
            documents,
            {CONTENT_HASH: CONTENT_HASH},
            {CONTENT_HASH: (10, 10)},
            "image-segmentation",
            {CONTENT_HASH},
        )


def test_rejects_bbox_that_exceeds_image_dimensions() -> None:
    documents = parse(
        {
            "images": [{"id": 1, "file_name": CONTENT_HASH}],
            "categories": [{"id": 2, "name": "car"}],
            "annotations": [
                {"id": 9, "image_id": 1, "category_id": 2, "bbox": [90, 0, 20, 10]}
            ],
        }
    )

    with pytest.raises(CocoPreannotationError, match="exceeds"):
        build_coco_preannotations(
            documents,
            {CONTENT_HASH: CONTENT_HASH},
            {CONTENT_HASH: (100, 100)},
            "object-detection",
            {CONTENT_HASH},
        )


def test_skips_annotations_for_images_outside_the_push_chunk() -> None:
    documents = parse(
        {
            "images": [{"id": 1, "file_name": "removed.png"}],
            "categories": [{"id": 2, "name": "car"}],
            "annotations": [
                {"id": 9, "image_id": 1, "category_id": 2, "bbox": [0, 0, 10, 10]}
            ],
        }
    )

    converted = build_coco_preannotations(
        documents,
        {},
        {},
        "object-detection",
        {CONTENT_HASH},
    )

    assert converted.results_by_content_sha256 == {}
    assert converted.region_count == 0
