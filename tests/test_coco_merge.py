"""A partial COCO update keeps the categories of the images it did not touch."""

import json
from uuid import uuid4

from storage_api.coco_merge import merge_coco

PAGES = {"page1.png": "1" * 64, "page2.png": "2" * 64}


class Assets:
    def resolve_asset_references(self, dataset_id, references):
        return {name: PAGES[name] for name in references if name in PAGES}, [], len(references)


def document(categories: list[dict], annotations: list[tuple[str, int]]) -> bytes:
    names = sorted({name for name, _ in annotations})
    return json.dumps({"images": [{"id": index, "file_name": name} for index, name in enumerate(names, 10)],
        "categories": categories,
        "annotations": [{"id": number, "image_id": names.index(name) + 10, "category_id": category, "bbox": [1, 1, 5, 5]}
                        for number, (name, category) in enumerate(annotations)]}).encode()


def labels_by_page(content: bytes) -> dict[str, list[str]]:
    merged = json.loads(content)
    images = {image["id"]: image["file_name"] for image in merged["images"]}
    categories = {category["id"]: category["name"] for category in merged["categories"]}
    assert len(categories) == len(merged["categories"]), "category ids must stay unique"
    result: dict[str, list[str]] = {}
    for annotation in merged["annotations"]:
        result.setdefault(images[annotation["image_id"]], []).append(categories[annotation["category_id"]])
    return result


def test_a_new_category_reusing_an_old_id_does_not_relabel_untouched_images() -> None:
    old = document([{"id": 1, "name": "paragraph"}], [("page1.png", 1), ("page2.png", 1)])
    new = document([{"id": 1, "name": "stamp"}], [("page2.png", 1)])
    assert labels_by_page(merge_coco(old, new, Assets(), uuid4())) == {"page1.png": ["paragraph"], "page2.png": ["stamp"]}


def test_the_same_category_under_a_new_id_stays_one_category() -> None:
    old = document([{"id": 1, "name": "paragraph"}, {"id": 2, "name": "table"}], [("page1.png", 2), ("page2.png", 1)])
    new = document([{"id": 7, "name": "table", "attributes": []}], [("page2.png", 7)])
    merged = merge_coco(old, new, Assets(), uuid4())
    assert labels_by_page(merged) == {"page1.png": ["table"], "page2.png": ["table"]}
    assert sorted(category["name"] for category in json.loads(merged)["categories"]) == ["paragraph", "table"]
    assert next(category for category in json.loads(merged)["categories"] if category["name"] == "table") == {"id": 2, "name": "table", "attributes": []}
