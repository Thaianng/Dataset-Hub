"""Xác thực qua header X-API-Key.

Middleware (app.py) chỉ lo XÁC THỰC — request này là ai. Việc CÓ ĐƯỢC ĐỤNG
vào dataset X hay không (uỷ quyền) là quyết định riêng tại từng route/query,
giống require_owner() không gộp vào context() — hai việc tách rời có chủ
đích vì "là ai" dùng chung cho mọi route, còn "được đụng gì" khác nhau theo
từng route (xem deps.py::require_owner, db/datasets.py::search_datasets).
"""

from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID


@dataclass(frozen=True)
class CurrentUser:
    user_id: UUID
    display_name: str
    is_admin: bool
    # Set only for a training run token: the datasets it may read, regardless of is_admin.
    dataset_scope: frozenset[UUID] | None = None


def hash_api_key(raw_key: str) -> bytes:
    return sha256(raw_key.encode("utf-8")).digest()
