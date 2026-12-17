"""Read and change the labels of one CVAT job frame for the MCP endpoint.

Writes go through CVAT's own job annotations endpoint as the caller's linked CVAT account, so every rule of a
save made in the CVAT editor applies unchanged: job permissions (assignee, review stage, sprint lock), the Hub
workspace guard, review invalidation and frame progress. Nothing here bypasses them.
"""

from typing import Any

from django.utils.functional import SimpleLazyObject
from rest_framework.test import APIRequestFactory, force_authenticate

from cvat.apps.engine.models import AttributeSpec, Job, Label

SHAPE_KEYS = ("type", "occluded", "outside", "z_order", "rotation", "points", "group", "source", "frame", "label_id")


class LabelError(Exception):
    """A request the caller can correct: unknown label, bad value, shape not on this frame, refused save."""


def label_spec(job: Job) -> dict[str, Label]:
    return {label.name: label for label in job.get_labels(prefetch=True)}


def spec_values(spec: AttributeSpec) -> list[str]:
    return [value for value in spec.values.split("\n")] if spec.values else []


def describe_labels(labels: dict[str, Label]) -> list[dict[str, Any]]:
    return [{"name": name, "type": label.type, "attributes": [
        {"name": spec.name, "input_type": spec.input_type, "values": spec_values(spec), "default": spec.default_value}
        for spec in label.attributespec_set.all()]} for name, label in labels.items()]


def check_value(spec: AttributeSpec, value: str) -> str:
    allowed = spec_values(spec)
    if spec.input_type in {"select", "radio"} and value not in allowed:
        raise LabelError(f"Attribute {spec.name!r} must be one of {allowed}, not {value!r}")
    if spec.input_type == "checkbox" and value not in {"true", "false"}:
        raise LabelError(f"Attribute {spec.name!r} is a checkbox: use 'true' or 'false'")
    if spec.input_type == "number":
        try:
            low, high, step = (float(part) for part in allowed[:3])
            number = float(value)
        except (ValueError, TypeError) as error:
            raise LabelError(f"Attribute {spec.name!r} needs a number between {allowed[:2]}") from error
        if not low <= number <= high or (step and abs((number - low) / step - round((number - low) / step)) > 1e-6):
            raise LabelError(f"Attribute {spec.name!r} must be within {low}..{high} in steps of {step}")
    return value


def attribute_rows(label: Label, values: dict[str, str], current: dict[int, str] | None = None) -> list[dict[str, Any]]:
    """Every attribute of the label: given values first, then the shape's current value, then the default."""
    specs = {spec.name: spec for spec in label.attributespec_set.all()}
    unknown = sorted(set(values) - set(specs))
    if unknown:
        raise LabelError(f"Label {label.name!r} has no attributes {unknown}; it has {sorted(specs)}")
    rows = []
    for name, spec in specs.items():
        if name in values:
            value = check_value(spec, str(values[name]))
        elif current is not None and spec.id in current:
            value = current[spec.id]
        else:
            value = spec.default_value
        rows.append({"spec_id": spec.id, "value": value})
    return rows


def check_points(kind: str, points: list[float]) -> list[float]:
    if kind == "rectangle":
        if len(points) != 4 or points[2] <= points[0] or points[3] <= points[1]:
            raise LabelError("A rectangle needs points [x1, y1, x2, y2] with x2 > x1 and y2 > y1")
    elif kind == "polygon":
        if len(points) < 6 or len(points) % 2:
            raise LabelError("A polygon needs at least 3 points as a flat list [x1, y1, x2, y2, ...]")
    else:
        raise LabelError(f"Only rectangle and polygon shapes can be written, not {kind!r}")
    return [round(float(value), 2) for value in points]


