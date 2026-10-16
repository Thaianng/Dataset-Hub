"""Facade mỏng compose các module data-access theo domain trong storage_api/db/.

Giữ nguyên là 1 object `DatabaseConnector` duy nhất cho caller bên ngoài
(app.py, ingest.py, annotation.py, coco_merge.py, versioning.py) — mỗi
method chỉ gọi thẳng hàm module tương ứng, không giữ logic nghiệp vụ ở đây.
`self._pool` là state instance duy nhất, truyền xuống mọi hàm module con.
"""

import hashlib
import logging
import os
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from psycopg import Connection, errors
from storage_api.errors import ConflictError
from psycopg_pool import ConnectionPool
from storage_api.revert_models import RevertLabel, RevertMember, WorkingState
from pydantic import JsonValue

from storage_api.db import asset_workspace as db_asset_workspace
from storage_api.db.asset_workspace import WorkspaceAsset
from storage_api.db import cvat as db_cvat
from storage_api.db import annotations as db_annotations
from storage_api.normalization_models import AnnotationArtifact, NormalizationImage
from storage_api.db import assets as db_assets
from storage_api.db import audit as db_audit
from storage_api.db import auth as db_auth
from storage_api.db import datasets as db_datasets
from storage_api.db import db_versioning
from storage_api.db import garbage as db_garbage
from storage_api.db import ingest_batches as db_ingest_batches
from storage_api.db import ingest_sources as db_ingest_sources
from storage_api.db import labelstudio as db_labelstudio
from storage_api.db import pii_scan as db_pii_scan
from storage_api.db import prelabel as db_prelabel
from storage_api.db import prelabel_config as db_prelabel_config
from storage_api.db import publish as db_publish
from storage_api.db import search as db_search
from storage_api.db import tasks as db_tasks
from storage_api.db import (
    upload_slots as db_upload_slots,
)
from storage_api.db.annotations import AnnotationSetPage, AnnotationSetRow
from storage_api.db.assets import BlobRow
from storage_api.db.core import require_dataset as _require_dataset
from storage_api.db.ingest_batches import (
    AliasRow,
    BatchCounters,
    BatchState,
    ImageRow,
    IngestBatchItemRow,
    QuarantineRow,
)
from storage_api.db.search import SearchPage, SearchRow
from storage_api.models import (
    PendingVersionReviews,
    VersionReviewRequest,
    AnnotationCommitRequest,
    AnnotationSetSearchRequest,
    DatasetCreateRequest,
    DatasetSearchRequest,
    DatasetUpdateRequest,
    SearchRequest,
    StatsResponse,
    VersionSelector,
)
from storage_api.prelabel_coco import PrelabelResponseSchema
from storage_api.settings import Settings
from storage_api.auth import CurrentUser

# Re-export cho caller ngoài (app.py, ingest.py, annotation.py, coco_merge.py,
# versioning.py) — giữ đúng `from storage_api.database import X` như trước
# khi tách, không caller nào phải đổi import.
__all__ = [
    "AliasRow",
    "AnnotationSetPage",
    "AnnotationSetRow",
    "BatchCounters",
    "BatchState",
    "BlobRow",
    "DatabaseConnector",
    "ImageRow",
    "IngestBatchItemRow",
    "QuarantineRow",
    "SearchPage",
    "SearchRow",
]

logger = logging.getLogger(__name__)

SCHEMA_ADVISORY_LOCK = 731942817

# Chờ tối đa bao lâu cho MỘT lock của schema.sql. Ngắn có chủ đích: ALTER TABLE
# chỉ cần lock trong chớp mắt, nên chờ lâu nghĩa là có bên khác đang giữ — lúc
# đó bỏ và thử lại tốt hơn là xếp hàng rồi khoá vòng.
SCHEMA_LOCK_TIMEOUT_MS = 5000
SCHEMA_APPLY_ATTEMPTS = 6
SCHEMA_RETRY_DELAY_SECONDS = 1.0


