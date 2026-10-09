"""Canonical annotation format for each supported task family."""

COCO_TASKS = frozenset(
    {
        "object-detection",
        "zero-shot-object-detection",
        "text-detection",
        "image-segmentation",
        "key-information-extraction",
    }
)


def canonical_format(task: str) -> str:
    if task in COCO_TASKS:
        return "coco"
    if task in {"image-feature-extraction", "depth-estimation"}:
        return "parquet"
    return "jsonl"
