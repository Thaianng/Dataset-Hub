"""COCO from a Dataset Hub download -> ms-swift grounding JSONL, split per document with a fixed seed.

COCO `file_name` holds the image's SHA-256 while the CLI saves images under their original paths,
so images are matched by hashing the downloaded files.
"""
import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path

SEED, VAL_FRACTION = 42, 0.1
PROMPT = ("Phân tích bố cục trang tài liệu. Trả về JSON là danh sách các vùng, mỗi vùng gồm "
          "\"label\" và \"bbox_2d\" [x1, y1, x2, y2] chuẩn hoá theo thang 0-1000.")

run = Path(__file__).resolve().parent
source = next((run / "data").iterdir())
by_hash = {hashlib.sha256(path.read_bytes()).hexdigest(): path
           for path in (source / "images").rglob("*") if path.is_file()}

samples, seen = [], set()
for coco_path in sorted((source / "annotations").glob("*.json")):
    coco = json.loads(coco_path.read_text())
    names = {category["id"]: category["name"] for category in coco["categories"]}
    boxes = defaultdict(list)
    for annotation in coco["annotations"]:
        boxes[annotation["image_id"]].append(annotation)
    for image in coco["images"]:
        path = by_hash.get(image["file_name"])
        if path is None or image["file_name"] in seen or not boxes[image["id"]]:
            continue
        seen.add(image["file_name"])
        width, height = image["width"], image["height"]
        regions = []
        for annotation in boxes[image["id"]]:
            x, y, w, h = annotation["bbox"]
            box = [x / width, y / height, (x + w) / width, (y + h) / height]
            regions.append({"label": names[annotation["category_id"]],
                            "bbox_2d": [min(1000, max(0, round(v * 1000))) for v in box]})
        # Reading order: top to bottom, then left to right.
        regions.sort(key=lambda region: (region["bbox_2d"][1], region["bbox_2d"][0]))
        samples.append({"messages": [{"role": "user", "content": "<image>" + PROMPT},
                                     {"role": "assistant", "content": json.dumps(regions, ensure_ascii=False)}],
                        "images": [str(path)]})

# One page image is one document here, so a per-sample split is a per-document split.
random.Random(SEED).shuffle(samples)
val_count = max(1, round(len(samples) * VAL_FRACTION))
for name, rows in (("val.jsonl", samples[:val_count]), ("train.jsonl", samples[val_count:])):
    (run / name).write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
print(f"images={len(by_hash)} samples={len(samples)} train={len(samples) - val_count} val={val_count}")
