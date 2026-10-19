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