class DatabaseConnector:
    def __init__(self, database_url: str, min_size: int, max_size: int) -> None:
        self._pool = ConnectionPool(
            conninfo=database_url,
            min_size=min_size,
            max_size=max_size,
            open=False,
        )

    def open(self) -> None:
        self._pool.open(wait=True, timeout=30.0)
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        with self._pool.connection() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_ADVISORY_LOCK,))
            # lock_timeout + retry: advisory lock KHÔNG đủ một mình.
            #
            # Nó đồng bộ các open() với nhau, nhưng không chặn được WORKER của
            # một process đã khởi động xong. uvicorn chạy nhiều process: A qua
            # open() rồi bật large_file_worker; B vào open() và cần
            # AccessExclusiveLock trên ingest_sources để ALTER TABLE, trong khi
            # claim_large_file_items() của A đang giữ lock đó và đợi
            # AccessShareLock trên datasets (nó JOIN hai bảng). Khoá vòng →
            # Postgres giết một bên → "Application startup failed. Exiting."
            #
            # Đã xảy ra thật và LẶP LẠI mỗi lần khởi động, không phải một lần:
            #   Process 51 waits for AccessExclusiveLock on ingest_sources;
            #   blocked by 71. Process 71 waits for AccessShareLock on datasets;
            #   blocked by 51.
            #
            # lock_timeout biến khoá vòng thành một lần chờ có hạn rồi bỏ:
            # thay vì deadlock, ALTER TABLE thất bại sạch và ta thử lại. Worker
            # bên kia chỉ giữ lock trong một truy vấn ngắn nên lượt sau đi qua.
            connection.execute(f"SET LOCAL lock_timeout = '{SCHEMA_LOCK_TIMEOUT_MS}ms'")
            self._ensure_schema(connection, schema)
            self._bootstrap_admin(connection)

    def _ensure_schema(self, connection: Connection, schema: str) -> None:
        """Apply each schema revision once while open() holds the advisory lock."""
        digest = hashlib.sha256(schema.encode("utf-8")).hexdigest()
        exists = connection.execute("SELECT to_regclass('hub_schema_revision')").fetchone()[0]
        if exists is not None:
            current = connection.execute("SELECT digest FROM hub_schema_revision WHERE singleton").fetchone()
            if current is not None and current[0] == digest:
                return
        self._apply_schema(connection, schema)
        connection.execute("""CREATE TABLE IF NOT EXISTS hub_schema_revision (
            singleton boolean PRIMARY KEY CHECK (singleton), digest text NOT NULL)""")
        connection.execute("""INSERT INTO hub_schema_revision(singleton,digest) VALUES (true,%s)
            ON CONFLICT (singleton) DO UPDATE SET digest=excluded.digest""", (digest,))

    def wait_for_schema(self, timeout_seconds: float = 120.0) -> None:
        """Chặn cho tới khi MỌI process đã chạy xong schema.sql.

        Worker nền phải gọi hàm này trước truy vấn đầu tiên. Lý do:
        pg_advisory_xact_lock trong open() chỉ sống trong transaction đó, còn
        worker sống suốt đời process — nên không có gì đồng bộ "worker của
        process A" với "open() của process B". uvicorn chạy nhiều process, và
        khoá vòng xảy ra đúng ở khe đó:

            A: open() xong -> worker chạy -> giữ lock ingest_sources,
               đợi lock datasets  (claim_large_file_items JOIN hai bảng)
            B: open() -> ALTER TABLE cần AccessExclusiveLock ingest_sources
            -> Postgres phát hiện khoá vòng, giết B -> startup failed

        lock_timeout KHÔNG cứu được: Postgres phát hiện deadlock trong ~1 giây
        và giết ngay, không đợi hết timeout. Đã kiểm chứng bằng test tái tạo
        trên Postgres thật — retry 6 lần vẫn chết cả 6.

        Rào này CHƯA ĐỦ một mình, và điều đó đã được đo: nó chỉ chặn lúc khởi
        động, còn worker thì poll mãi mãi — một ALTER TABLE đến SAU vẫn đụng
        truy vấn lấy việc. Script tái tạo cho thấy open() vẫn chết 1/5 lần.
        Vế còn lại nằm ở claim_large_file_items(): lock_timeout để worker
        NHƯỜNG cho migration. Có đủ cả hai thì 8/8 lần open() sống.

        Giữ rào này vì nó vẫn đúng cho lần khởi động ĐẦU: worker không nên
        query khi bảng còn chưa tồn tại.
        """
        deadline = time.monotonic() + timeout_seconds
        while True:
            with self._pool.connection() as connection:
                row = connection.execute(
                    "SELECT pg_try_advisory_xact_lock(%s)", (SCHEMA_ADVISORY_LOCK,)
                ).fetchone()
                if row and row[0]:
                    return
            if time.monotonic() > deadline:
                raise RuntimeError(
                    "schema chưa sẵn sàng sau "
                    f"{timeout_seconds}s; worker không thể khởi động an toàn"
                )
            time.sleep(SCHEMA_RETRY_DELAY_SECONDS)

    def _apply_schema(self, connection: Any, schema: str) -> None:
        """Chạy schema.sql, thử lại khi bị chặn bởi lock của process khác.

        Chỉ thử lại LockNotAvailable/DeadlockDetected — đó là các lỗi do tranh
        chấp, tự hết khi bên kia nhả. Mọi lỗi khác (SQL sai, ràng buộc hỏng)
        phải nổ ngay: thử lại một lệnh sai chỉ làm chậm việc phát hiện.
        """
        for attempt in range(1, SCHEMA_APPLY_ATTEMPTS + 1):
            try:
                connection.execute(schema)
                return
            except (errors.LockNotAvailable, errors.DeadlockDetected):
                if attempt == SCHEMA_APPLY_ATTEMPTS:
                    raise
                connection.rollback()
                connection.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_ADVISORY_LOCK,))
                connection.execute(f"SET LOCAL lock_timeout = '{SCHEMA_LOCK_TIMEOUT_MS}ms'")
                logger.warning(
                    "schema bị chặn bởi lock, thử lại %s/%s",
                    attempt, SCHEMA_APPLY_ATTEMPTS,
                )
                time.sleep(SCHEMA_RETRY_DELAY_SECONDS * attempt)

    def _bootstrap_admin(self, connection: Any) -> None:
        """Admin đầu tiên: chicken-and-egg (chưa có ai gọi API tạo user được),
        nên bootstrap qua biến môi trường thay vì endpoint HTTP không xác thực
        (một endpoint "/bootstrap" mở là lỗ hổng còn tệ hơn). Bỏ qua im lặng
        nếu 2 biến chưa set — cho phép mọi môi trường (test, dev cũ) khởi động
        bình thường mà không bắt buộc phải có admin ngay. Cùng advisory lock
        với schema.sql, idempotent qua ON CONFLICT nên chạy lại mỗi lần khởi
        động không sinh thêm dòng."""
        display_name = os.environ.get("BOOTSTRAP_ADMIN_DISPLAY_NAME")
        key_hash_hex = os.environ.get("BOOTSTRAP_ADMIN_API_KEY_HASH_HEX")
        if not display_name or not key_hash_hex:
            return
        connection.execute(
            """
            INSERT INTO users (user_id, display_name, api_key_hash, is_admin)
            VALUES (gen_random_uuid(), %s, decode(%s, 'hex'), TRUE)
            ON CONFLICT (display_name) DO NOTHING
            """,
            (display_name, key_hash_hex),
        )

    def close(self) -> None:
        self._pool.close()

    def comparison_connection(self) -> AbstractContextManager[Connection]:
        return self._pool.connection()

    def image_identities(self, dataset_id: UUID) -> dict[str, str]:
        from storage_api.db.workspace_updates import image_identities
        return image_identities(self._pool, dataset_id)

    def workspace_content_revision(self, dataset_id: UUID) -> int:
        with self._pool.connection() as connection:
            row = connection.execute("SELECT working_content_revision FROM datasets WHERE dataset_id=%s", (dataset_id,)).fetchone()
        if row is None:
            raise ConflictError(f"Dataset disappeared: dataset_id={dataset_id}")
        return int(row[0])

    def store_workspace_update(self, update_id: UUID, dataset_id: UUID, payload: dict[str, JsonValue], generation: int, revision: int) -> None:
        from storage_api.db.workspace_updates import store_update
        store_update(self._pool, update_id, dataset_id, payload, generation, revision)

    def read_workspace_update(self, update_id: UUID, dataset_id: UUID) -> dict[str, JsonValue] | None:
        from storage_api.db.workspace_updates import read_update
        return read_update(self._pool, update_id, dataset_id)

    def finish_workspace_update(self, update_id: UUID, dataset_id: UUID, actor: UUID) -> None:
        from storage_api.db.workspace_updates import finish_update
        finish_update(self._pool, update_id, dataset_id, actor)

    def working_state(self, dataset_id: UUID) -> WorkingState:
        from storage_api.db.revert import working_state
        return working_state(self._pool, dataset_id)

    def begin_revert(self, dataset_id: UUID, version: str, generation: int) -> None:
        from storage_api.db.revert import begin_revert
        begin_revert(self._pool, dataset_id, version, generation)

    def replace_workspace(self, dataset_id: UUID, version: str, members: list[RevertMember], labels: list[RevertLabel], actor: str) -> None:
        from storage_api.db.revert import replace_workspace
        replace_workspace(self._pool, dataset_id, version, members, labels, actor)

    def finish_revert(self, dataset_id: UUID, version: str, actor_id: UUID) -> WorkingState:
        from storage_api.db.revert import finish_revert
        return finish_revert(self._pool, dataset_id, version, actor_id)

    def check(self) -> None:
        with self._pool.connection() as connection:
            row = connection.execute("SELECT 1").fetchone()
        if row != (1,):
            raise RuntimeError(f"PostgreSQL health query returned unexpected row: row={row!r}")

    def require_dataset(self, dataset_id: UUID) -> None:
        return _require_dataset(self._pool, dataset_id)

    # ── Danh tính gọi API ────────────────────────────────────────────────────
    def cvat_revert_tasks(self, dataset_id: UUID) -> list[db_cvat.CVATTaskRow]:
        return db_cvat.revert_tasks(self._pool, dataset_id)

    def cvat_tasks(self, dataset_id: UUID) -> list[db_cvat.CVATTaskRow]:
        return db_cvat.list_tasks(self._pool, dataset_id)

    def all_cvat_task_ids(self) -> list[int]:
        return db_cvat.all_task_ids(self._pool)

    def cvat_task_datasets(self, task_ids: list[int]) -> dict[int, db_cvat.CVATTaskDataset]:
        return db_cvat.task_datasets(self._pool, task_ids)

    def wait_for_dataset_version_lock(self, dataset_id: UUID, timeout_seconds: float) -> Connection:
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            lock = self.try_acquire_dataset_version_lock(dataset_id)
            if lock is not None:
                return lock
            time.sleep(0.2)
        raise ConflictError(f"Dataset {dataset_id} is still synchronizing or creating a version after {timeout_seconds}s; retry when it finishes")

    def cvat_sync_datasets(self) -> list[UUID]:
        return db_cvat.sync_datasets(self._pool)

    def cvat_task_dataset(self, task_id: int) -> UUID | None:
        return db_cvat.task_dataset(self._pool, task_id)

    def cvat_review_counts(self, dataset_id: UUID) -> tuple[int, int]:
        return db_cvat.review_counts(self._pool, dataset_id)

    def cvat_job_sync(self, task_id: int) -> list[db_cvat.CVATJobSync]:
        return db_cvat.job_sync(self._pool, task_id)

    def finish_cvat_job_sync(self, job_id: int, task_id: int, revision: str, approved: bool, annotation_set_id: UUID, assets: list[bytes]) -> None:
        db_cvat.finish_job_sync(self._pool, job_id, task_id, revision, approved, annotation_set_id, assets)

    def finish_cvat_sync(self, task_id: int, revision: str) -> None:
        db_cvat.finish_sync(self._pool, task_id, revision)

    def fail_cvat_sync(self, task_id: int, error: str) -> None:
        db_cvat.fail_sync(self._pool, task_id, error)

    def cvat_project(self, dataset_id: UUID) -> db_cvat.CVATProjectRow | None:
        return db_cvat.project(self._pool, dataset_id)

    def cvat_project_dataset(self, project_id: int) -> UUID | None:
        return db_cvat.project_dataset(self._pool, project_id)

    def create_cvat_project(self, dataset_id: UUID, project_id: int) -> db_cvat.CVATProjectRow:
        return db_cvat.create_project(self._pool, dataset_id, project_id)

    def delete_cvat_project_mapping(self, dataset_id: UUID) -> bool:
        return db_cvat.delete_project_mapping(self._pool, dataset_id)

    def delete_cvat_task_mapping(self, task_id: int) -> bool:
        return db_cvat.delete_task_mapping(self._pool, task_id)

    def delete_cvat_assignment_mappings(self, dataset_id: UUID) -> tuple[int, bool]:
        return db_cvat.delete_assignment_mappings(self._pool, dataset_id)

    def cvat_assignment_deletion(self, dataset_id: UUID) -> str | None:
        with self._pool.connection() as connection:
            row = connection.execute("SELECT phase FROM cvat_assignment_deletions WHERE dataset_id=%s", (dataset_id,)).fetchone()
        return row[0] if row else None

    def cvat_project_access(self, user_id: UUID) -> list[db_cvat.CVATProjectAccess]:
        return db_cvat.project_access(self._pool, user_id)

    def cvat_task_access(self, user_id: UUID) -> list[db_cvat.CVATTaskAccess]:
        return db_cvat.task_access(self._pool, user_id)

    def cvat_pending_assets(self, dataset_id: UUID, task: str, limit: int) -> list[bytes]:
        return db_cvat.pending_assets(self._pool, dataset_id, task, limit)

    def cvat_balanced_pending_assets(self, dataset_id: UUID, task: str, remaining_jobs: int) -> list[bytes]:
        return db_cvat.balanced_pending_assets(self._pool, dataset_id, task, remaining_jobs)

    def create_cvat_task(self, task_id: int, dataset_id: UUID, task: str, title: str, actor: str, hashes: list[bytes], label_tasks: list[str]) -> None:
        db_cvat.create_task(self._pool, task_id, dataset_id, task, title, actor, hashes, label_tasks)

    def cvat_task_assets(self, task_id: int) -> list[bytes]:
        return db_cvat.task_assets(self._pool, task_id)

    def set_cvat_request(self, task_id: int, request_id: str) -> None:
        db_cvat.set_request(self._pool, task_id, request_id)

    def finish_cvat_upload(self, task_id: int) -> None:
        db_cvat.finish_upload(self._pool, task_id)

    def finish_cvat_checkpoint(self, task_id: int, annotation_set_id: UUID) -> None:
        db_cvat.finish_checkpoint(self._pool, task_id, annotation_set_id)

    def cvat_user_id(self, user_id: UUID) -> int | None:
        return db_cvat.user_id(self._pool, user_id)

    def resolve_api_key(self, key_hash: bytes) -> dict[str, Any] | None:
        return db_auth.resolve_api_key(self._pool, key_hash)

    def resolve_cvat_user(self, cvat_user_id: int) -> CurrentUser | None:
        return db_auth.resolve_cvat_user(self._pool, cvat_user_id)

    def link_cvat_user(self, user_id: UUID, cvat_user_id: int) -> None:
        db_auth.link_cvat_user(self._pool, user_id, cvat_user_id)

    def setup_password_login(self, user_id: UUID, username: str, password: str, email: str) -> None:
        db_auth.setup_password_login(self._pool, user_id, username, password, email)

    def create_user(
        self, user_id: UUID, display_name: str, api_key_hash: bytes, is_admin: bool
    ) -> None:
        return db_auth.create_user(self._pool, user_id, display_name, api_key_hash, is_admin)

    def create_linked_user(self, user_id: UUID, display_name: str, api_key_hash: bytes, is_admin: bool, cvat_user_id: int) -> None:
        db_auth.create_linked_user(self._pool, user_id, display_name, api_key_hash, is_admin, cvat_user_id)

    def create_password_user(self, user_id: UUID, display_name: str, api_key_hash: bytes,
                             is_admin: bool, username: str, password: str, email: str, is_annotator: bool) -> None:
        db_auth.create_password_user(self._pool, user_id, display_name, api_key_hash, is_admin, username, password, email, is_annotator)

    def is_annotator(self, user_id: UUID) -> bool:
        return db_auth.is_annotator(self._pool, user_id)

    def annotator_ids(self) -> list[int]:
        return db_auth.annotator_ids(self._pool)

    def list_users(self) -> list[db_auth.AdminUserRow]:
        return db_auth.list_users(self._pool)

    def rotate_api_key(self, user_id: UUID, key_hash: bytes) -> CurrentUser:
        return db_auth.rotate_api_key(self._pool, user_id, key_hash)

    def update_user(
        self, user_id: UUID, display_name: str | None, is_admin: bool | None, is_annotator: bool | None
    ) -> None:
        return db_auth.update_user(self._pool, user_id, display_name, is_admin, is_annotator)

    def disable_user(self, user_id: UUID, recipient_id: UUID) -> None:
        return db_auth.disable_user(self._pool, user_id, recipient_id)

    def user_can_read_blob(self, content_sha256: bytes, user_id: UUID) -> bool:
        return db_auth.user_can_read_blob(self._pool, content_sha256, user_id)

    # ── Hàng đợi upload ──────────────────────────────────────────────────────
    def acquire_upload_slot(self, slot_id: UUID, max_concurrent: int) -> None:
        return db_upload_slots.acquire_upload_slot(self._pool, slot_id, max_concurrent)

    def release_upload_slot(self, slot_id: UUID) -> None:
        return db_upload_slots.release_upload_slot(self._pool, slot_id)

    # ── Metadata mức bộ dữ liệu ────────────────────────────────────────────────
    def create_dataset(self, request: DatasetCreateRequest, owner_id: UUID) -> None:
        return db_datasets.create_dataset(self._pool, request, owner_id)

    def update_dataset(self, dataset_id: UUID, request: DatasetUpdateRequest, actor_id: UUID | None) -> None:
        return db_datasets.update_dataset(self._pool, dataset_id, request, actor_id)

    def trash_dataset(self, dataset_id: UUID) -> dict[str, Any]:
        return db_datasets.trash_dataset(self._pool, dataset_id)

    def restore_dataset(self, dataset_id: UUID) -> dict[str, Any]:
        return db_datasets.restore_dataset(self._pool, dataset_id)

    def delete_dataset(self, dataset_id: UUID) -> list[bytes]:
        return db_datasets.delete_dataset(self._pool, dataset_id)

    def dataset(self, dataset_id: UUID) -> dict[str, Any] | None:
        return db_datasets.dataset(self._pool, dataset_id)

    def dataset_access(self, dataset_id: UUID) -> dict[str, Any] | None:
        return db_datasets.dataset_access(self._pool, dataset_id)

    def search_datasets(
        self, request: DatasetSearchRequest, requester_id: UUID | None
    ) -> tuple[list[dict[str, Any]], int]:
        return db_datasets.search_datasets(self._pool, request, requester_id)

    def dataset_activity(
        self, dataset_id: UUID, limit: int, offset: int
    ) -> tuple[list[dict[str, Any]], int]:
        return db_datasets.dataset_activity(self._pool, dataset_id, limit, offset)

    def resolve_user_id(self, display_name: str) -> UUID:
        return db_datasets.resolve_user_id(self._pool, display_name)

    def dataset_member_role(self, dataset_id: UUID, user_id: UUID) -> str | None:
        return db_datasets.dataset_member_role(self._pool, dataset_id, user_id)

    def list_dataset_members(self, dataset_id: UUID) -> list[dict[str, Any]]:
        return db_datasets.list_dataset_members(self._pool, dataset_id)

    def upsert_dataset_member(
        self, dataset_id: UUID, user_id: UUID, role: str, added_by: UUID
    ) -> None:
        return db_datasets.upsert_dataset_member(self._pool, dataset_id, user_id, role, added_by)

    def remove_dataset_member(self, dataset_id: UUID, user_id: UUID) -> None:
        return db_datasets.remove_dataset_member(self._pool, dataset_id, user_id)

    # ── Audit log (SEC-09/AUD-02) ────────────────────────────────────────────
    def record_audit(
        self,
        actor_id: UUID | None,
        action: str,
        dataset_id: UUID | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        return db_audit.record(self._pool, actor_id, action, dataset_id, detail)

    def dataset_audit_log(
        self, dataset_id: UUID, limit: int, offset: int
    ) -> tuple[list[dict[str, Any]], int]:
        return db_audit.list_for_dataset(self._pool, dataset_id, limit, offset)

    # ── Quy trình phê duyệt publish (GOV-10) ─────────────────────────────────
    def create_publish_request(self, dataset_id: UUID, requested_by: UUID) -> UUID:
        return db_publish.create_request(self._pool, dataset_id, requested_by)

    def list_publish_requests(self, dataset_id: UUID) -> list[dict[str, Any]]:
        return db_publish.list_for_dataset(self._pool, dataset_id)

    def review_publish_request(
        self,
        dataset_id: UUID,
        request_id: UUID,
        reviewed_by: UUID,
        approve: bool,
        note: str,
    ) -> dict[str, Any]:
        return db_publish.review_request(
            self._pool, dataset_id, request_id, reviewed_by, approve, note
        )

    # ── Từ vựng nhãn ───────────────────────────────────────────────────────────
    def task_catalog(self) -> list[dict[str, Any]]:
        return db_tasks.task_catalog(self._pool)

    def assert_task_accepts_format(self, task: str, annotation_format: str) -> None:
        return db_tasks.assert_task_accepts_format(self._pool, task, annotation_format)

    def resolve_asset_references(
        self, dataset_id: UUID, references: set[str]
    ) -> tuple[dict[str, str], list[str], int]:
        return db_assets.resolve_asset_references(self._pool, dataset_id, references)

    def annotation_reference_rows(self, dataset_id: UUID, annotation_set_id: UUID) -> list[tuple[str | None, str, str]]:
        return db_assets.annotation_reference_rows(self._pool, dataset_id, annotation_set_id)

    def normalization_images(self, hashes: list[bytes]) -> dict[str, NormalizationImage]:
        return db_assets.normalization_images(self._pool, hashes)

    # ── Nguồn ingest xa (NiFi kéo) ─────────────────────────────────────────────
    def create_source(
        self,
        source_id: UUID,
        dataset_id: UUID,
        kind: str,
        uri: str,
        source_system: str,
        created_by: str,
        items: list[tuple[str, int | None]],
        archive_indexes: set[int],
        auto_start: bool,
    ) -> None:
        return db_ingest_sources.create_source(
            self._pool, source_id, dataset_id, kind, uri, source_system, created_by, items,
            archive_indexes, auto_start,
        )

    def source_items(
        self, source_id: UUID, limit: int, offset: int, only: str = "all"
    ) -> dict[str, Any]:
        return db_ingest_sources.source_items(self._pool, source_id, limit, offset, only)

    def set_source_item_selection(
        self,
        source_id: UUID,
        excluded: bool,
        item_indexes: list[int] | None = None,
        match_glob: str | None = None,
    ) -> int:
        return db_ingest_sources.set_source_item_selection(
            self._pool, source_id, excluded, item_indexes, match_glob
        )

    def start_source(self, source_id: UUID) -> dict[str, Any] | None:
        return db_ingest_sources.start_source(self._pool, source_id)

    def discard_source(self, source_id: UUID) -> bool:
        return db_ingest_sources.discard_source(self._pool, source_id)

    def claim_source_items(self, limit: int) -> list[dict[str, Any]]:
        return db_ingest_sources.claim_source_items(self._pool, limit)

    # ── Đường file lớn (large_file_worker, không đi qua NiFi) ────────────────
    def try_acquire_large_file_worker_lock(self) -> Any | None:
        return db_ingest_sources.try_acquire_large_file_worker_lock(self._pool)

    def release_large_file_worker_lock(self, connection: Any) -> None:
        return db_ingest_sources.release_large_file_worker_lock(self._pool, connection)

    def claim_large_file_items(self, limit: int) -> list[dict[str, Any]]:
        return db_ingest_sources.claim_large_file_items(self._pool, limit)

    def record_large_file_progress(
        self, source_id: UUID, item_index: int, bytes_done: int
    ) -> None:
        return db_ingest_sources.record_large_file_progress(
            self._pool, source_id, item_index, bytes_done
        )

    def mark_unpack_started(self, source_id: UUID, item_index: int) -> None:
        return db_ingest_sources.mark_unpack_started(self._pool, source_id, item_index)

    def record_unpack_progress(self, source_id: UUID, item_index: int, images: int) -> None:
        return db_ingest_sources.record_unpack_progress(
            self._pool, source_id, item_index, images
        )

    def archive_image_paths(self, dataset_id: UUID) -> set[str]:
        return db_assets.archive_image_paths(self._pool, dataset_id)

    def release_source_item_claim(self, source_id: UUID, item_index: int) -> None:
        return db_ingest_sources.release_source_item_claim(self._pool, source_id, item_index)

    def abandon_exhausted_source_items(self) -> list[UUID]:
        return db_ingest_sources.abandon_exhausted_source_items(self._pool)

    def mark_source_item_landed(self, source_id: UUID, item_index: int) -> dict[str, Any] | None:
        return db_ingest_sources.mark_source_item_landed(self._pool, source_id, item_index)

    def mark_source_item_quarantined(
        self, source_id: UUID, item_index: int, reason: str
    ) -> dict[str, Any] | None:
        return db_ingest_sources.mark_source_item_quarantined(
            self._pool, source_id, item_index, reason
        )

    def sources(self, dataset_id: UUID) -> list[dict[str, Any]]:
        return db_ingest_sources.sources(self._pool, dataset_id)

    def cancel_source(self, source_id: UUID) -> dict[str, Any] | None:
        return db_ingest_sources.cancel_source(self._pool, source_id)

    # ── Thu gom rác CAS (scripts/collect_garbage.py) ──────────────────────────
    def pinned_snapshot_ids(self) -> set[int]:
        return db_garbage.pinned_snapshot_ids(self._pool)

    def live_dataset_ids(self) -> set[str]:
        return db_garbage.live_dataset_ids(self._pool)

    def unreferenced_blobs(self, grace_hours: int) -> list[dict[str, Any]]:
        return db_garbage.unreferenced_blobs(self._pool, grace_hours)

    def unreferenced_blobs_among(self, hashes: list[bytes]) -> list[dict[str, Any]]:
        return db_garbage.unreferenced_blobs_among(self._pool, hashes)

    def delete_unreferenced_blobs(self, hashes: list[bytes]) -> list[str]:
        return db_garbage.delete_unreferenced_blobs(self._pool, hashes)

    def known_blob_keys(self) -> set[str]:
        return db_garbage.known_blob_keys(self._pool)

    def count_dangling_quarantine_keys(
        self, existing_keys: set[str], min_age_hours: int
    ) -> int:
        return db_garbage.count_dangling_quarantine_keys(
            self._pool, existing_keys, min_age_hours
        )

    def clear_dangling_quarantine_keys(
        self, existing_keys: set[str], min_age_hours: int
    ) -> int:
        return db_garbage.clear_dangling_quarantine_keys(
            self._pool, existing_keys, min_age_hours
        )

    def blob_kind(self, content_sha256: bytes) -> str | None:
        return db_assets.blob_kind(self._pool, content_sha256)

    def blob(self, content_sha256: bytes) -> BlobRow | None:
        return db_assets.blob(self._pool, content_sha256)

    def active_dataset_image_hashes(
        self,
        dataset_id: UUID,
        content_hashes: list[bytes],
    ) -> set[bytes]:
        return db_assets.active_dataset_image_hashes(self._pool, dataset_id, content_hashes)

    def asset_reference_names(
        self,
        dataset_id: UUID,
        content_hashes: list[bytes],
    ) -> set[str]:
        return db_assets.asset_reference_names(self._pool, dataset_id, content_hashes)

    def active_alias_ids_by_name(
        self, dataset_id: UUID, names: set[str]
    ) -> dict[str, list[UUID]]:
        return db_assets.active_alias_ids_by_name(self._pool, dataset_id, names)

    def active_sibling_annotation_set(
        self, dataset_id: UUID, task: str, original_name: str
    ) -> UUID | None:
        return db_annotations.active_sibling_annotation_set(
            self._pool, dataset_id, task, original_name
        )

    def annotation_set(self, annotation_set_id: UUID) -> AnnotationSetRow | None:
        return db_annotations.annotation_set(self._pool, annotation_set_id)

    def annotation_set_metadata(
        self, annotation_set_id: UUID
    ) -> AnnotationSetRow | None:
        return db_annotations.annotation_set_metadata(self._pool, annotation_set_id)

    def latest_coco_annotation_set_location(
        self, dataset_id: UUID, task: str
    ) -> tuple[str, str] | None:
        return db_annotations.latest_coco_annotation_set_location(self._pool, dataset_id, task)

    def active_coco_annotation_set_locations(
        self, dataset_id: UUID, task: str
    ) -> list[tuple[str, str]]:
        return db_annotations.active_coco_annotation_set_locations(
            self._pool, dataset_id, task
        )

    def annotation_sets_snapshot(
        self, annotation_set_ids: list[UUID]
    ) -> dict[str, dict[str, JsonValue]]:
        return db_annotations.annotation_sets_snapshot(self._pool, annotation_set_ids)

    def search_annotation_sets(
        self,
        request: AnnotationSetSearchRequest,
    ) -> AnnotationSetPage:
        return db_annotations.search_annotation_sets(self._pool, request)

    def active_annotation_asset_count(
        self,
        dataset_id: UUID,
        task: str,
        annotation_format: str,
    ) -> int:
        return db_annotations.active_annotation_asset_count(
            self._pool, dataset_id, task, annotation_format
        )

    def commit_annotation_set(
        self,
        request: AnnotationCommitRequest,
        content_sha256: bytes,
        s3_bucket: str,
        s3_key: str,
        size_bytes: int,
        assets: list[bytes],
        review_status: str,
    ) -> None:
        return db_annotations.commit_annotation_set(
            self._pool, request, content_sha256, s3_bucket, s3_key, size_bytes, assets,
            review_status,
        )

    def commit_annotation_artifacts(self, artifacts: list[AnnotationArtifact]) -> None:
        db_annotations.commit_annotation_artifacts(self._pool,artifacts)

    def review_annotation_set(
        self, annotation_set_id: UUID, decision: str, reviewed_by: str
    ) -> AnnotationSetRow | None:
        return db_annotations.review_annotation_set(
            self._pool, annotation_set_id, decision, reviewed_by
        )

    # ── Sổ lô ingest ───────────────────────────────────────────────────────────
    def acquire_batch_lock(self, batch_id: str):
        """Context manager giữ một connection khoá theo batch_id xuyên suốt
        một request commit — xem db/ingest_batches.py::acquire_batch_lock
        để biết lý do (race condition đã xác nhận bằng test tái tạo thật).
        Dùng cùng với batch_state_on_connection/begin_batch_on_connection/
        commit_batch_on_connection/fail_batch_on_connection bên dưới."""
        return db_ingest_batches.acquire_batch_lock(self._pool, batch_id)

    def batch_state_on_connection(self, connection, batch_id: str) -> BatchState | None:
        return db_ingest_batches.batch_state_on_connection(connection, batch_id)

    def begin_batch_on_connection(
        self, connection, batch_id: str, dataset_id: UUID, source_system: str
    ) -> None:
        return db_ingest_batches.begin_batch_on_connection(
            connection, batch_id, dataset_id, source_system
        )

    def fail_batch_on_connection(self, connection, batch_id: str, message: str) -> None:
        return db_ingest_batches.fail_batch_on_connection(connection, batch_id, message)

    def commit_batch_on_connection(
        self,
        connection,
        batch_id: str,
        images: list[ImageRow],
        aliases: list[AliasRow],
        quarantined: list[QuarantineRow],
        batch_items: list[IngestBatchItemRow],
        counters: BatchCounters,
        supersede_pairs: list[tuple[UUID, UUID]] | None = None,
    ) -> None:
        return db_ingest_batches.commit_batch_on_connection(
            connection,
            batch_id,
            images,
            aliases,
            quarantined,
            batch_items,
            counters,
            supersede_pairs,
        )

    def batch_state(self, batch_id: str) -> BatchState | None:
        return db_ingest_batches.batch_state(self._pool, batch_id)

    def batch_items(self, batch_id: str) -> list[IngestBatchItemRow]:
        return db_ingest_batches.batch_items(self._pool, batch_id)

    def begin_batch(self, batch_id: str, dataset_id: UUID, source_system: str) -> None:
        return db_ingest_batches.begin_batch(self._pool, batch_id, dataset_id, source_system)

    def fail_batch(self, batch_id: str, message: str) -> None:
        return db_ingest_batches.fail_batch(self._pool, batch_id, message)

    def blob_kinds(self, hashes: list[bytes]) -> dict[bytes, str]:
        return db_assets.blob_kinds(self._pool, hashes)

    def commit_batch(
        self,
        batch_id: str,
        images: list[ImageRow],
        aliases: list[AliasRow],
        quarantined: list[QuarantineRow],
        batch_items: list[IngestBatchItemRow],
        counters: BatchCounters,
        supersede_pairs: list[tuple[UUID, UUID]] | None = None,
    ) -> None:
        return db_ingest_batches.commit_batch(
            self._pool,
            batch_id,
            images,
            aliases,
            quarantined,
            batch_items,
            counters,
            supersede_pairs,
        )

    # ── Query ──────────────────────────────────────────────────────────────────
    def search(self, request: SearchRequest) -> SearchPage:
        return db_search.search(self._pool, request)

    def aliases_by_content(
        self, dataset_id: UUID, content_hashes: list[bytes]
    ) -> list[SearchRow]:
        return db_search.aliases_by_content(self._pool, dataset_id, content_hashes)

    def image(self, content_hash: bytes) -> dict[str, Any] | None:
        return db_search.image(self._pool, content_hash)

    def stats(self) -> StatsResponse:
        return db_search.stats(self._pool)

    # ── Đóng gói version ───────────────────────────────────────────────────────
    def sequence_watermark(self) -> int:
        return db_versioning.sequence_watermark(self._pool)

    def stream_members(
        self, selector: VersionSelector, watermark: int, chunk_size: int
    ) -> Iterator[list[tuple[int, bytes, list[UUID], str | None]]]:
        return db_versioning.stream_members(self._pool, selector, watermark, chunk_size)

    def stream_members_for_annotation_set(
        self, selector: VersionSelector, watermark: int, annotation_set_id: UUID, chunk_size: int
    ) -> Iterator[list[tuple[int, bytes, list[UUID], str | None]]]:
        return db_versioning.stream_members_for_annotation_set(
            self._pool, selector, watermark, annotation_set_id, chunk_size
        )

    def insert_version(
        self,
        dataset_name: str,
        dataset_version: str,
        manifest_uri: str,
        members_uri: str,
        manifest_sha256: bytes,
        content_digest: bytes,
        member_count: int,
        seq_watermark: int,
        split_counts: dict[str, int],
        selector: dict[str, Any],
        created_by: str,
        dataset_id: UUID,
        members_snapshot_id: int,
        snapshot_tag: str,
        pending_annotation_sets: int,
    ) -> None:
        return db_versioning.insert_version(
            self._pool,
            dataset_name,
            dataset_version,
            manifest_uri,
            members_uri,
            manifest_sha256,
            content_digest,
            member_count,
            seq_watermark,
            split_counts,
            selector,
            created_by,
            dataset_id,
            members_snapshot_id,
            snapshot_tag,
            pending_annotation_sets,
        )

    def version(self, dataset_name: str, dataset_version: str) -> dict[str, Any] | None:
        return db_versioning.version(self._pool, dataset_name, dataset_version)

    def version_by_dataset(
        self, dataset_id: UUID, dataset_version: str
    ) -> dict[str, Any] | None:
        return db_versioning.version_by_dataset(self._pool, dataset_id, dataset_version)

    def versions_by_dataset(self, dataset_id: UUID) -> list[dict[str, Any]]:
        return db_versioning.versions_by_dataset(self._pool, dataset_id)

    def versions(self, dataset_name: str) -> list[dict[str, Any]]:
        return db_versioning.versions(self._pool, dataset_name)

    def workspace_assets(self, dataset_id: UUID, hashes: list[str]) -> list[WorkspaceAsset]:
        return db_asset_workspace.workspace_assets(self._pool, dataset_id, hashes)

    def annotation_contains_asset(self, dataset_id: UUID, annotation_set_id: UUID, content_hash: str) -> bool:
        return db_asset_workspace.annotation_contains_asset(self._pool, dataset_id, annotation_set_id, content_hash)

    def pending_version_reviews(self, offset: int, limit: int) -> PendingVersionReviews:
        return db_versioning.pending_version_reviews(self._pool, offset, limit)

    def review_version(self, dataset_id: UUID, dataset_version: str, actor_id: UUID,
                       actor_name: str, request: "VersionReviewRequest") -> None:
        return db_versioning.review_version(self._pool, dataset_id, dataset_version, actor_id, actor_name, request)

    # ── Prelabel runs (IDP-Prelabel-Pipeline) ───────────────────────────────────
    def try_acquire_prelabel_worker_lock(self) -> Any | None:
        return db_prelabel.try_acquire_worker_lock(self._pool)

    def release_prelabel_worker_lock(self, connection: Any) -> None:
        return db_prelabel.release_worker_lock(self._pool, connection)

    def create_prelabel_run(
        self,
        run_id: UUID,
        dataset_id: UUID,
        created_by: str,
        images: list[tuple[str, str, int, int]],
    ) -> None:
        return db_prelabel.create_prelabel_run(self._pool, run_id, dataset_id, created_by, images)

    def active_prelabel_run_for_dataset(self, dataset_id: UUID) -> dict[str, Any] | None:
        return db_prelabel.active_prelabel_run_for_dataset(self._pool, dataset_id)

    def prelabel_run(self, run_id: UUID) -> dict[str, Any] | None:
        return db_prelabel.prelabel_run(self._pool, run_id)

    def prelabel_runs(self, dataset_id: UUID) -> list[dict[str, Any]]:
        return db_prelabel.prelabel_runs(self._pool, dataset_id)

    def claim_next_running_prelabel_run(self) -> dict[str, Any] | None:
        return db_prelabel.claim_next_running_prelabel_run(self._pool)

    def claim_prelabel_items(
        self, run_id: UUID, limit: int, claim_timeout_seconds: float
    ) -> list[dict[str, Any]]:
        return db_prelabel.claim_prelabel_items(self._pool, run_id, limit, claim_timeout_seconds)

    def attach_prelabel_session(
        self, run_id: UUID, content_sha256: str, session_id: str
    ) -> bool:
        return db_prelabel.attach_prelabel_session(
            self._pool, run_id, content_sha256, session_id
        )

    def cancel_prelabel_run(self, run_id: UUID, cancelled_by: str) -> list[str] | None:
        return db_prelabel.cancel_prelabel_run(self._pool, run_id, cancelled_by)

    def pause_prelabel_run(self, run_id: UUID) -> bool:
        return db_prelabel.pause_prelabel_run(self._pool, run_id)

    def resume_prelabel_run(self, run_id: UUID) -> bool:
        return db_prelabel.resume_prelabel_run(self._pool, run_id)

    def link_prelabel_release(self, run_id: UUID, dataset_version: str) -> bool:
        return db_prelabel.link_prelabel_release(self._pool, run_id, dataset_version)

    def mark_prelabel_item_done(
        self, run_id: UUID, content_sha256: str, session_id: str, result_landing_key: str
    ) -> None:
        return db_prelabel.mark_prelabel_item_done(
            self._pool, run_id, content_sha256, session_id, result_landing_key
        )

    def mark_prelabel_item_failed(self, run_id: UUID, content_sha256: str, error: str) -> None:
        return db_prelabel.mark_prelabel_item_failed(self._pool, run_id, content_sha256, error)

    def prelabel_run_fully_resolved(self, run_id: UUID) -> bool:
        return db_prelabel.prelabel_run_fully_resolved(self._pool, run_id)

    def done_prelabel_items(self, run_id: UUID) -> list[dict[str, Any]]:
        return db_prelabel.done_prelabel_items(self._pool, run_id)

    def mark_prelabel_run_merging(self, run_id: UUID) -> bool:
        return db_prelabel.mark_prelabel_run_merging(self._pool, run_id)

    def finish_prelabel_run(
        self,
        run_id: UUID,
        status: str,
        annotation_set_id: UUID | None,
        dataset_version: str | None,
        error_msg: str | None,
    ) -> None:
        return db_prelabel.finish_prelabel_run(
            self._pool, run_id, status, annotation_set_id, dataset_version, error_msg
        )

    # ── Label Studio — phân mảnh project + hàng đợi sync (db/labelstudio.py) ──
    def create_labelstudio_project(
        self,
        project_id: int,
        dataset_id: UUID,
        task: str,
        created_by: str,
        shard_index: int,
        title: str,
    ) -> None:
        return db_labelstudio.create_labelstudio_project(
            self._pool, project_id, dataset_id, task, created_by, shard_index, title
        )

    def labelstudio_project(self, project_id: int) -> dict[str, Any] | None:
        return db_labelstudio.labelstudio_project(self._pool, project_id)

    def labelstudio_project_dataset_id(self, project_id: int) -> UUID | None:
        return db_labelstudio.labelstudio_project_dataset_id(self._pool, project_id)

    def list_labelstudio_projects(
        self, dataset_id: UUID, task: str | None = None
    ) -> list[dict[str, Any]]:
        return db_labelstudio.list_labelstudio_projects(self._pool, dataset_id, task)

    def set_labelstudio_project_webhook(self, project_id: int, webhook_id: int) -> None:
        return db_labelstudio.set_project_webhook(self._pool, project_id, webhook_id)

    def labelstudio_open_shard(self, dataset_id: UUID, task: str) -> dict[str, Any] | None:
        return db_labelstudio.open_shard(self._pool, dataset_id, task)

    def labelstudio_next_shard_index(self, dataset_id: UUID, task: str) -> int:
        return db_labelstudio.next_shard_index(self._pool, dataset_id, task)

    def labelstudio_unassigned_image_hashes(
        self, dataset_id: UUID, task: str, limit: int
    ) -> list[bytes]:
        return db_labelstudio.unassigned_dataset_image_hashes(
            self._pool, dataset_id, task, limit
        )

    def assign_labelstudio_project_assets(
        self, project_id: int, content_hashes: list[bytes]
    ) -> None:
        return db_labelstudio.assign_project_assets(self._pool, project_id, content_hashes)

    def labelstudio_project_asset_hashes(self, project_id: int) -> list[bytes]:
        return db_labelstudio.project_asset_hashes(self._pool, project_id)

    def image_dimensions(self, content_hashes: list[bytes]) -> dict[str, tuple[int, int]]:
        return db_labelstudio.image_dimensions(self._pool, content_hashes)

    def request_labelstudio_sync(self, project_id: int, moment: datetime) -> None:
        return db_labelstudio.request_sync(self._pool, project_id, moment)

    def finish_labelstudio_sync(
        self,
        project_id: int,
        claimed_request_at: datetime,
        moment: datetime,
        annotation_set_id: UUID | None,
        error: str | None,
    ) -> None:
        return db_labelstudio.finish_sync(
            self._pool, project_id, claimed_request_at, moment, annotation_set_id, error
        )

    def try_acquire_dataset_version_lock(self, dataset_id: UUID) -> Any | None:
        return db_labelstudio.try_acquire_checkpoint_lock(self._pool, dataset_id)

    def release_dataset_version_lock(self, connection: Any, dataset_id: UUID) -> None:
        return db_labelstudio.release_checkpoint_lock(self._pool, connection, dataset_id)

    def set_labelstudio_project_error(self, project_id: int, error: str | None) -> None:
        return db_labelstudio.set_project_error(self._pool, project_id, error)

    def delete_labelstudio_project(self, project_id: int) -> None:
        return db_labelstudio.delete_labelstudio_project(self._pool, project_id)

    # ── Provider prelabel — cấu hình sửa qua UI admin (db/prelabel_config.py) ──
    def prelabel_config(self) -> dict[str, Any] | None:
        return db_prelabel_config.prelabel_config(self._pool)

    def prelabel_response_schema(self, fallback: PrelabelResponseSchema) -> PrelabelResponseSchema:
        return db_prelabel_config.prelabel_response_schema(self._pool, fallback)

    def seed_prelabel_config_from_settings(self, settings: Settings, updated_by: str) -> None:
        return db_prelabel_config.seed_prelabel_config_from_settings(self._pool, settings, updated_by)

    def update_prelabel_config(
        self,
        *,
        base_url: str,
        concurrency: int,
        poll_interval_seconds: float,
        submit_timeout_seconds: float,
        session_timeout_seconds: float,
        schema: PrelabelResponseSchema,
        updated_by: str,
    ) -> dict[str, Any]:
        return db_prelabel_config.update_prelabel_config(
            self._pool,
            base_url=base_url,
            concurrency=concurrency,
            poll_interval_seconds=poll_interval_seconds,
            submit_timeout_seconds=submit_timeout_seconds,
            session_timeout_seconds=session_timeout_seconds,
            schema=schema,
            updated_by=updated_by,
        )

    # ── PII scan (SEC-07) ────────────────────────────────────────────────────
    def try_acquire_pii_scan_worker_lock(self) -> Any | None:
        return db_pii_scan.try_acquire_worker_lock(self._pool)

    def release_pii_scan_worker_lock(self, connection: Any) -> None:
        return db_pii_scan.release_worker_lock(self._pool, connection)

    def create_pii_scan_run(
        self, run_id: UUID, dataset_id: UUID, created_by: UUID, images: list[tuple[str, str]]
    ) -> None:
        return db_pii_scan.create_scan_run(self._pool, run_id, dataset_id, created_by, images)

    def active_pii_scan_run_for_dataset(self, dataset_id: UUID) -> dict[str, Any] | None:
        return db_pii_scan.active_scan_run_for_dataset(self._pool, dataset_id)

    def pii_scan_run(self, run_id: UUID) -> dict[str, Any] | None:
        return db_pii_scan.scan_run(self._pool, run_id)

    def pii_scan_runs(self, dataset_id: UUID) -> list[dict[str, Any]]:
        return db_pii_scan.scan_runs(self._pool, dataset_id)

    def latest_pii_scan_result(self, dataset_id: UUID) -> dict[str, Any] | None:
        return db_pii_scan.latest_scan_result(self._pool, dataset_id)

    def claim_next_running_pii_scan_run(self) -> dict[str, Any] | None:
        return db_pii_scan.claim_next_running_scan_run(self._pool)

    def claim_pii_scan_items(self, run_id: UUID, limit: int) -> list[dict[str, Any]]:
        return db_pii_scan.claim_scan_items(self._pool, run_id, limit)

    def cancel_pii_scan_run(self, run_id: UUID, cancelled_by: str) -> None:
        return db_pii_scan.cancel_scan_run(self._pool, run_id, cancelled_by)

    def mark_pii_scan_item_done(
        self, run_id: UUID, content_sha256: str, has_pii: bool, detail: dict[str, Any]
    ) -> None:
        return db_pii_scan.mark_scan_item_done(self._pool, run_id, content_sha256, has_pii, detail)

    def mark_pii_scan_item_failed(self, run_id: UUID, content_sha256: str, error: str) -> None:
        return db_pii_scan.mark_scan_item_failed(self._pool, run_id, content_sha256, error)

    def pii_scan_run_fully_resolved(self, run_id: UUID) -> bool:
        return db_pii_scan.scan_run_fully_resolved(self._pool, run_id)

    def finish_pii_scan_run(self, run_id: UUID, status: str, error_msg: str | None) -> None:
        return db_pii_scan.finish_scan_run(self._pool, run_id, status, error_msg)

    def pii_scan_run_items(self, run_id: UUID) -> list[dict[str, Any]]:
        return db_pii_scan.scan_run_items(self._pool, run_id)
