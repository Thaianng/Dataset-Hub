"""One task name per kind of label.

Older or more specific names are accepted as input and stored under the general name; the
difference (text regions vs. objects, zero-shot or not) lives in the label names and attributes.
schema.sql renames stored dataset tags and removes these rows from task_definitions.
"""

TASK_ALIASES: dict[str, str] = {
    "text-detection": "object-detection",
    "zero-shot-object-detection": "object-detection",
    "zero-shot-image-classification": "image-classification",
}


def canonical_task(task: str) -> str:
    return TASK_ALIASES.get(task, task)


def canonical_tasks(tasks: list[str]) -> list[str]:
    return list(dict.fromkeys(canonical_task(task) for task in tasks))


def optional_canonical_tasks(tasks: list[str] | None) -> list[str] | None:
    return None if tasks is None else canonical_tasks(tasks)


def optional_canonical_task(task: str | None) -> str | None:
    return None if task is None else canonical_task(task)
