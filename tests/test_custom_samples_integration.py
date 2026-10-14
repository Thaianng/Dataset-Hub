"""Upload multi-document Custom samples through the CLI into native CVAT."""

import json
import hashlib
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image

from test_cvat_integration import Credentials, login, require_status


@pytest.mark.skipif(not os.environ.get("CVAT_INTEGRATION_ADMIN"), reason="Requires live CVAT")
def test_sample_pages_upload_and_map_labels_to_cvat_frames(tmp_path: Path) -> None:
    url = os.environ["CVAT_INTEGRATION_URL"].rstrip("/")
    credentials = json.loads(Path(os.environ["CVAT_INTEGRATION_ADMIN"]).read_text())
    admin = login(url, Credentials.model_validate(credentials))
    hub = f"{url}/api/dataset-hub/v1"
    dataset_id = str(uuid4())
    dataset = f"{hub}/datasets/{dataset_id}"
    source = tmp_path / "samples"
    expected: dict[str, str] = {}
    for sample, count in [("sample_a", 2), ("sample_b", 1)]:
        directory = source / sample
        directory.mkdir(parents=True)
        pages = {}
        for number in range(count):
            name = f"{sample}_page_{number+1:04d}.png"
            text = f"<p>{sample}, trang {number+1}</p>"
            Image.new("RGB", (120+number*20, 160), ((len(expected)+1)*30, 120, 180)).save(directory / name)
            expected[hashlib.sha256((directory / name).read_bytes()).hexdigest()] = text
            pages[str(number)] = {"boxes": [{"bbox": [100, 200, 900, 950], "label": "Text", "content": text}]}
        (directory / f"{sample}.labels.json").write_text(json.dumps({"pages": pages}))
    (source / "sample_a" / "sample_a_page_0001.attrs.json").write_text(json.dumps({"synthetic": {"form": "f", "degradations": ["blur"]}}))
    require_status(admin.post(f"{hub}/datasets", json={"dataset_id": dataset_id, "slug": f"samples-{dataset_id}",
        "pretty_name": "Sample CLI integration"}, timeout=30), 201)
    try:
        command = [sys.executable, "-m", "dataset_hub_tools.update_dataset", "--api-url", url,
            "--dataset-id", dataset_id, "update", "--samples", str(source), "--label-format", "custom",
            "--annotation-shard-size", "2"]
        environment = {**os.environ, "DATASET_HUB_API_KEY": credentials["api_key"]}
        uploaded = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=180)
        assert uploaded.returncode == 0, uploaded.stderr
        assets = require_status(admin.post(f"{hub}/assets/search", json={"dataset_id": dataset_id, "limit": 10}, timeout=30), 200).json()["items"]
        assert len(assets) == 3
        assert [asset["attrs"].get("synthetic") for asset in assets if asset["original_name"] == "sample_a_page_0001.png"] == [
            {"form": "f", "degradations": ["blur"]}]
        matched = require_status(admin.post(f"{hub}/assets/search", json={"dataset_id": dataset_id, "limit": 10,
            "attrs_contains": {"synthetic": {"degradations": ["blur"]}}}, timeout=30), 200).json()["items"]
        assert [asset["original_name"] for asset in matched] == ["sample_a_page_0001.png"]
        for asset in assets:
            layout = asset["attrs"]["custom_source"]
            name = asset["original_name"]
            sample = name.split("_page_")[0]
            assert layout == {
                "relative_path": f"{sample}/{name}", "sample_path": sample,
                "label_path": f"{sample}/{sample}.labels.json", "document_id": f"{sample}/{sample}",
                "page_index": int(name.split("_page_")[1].split(".")[0]) - 1,
                "page_count": 2 if sample == "sample_a" else 1,
            }
        require_status(admin.post(f"{hub}/versions", json={"dataset_id": dataset_id, "dataset_name": f"samples-{dataset_id}",
            "dataset_version": "v1", "created_by": "test", "selector": {"dataset_id": dataset_id}}, timeout=120), 201)
        frozen = require_status(admin.get(f"{dataset}/versions/v1/members", timeout=30), 200).json()["items"]
        assert {item["original_name"]: item["attrs"]["custom_source"] for item in frozen} == {
            item["original_name"]: item["attrs"]["custom_source"] for item in assets
        }
        tasks = require_status(admin.post(f"{dataset}/cvat/provision", json={"task": "object-detection", "labels": ["Text"],
            "capacity": 10}, timeout=120), 201).json()
        assert len(tasks) == 1
        task = f"{url}/api/tasks/{tasks[0]['task_id']}"
        frames = require_status(admin.get(f"{task}/data/meta", timeout=30), 200).json()["frames"]
        shapes = require_status(admin.get(f"{task}/annotations", timeout=30), 200).json()["shapes"]
        assert len(frames) == len(shapes) == 3
        for shape in shapes:
            frame = frames[shape["frame"]]
            assert shape["attributes"][0]["value"] == expected[Path(frame["name"]).name]
            assert shape["points"] == pytest.approx([frame["width"] * 0.1, frame["height"] * 0.2,
                frame["width"] * 0.9, frame["height"] * 0.95])
        comparison = require_status(admin.post(f"{dataset}/versions/diff", json={"before": None, "after": "v1",
            "offset": 0, "limit": 60}, timeout=60), 200).json()
        assert comparison["images_after"] == comparison["labels_after"] == 3
        assert len(comparison["items"]) == 3
    finally:
        require_status(admin.delete(dataset, timeout=120), 204)
