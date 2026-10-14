"""Dataset-level metadata for manually marked synthetic data."""

from pydantic import JsonValue


def ensure_synthetic_metadata(metadata: dict[str, JsonValue], name: str) -> dict[str, JsonValue]:
    """Initialize the view schema without inventing generation details or replacing imported metadata."""
    if metadata.get("synthetic") is not None:
        return {**metadata}
    return {
        **metadata,
        "synthetic": {
            "source": "dataset-hub",
            "name": name,
            "totals": {},
            "labels": {},
            "filters": {"forms": [], "degradations": [], "characteristics": [], "profiles": []},
            "forms": [],
        },
    }
