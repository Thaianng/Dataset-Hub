"""The production server image is upstream CVAT with Hub-changed files copied over it one by one.

A CVAT file that Hub changed but the Dockerfile does not copy ships as upstream code in production while every
test (which mounts the repository) passes. Image orientation shipped that way once: cache.py was left out, so
boxes moved with a corrected image the editor never received.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = ROOT / "cvat/hub-infra/Dockerfile.server"
# Markers of Hub changes inside upstream CVAT files.
HUB_CODE = re.compile(r"storage_api|dataset_hub|hub_orientation|hub_retired|hub_assignment")


def copied_sources() -> list[str]:
    sources = []
    for line in re.findall(r"^COPY\s+(.*)$", DOCKERFILE.read_text(encoding="utf-8"), re.M):
        parts = [part for part in line.split() if not part.startswith("--")]
        sources += parts[:-1]
    return sources


@pytest.mark.skipif(not DOCKERFILE.exists(), reason="repository checkout not available")
def test_every_hub_changed_cvat_file_is_copied_into_the_server_image() -> None:
    sources = copied_sources()
    project = ROOT / "cvat"
    candidates = [*(project / "cvat/apps").rglob("*.py"), *(project / "cvat/settings").rglob("*.py"), project / "cvat/asgi.py"]
    missing = []
    for path in candidates:
        relative = path.relative_to(ROOT).as_posix()
        if "/apps/dataset_hub/" in relative or "/tests/" in relative or not HUB_CODE.search(path.read_text(encoding="utf-8")):
            continue
        if not any(relative == source or relative.startswith(source.rstrip("/") + "/") for source in sources):
            missing.append(relative)
    assert not missing, f"Add COPY lines to {DOCKERFILE.name} for: {missing}"