def frame_shapes(job: Job, frame: int, data: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    from cvat.apps.dataset_manager.task import get_job_data
    data = data if data is not None else get_job_data(job.pk)
    return sorted((shape for shape in data["shapes"] if shape["frame"] == frame), key=lambda shape: shape["id"])


def readable(job: Job, shapes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    labels = {label.id: label for label in job.get_labels(prefetch=True)}
    specs = {spec.id: spec.name for label in labels.values() for spec in label.attributespec_set.all()}
    return [{"n": number, "id": shape["id"], "label": labels[shape["label_id"]].name if shape["label_id"] in labels else None,
             "type": shape["type"], "points": [round(value, 2) for value in shape["points"]],
             "attributes": {specs.get(row["spec_id"], str(row["spec_id"])): row["value"] for row in shape["attributes"]},
             "source": shape.get("source")} for number, shape in enumerate(shapes, start=1)]


def patch_annotations(job: Job, cvat_user, action: str, shapes: list[dict[str, Any]], version: int) -> dict[str, Any]:
    """One PATCH of the job's annotations through the CVAT view, exactly as the editor would send it."""
    from django.urls import resolve

    from cvat.apps.iam.middleware import get_organization
    path = f"/api/jobs/{job.pk}/annotations"
    # The routed view carries the router's initkwargs (detail=True), so CVAT checks the job object itself.
    match = resolve(path)
    request = APIRequestFactory().patch(f"{path}?action={action}",
        {"version": version, "tags": [], "shapes": shapes, "tracks": []}, format="json",
        HTTP_X_HUB_ASSIGNMENT=str(job.hub_assignment_revision or ""))
    force_authenticate(request, user=cvat_user)
    request.user = cvat_user
    request.iam_context = SimpleLazyObject(lambda: get_organization(request))
    response = match.func(request, *match.args, **match.kwargs)
    response.render()
    if response.status_code >= 300:
        detail = getattr(response, "data", None) or response.content.decode(errors="replace")
        raise LabelError(f"CVAT refused the {action} ({response.status_code}): {detail}")
    return response.data


def save(job: Job, frame: int, cvat_user, add: list[dict[str, Any]], update: list[dict[str, Any]],
         delete: list[int]) -> dict[str, int]:
    """Validate the whole change first, then apply deletions, updates and additions in that order."""
    from cvat.apps.dataset_manager.task import get_job_data
    data = get_job_data(job.pk)
    current = {shape["id"]: shape for shape in frame_shapes(job, frame, data)}
    labels = label_spec(job)
    by_id = {label.id: label for label in labels.values()}

    missing = sorted({*delete, *(change["id"] for change in update)} - set(current))
    if missing:
        raise LabelError(f"Shapes {missing} are not on frame {frame} of job {job.pk}; call get_frame for current ids")
    if set(delete) & {change["id"] for change in update}:
        raise LabelError("A shape cannot be both updated and deleted")

    def label_named(name: str) -> Label:
        if name not in labels:
            raise LabelError(f"Unknown label {name!r}; this job has {sorted(labels)}")
        return labels[name]

    created = []
    for item in add:
        label = label_named(item["label"])
        created.append({"type": item["type"], "frame": frame, "label_id": label.id,
            "points": check_points(item["type"], item["points"]), "attributes": attribute_rows(label, item.get("attributes") or {}),
            "occluded": False, "outside": False, "z_order": 0, "rotation": 0.0, "group": 0, "source": "auto", "elements": []})
    changed = []
    for item in update:
        shape = current[item["id"]]
        label = label_named(item["label"]) if item.get("label") else by_id[shape["label_id"]]
        values = {row["spec_id"]: row["value"] for row in shape["attributes"]} if label.id == shape["label_id"] else None
        points = check_points(shape["type"], item["points"]) if item.get("points") is not None else shape["points"]
        changed.append({**{key: shape[key] for key in SHAPE_KEYS if key in shape}, "id": shape["id"], "label_id": label.id,
            "points": points, "attributes": attribute_rows(label, item.get("attributes") or {}, values),
            "elements": shape.get("elements", [])})
    removed = [{**{key: current[shape_id][key] for key in SHAPE_KEYS if key in current[shape_id]}, "id": shape_id,
                "attributes": current[shape_id]["attributes"], "elements": current[shape_id].get("elements", [])}
               for shape_id in delete]

    version = data.get("version", 0)
    for action, shapes in (("delete", removed), ("update", changed), ("create", created)):
        if shapes:
            version = patch_annotations(job, cvat_user, action, shapes, version).get("version", version)
    return {"added": len(created), "updated": len(changed), "deleted": len(removed)}
