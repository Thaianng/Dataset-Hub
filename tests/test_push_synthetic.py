import json
from pathlib import Path

import pytest
from PIL import Image

from dataset_hub_tools.push_synthetic import scan, select, stage
from storage_client.custom_labels import stream_samples_to_coco


def write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def sample(root: Path, folder: str, sid: str, pages: int, labels: bool, fields: bool) -> None:
    directory = root / "raw" / folder / sid
    directory.mkdir(parents=True)
    for page in range(1, pages + 1):
        Image.new("RGB", (10, 20)).save(directory / f"{sid}_page_{page:04d}.png")
    if labels:
        write(directory / f"{sid}.labels.json", {"pages": {"0": {"boxes": [
            {"bbox": [0, 0, 500, 500], "label": "Table", "content": "<table></table>"}]}}})
    if fields:
        write(directory / f"{sid}.fields.json", {"fields": {"Họ tên": "A"}})
    write(directory / f"{sid}_degradation.json", {"operations": [
        {"pngPath": f"/elsewhere/{sid}_page_0001.png", "ops": {"blur_sigma": 0.8}}], "skipped": False})


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "vlm-hard-test"
    write(root / "raw" / "form-a" / "_item.json", {"env": {"AUGMENTATIONS_FILE": "profiles/heavy.json"}})
    write(root / "raw" / "form-a__2" / "_item.json", {"env": {"AUGMENTATIONS_FILE": "profiles/light.json"}})
    sample(root, "form-a", "sample_000001", 1, labels=True, fields=False)
    sample(root, "form-a__2", "sample_000002", 1, labels=True, fields=False)
    sample(root, "form-kie", "sample_000001", 2, labels=False, fields=True)
    (root / "manifest.jsonl").write_text("\n".join(json.dumps(row) for row in [
        {"form": "form-a", "sample": "sample_000001", "page": 1, "degradations": ["blur"], "characteristics": ["TSR-A01"]},
        {"form": "form-kie", "sample": "sample_000001", "page": 2, "geometryWarp": True},
    ]))
    write(root / "dataset.json", {"dataset": "vlm-hard-test", "gitSha": "abcdef123"})
    write(root / "hardness.json", {"model": "m", "content_score": 0.9, "byForm": {"form-a": {"teds_s": 1.0}}})
    (root / "recipe.yaml").write_text("labelProfile: dla\nitems: []\n")
    return root


def test_stage_builds_a_valid_custom_tree_with_synthetic_attrs(root: Path, tmp_path: Path) -> None:
    samples = scan(root)
    assert [(s.form, s.sample, s.profile) for s in samples] == [
        ("form-a", "sample_000001", "heavy"), ("form-a", "sample_000002", "light"), ("form-kie", "sample_000001", None)]
    assert len(select(samples, ["form-a"], 1, None)) == 1

    stage_dir = tmp_path / "stage"
    summary = stage(root, samples, stage_dir)

    first = json.loads((stage_dir / "form-a/sample_000001/form-a__sample_000001_page_0001.attrs.json").read_text())
    assert first["synthetic"]["degradations"] == ["blur"]
    assert first["synthetic"]["degradation_ops"] == {"blur_sigma": 0.8}
    assert first["synthetic"]["profile"] == "heavy"
    kie = stage_dir / "form-kie/sample_000001"
    assert json.loads((kie / "form-kie__sample_000001.labels.json").read_text()) == {
        "pages": {"0": {"boxes": []}, "1": {"boxes": []}}}
    page1 = json.loads((kie / "form-kie__sample_000001_page_0001.attrs.json").read_text())["synthetic"]
    page2 = json.loads((kie / "form-kie__sample_000001_page_0002.attrs.json").read_text())["synthetic"]
    assert page1["fields"] == {"Họ tên": "A"} and "fields" not in page2
    assert page2["warp"] is True and page1["truth"] == "kie"

    assert summary["totals"] == {"documents": 3, "pages": 4, "boxes": 2}
    assert summary["labels"] == {"Table": 2}
    assert summary["filters"] == {"forms": ["form-a", "form-kie"], "degradations": ["blur"],
                                  "characteristics": ["TSR-A01"], "profiles": ["heavy", "light"]}
    assert summary["forms"][0] == {"form": "form-a", "truth": "parsing", "samples": 2, "pages": 2, "boxes": 2,
                                   "profiles": ["heavy", "light"], "teds_s": 1.0}
    assert summary["labelProfile"] == "dla" and summary["hardness"] == {"model": "m", "content_score": 0.9}

    conversion = stream_samples_to_coco(stage_dir, tmp_path / "coco", 100)
    assert conversion.image_count == 4 and conversion.box_count == 2
    assert conversion.sources["form-a/sample_000002/form-a__sample_000002_page_0001.png"].attrs["synthetic"]["profile"] == "light"


def test_stage_refuses_to_write_inside_the_dataset(root: Path) -> None:
    with pytest.raises(ValueError, match="outside"):
        stage(root, scan(root), root / "stage")
