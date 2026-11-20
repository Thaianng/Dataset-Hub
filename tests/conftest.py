"""Make repository and Dataset Hub modules available to tests."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

HUB_ROOT = ROOT / "cvat" / "cvat" / "apps" / "dataset_hub"

for path in (ROOT, HUB_ROOT):
    path_str = str(path)
    if path_str not in sys.path:
        sys.path.insert(0, path_str)


import pytest


@pytest.fixture
def no_workforce_quota():
    """For live tests that activate the global quota themselves; restores the previous quota afterwards."""
    from workforce_quota import workforce_quota

    with workforce_quota(active=False):
        yield


@pytest.fixture
def active_workforce_quota():
    """For live tests of behaviour that needs an active global quota; restores the previous state afterwards."""
    from workforce_quota import workforce_quota

    with workforce_quota(active=True):
        yield
