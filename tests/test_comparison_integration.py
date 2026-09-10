"""Exercise full comparison pagination and working revision invalidation on live CVAT."""

import io
import os
import time
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image

from storage_api.routers.version_diff import ComparisonProgress, ComparisonTicket
from test_cvat_integration import Credentials, login, require_status


@pytest.mark.skipif(not os.environ.get("CVAT_INTEGRATION_ADMIN"), reason="Requires live CVAT")
def test_complete_comparison_paginates_changes_and_rejects_stale_working_state() -> None:
    url = os.environ["CVAT_INTEGRATION_URL"].rstrip("/")
    admin = login(url, Credentials.model_validate_json(Path(os.environ["CVAT_INTEGRATION_ADMIN"]).read_bytes()))
    hub = f"{url}/api/dataset-hub/v1"
    identifiers = [str(uuid4()), str(uuid4())]
    created: list[str] = []
    try:
        for identifier in identifiers:
            require_status(admin.post(f"{hub}/datasets", json={"dataset_id": identifier,
                "slug": f"comparison-{identifier}", "pretty_name": "Comparison integration"}, timeout=30), 201)
            created.append(identifier)
        dataset = f"{hub}/datasets/{identifiers[0]}"
        files: list[tuple[str, tuple[str, bytes, str]]] = []
        for index in range(35):
            buffer = io.BytesIO()
            Image.new("RGB", (80, 60), (index, 180, 120)).save(buffer, format="PNG")
            files.append(("files", (f"{index}.png", buffer.getvalue(), "image/png")))
        landing = require_status(admin.post(f"{hub}/uploads/direct", data={"dataset_id": identifiers[0],
            "source_system": "comparison-test"}, files=files, timeout=60), 200).json()
        items = [{"landing_key": item["landing_key"], "original_name": item["original_name"]} for item in landing["items"]]
        for batch in (items[:34], items[34:]):
            ingested = require_status(admin.post(f"{hub}/ingest/commit", json={"batch_id": str(uuid4()),
                "dataset_id": identifiers[0], "source_system": "comparison-test", "items": batch}, timeout=120), 200).json()
            assert all(item.get("content_sha256") for item in ingested["items"]), ingested
            if len(batch) == 34:
                ticket = ComparisonTicket.model_validate(require_status(admin.post(f"{dataset}/versions/comparisons",
                    json={"before": None, "after": None}, timeout=30), 200).json())
                deadline = time.monotonic() + 60
                while True:
                    progress = ComparisonProgress.model_validate(require_status(admin.get(f"{dataset}/versions/comparisons",
                        params={**ticket.model_dump(), "offset": 0, "limit": 30}, timeout=30), 200).json())
                    assert progress.state != "failed", progress.error
                    if progress.result is not None:
                        break
                    assert time.monotonic() < deadline, progress
                    time.sleep(0.5)
                first = progress.result
                assert first.images_after == first.added_count == first.changed_count == first.scanned == 34
                assert len(first.items) == 30 and first.next_offset == 30
                second = ComparisonProgress.model_validate(require_status(admin.get(f"{dataset}/versions/comparisons",
                    params={**ticket.model_dump(), "offset": 30, "limit": 30}, timeout=30), 200).json()).result
                assert second is not None and len(second.items) == 4 and second.next_offset is None
                assert second.changed_count == 34
                assert len({item.asset_id for item in first.items + second.items}) == 34
                require_status(admin.get(f"{hub}/datasets/{identifiers[1]}/versions/comparisons",
                    params={**ticket.model_dump(), "offset": 0, "limit": 30}, timeout=30), 403)
        require_status(admin.get(f"{dataset}/versions/comparisons",
            params={**ticket.model_dump(), "offset": 0, "limit": 30}, timeout=30), 409)
    finally:
        for identifier in reversed(created):
            require_status(admin.delete(f"{hub}/datasets/{identifier}", timeout=60), 204)
