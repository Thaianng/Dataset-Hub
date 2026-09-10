"""Map Custom OCR/HTML content to CVAT's editable text attribute."""

from storage_api.cvat_client import CVATError, CVATLabel, configured_cvat


def content_attributes(labels: list[CVATLabel]) -> dict[str, int]:
    result: dict[str, int] = {}
    for label in labels:
        for attribute in label.attributes:
            if attribute.name == "content":
                if attribute.input_type != "text" or not attribute.mutable:
                    raise CVATError(f"Label {label.name!r}: content must be a mutable text attribute")
                result[label.name] = attribute.id
    return result


def ensure_content_attributes(task_id: int, categories: set[str]) -> dict[str, int]:
    client = configured_cvat()
    labels = client.labels(task_id)
    existing = content_attributes(labels)
    for label in labels:
        if label.name in categories and label.name not in existing:
            client.request("PATCH", f"labels/{label.id}", {"attributes": [
                {**attribute.model_dump(mode="json"), "id": attribute.id} for attribute in label.attributes
            ] + [{"name": "content", "mutable": True, "input_type": "text", "default_value": "", "values": []}]})
    return content_attributes(client.labels(task_id))
