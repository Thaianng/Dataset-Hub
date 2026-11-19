"""Verify synthetic marking against PostgreSQL without changing existing datasets."""

import os
from uuid import uuid4

import pytest
from pydantic import JsonValue

from storage_api.database import DatabaseConnector
from storage_api.models import DatasetCreateRequest, DatasetResponse, DatasetUpdateRequest


@pytest.mark.skipif(not os.environ.get("SYNTHETIC_TEST_DATABASE_URL"), reason="Requires PostgreSQL")
def test_synthetic_marking_creates_metadata_and_preserves_imported_details() -> None:
    database = DatabaseConnector(os.environ["SYNTHETIC_TEST_DATABASE_URL"], 1, 3)
    database.open()
    user_id = uuid4()
    created_id, edited_id, imported_id = uuid4(), uuid4(), uuid4()
    original: dict[str, JsonValue] = {"source_root": "original-data", "custom": {"keep": True}}
    imported: dict[str, JsonValue] = {"synthetic": {
        "source": "data-synthetic", "name": "Generated data", "totals": {"pages": 3, "boxes": 4},
        "labels": {"Text": 4}, "forms": [],
        "filters": {"forms": [], "profiles": ["heavy"], "degradations": ["blur"], "characteristics": []},
        "hardness": {"content_score": 0.9},
    }}
    try:
        with database.comparison_connection() as connection:
            connection.execute("INSERT INTO users(user_id,display_name) VALUES(%s,%s)", (user_id, str(user_id)))
        database.create_dataset(DatasetCreateRequest(dataset_id=created_id, slug=str(created_id),
            pretty_name="Marked on creation", is_synthetic=True, metadata=original), user_id)
        created = DatasetResponse.model_validate(database.dataset(created_id))
        assert created.is_synthetic and created.metadata["custom"] == {"keep": True}
        summary = created.metadata["synthetic"]
        assert isinstance(summary, dict)
        assert summary["name"] == "Marked on creation" and summary["source"] == "dataset-hub"
        assert summary["totals"] == {} and summary["forms"] == []
        assert summary["filters"] == {"forms": [], "profiles": [], "degradations": [], "characteristics": []}
        assert "synthetic" not in original

        database.create_dataset(DatasetCreateRequest(dataset_id=edited_id, slug=str(edited_id),
            pretty_name="Mark an existing dataset", metadata=original), user_id)
        database.update_dataset(edited_id, DatasetUpdateRequest(is_synthetic=True), user_id)
        marked = DatasetResponse.model_validate(database.dataset(edited_id))
        assert marked.is_synthetic and marked.metadata["custom"] == {"keep": True}
        assert isinstance(marked.metadata["synthetic"], dict)
        with database.comparison_connection() as connection:
            detail = connection.execute("SELECT detail FROM audit_log WHERE dataset_id=%s AND action='dataset.updated'",
                (edited_id,)).fetchone()[0]
        assert set(detail["changes"]) == {"is_synthetic", "metadata"}
        database.update_dataset(edited_id, DatasetUpdateRequest(is_synthetic=False), user_id)
        unmarked = DatasetResponse.model_validate(database.dataset(edited_id))
        assert not unmarked.is_synthetic and unmarked.metadata == marked.metadata
        database.update_dataset(edited_id, DatasetUpdateRequest(is_synthetic=True), user_id)
        assert DatasetResponse.model_validate(database.dataset(edited_id)).metadata == marked.metadata

        database.create_dataset(DatasetCreateRequest(dataset_id=imported_id, slug=str(imported_id),
            pretty_name="Generated data", is_synthetic=True, metadata=imported), user_id)
        database.update_dataset(imported_id, DatasetUpdateRequest(is_synthetic=True, description="Updated"), user_id)
        assert DatasetResponse.model_validate(database.dataset(imported_id)).metadata == imported
    finally:
        with database.comparison_connection() as connection:
            connection.execute("SELECT set_config('dataset_hub.audit_maintenance', 'on', false)")
            connection.execute("DELETE FROM audit_log WHERE dataset_id=ANY(%s)", ([created_id, edited_id, imported_id],))
            connection.execute("DELETE FROM datasets WHERE dataset_id=ANY(%s)", ([created_id, edited_id, imported_id],))
            connection.execute("DELETE FROM users WHERE user_id=%s", (user_id,))
        database.close()
