"""storage_api và IDP-Prelabel-Pipeline là 2 repo/deploy độc lập (không import
cross-repo ở runtime, xem storage_api/prelabel_coco.py). Test parity dưới đây
là ngoại lệ có chủ đích: chỉ chạy lúc test để phát hiện drift, nên cần cả hai
package trên sys.path.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IDP_ROOT = ROOT / "IDP-Prelabel-Pipeline"

HUB_ROOT = ROOT / "cvat" / "cvat" / "apps" / "dataset_hub"

for path in (ROOT, IDP_ROOT, HUB_ROOT):
    path_str = str(path)
    if path_str not in sys.path:
        sys.path.insert(0, path_str)
