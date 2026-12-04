"""Create one bounded task per dataset per poll, resuming persisted uploads after restart."""

import logging
import time
from threading import Event, Thread
from uuid import UUID

from django.db import close_old_connections
from fastapi import HTTPException

from storage_api.deps import StorageContext
from storage_api.errors import ConflictError
from storage_api.routers.cvat import provision_batch
from storage_api.routers.cvat_provision import ProvisionRunConfig

logger = logging.getLogger(__name__)

# One poll keeps creating tasks for a dataset this long before releasing its lock to other operations.
BATCH_SECONDS = 60
# Upper bound on batches chosen in advance by one pass over the dataset's pending images.
BATCHES_PER_POLL = 50


def advance(storage: StorageContext, dataset_id: UUID) -> None:
    database = storage.database
    # The synchronizer leaves datasets with a queued run alone, so a try-lock is enough here.
    lock = database.try_acquire_dataset_version_lock(dataset_id)
    if lock is None:
        return
    stage = "Đọc cấu hình và kiểm tra trạng thái dataset"
    try:
        with database.comparison_connection() as connection:
            row = connection.execute("""SELECT r.configuration,r.cvat_user_id,r.actor,d.slug
                FROM cvat_provision_runs r JOIN datasets d USING(dataset_id)
                WHERE dataset_id=%s AND r.state='queued'""", (dataset_id,)).fetchone()
        if row is None:
            return
        if database.cvat_assignment_deletion(dataset_id) is not None or database.working_state(dataset_id).reverting_to is not None:
            raise ConflictError("Dataset is being deleted or restored. Finish that operation and restart job creation.")
        plan = ProvisionRunConfig.model_validate(row[0])
        if plan.engagement_id is not None:
            from cvat.apps.engine.models import HubDatasetEngagement
            if not HubDatasetEngagement.objects.filter(pk=plan.engagement_id, dataset_id=dataset_id,
                    closed_at=None, released_version=None).exists():
                raise ConflictError("The partner engagement ended; job creation cannot continue")
            from storage_api.cvat_projects import ensure_project
            from storage_api.cvat_provision_labels import kie_field_names
            ensure_project(storage, dataset_id, row[3], plan.labels, kie_field_names(plan.task, plan.labels))
        tasks = database.cvat_tasks(dataset_id)
        remaining_jobs = plan.target_jobs - (len(tasks) - plan.initial_task_count)
        processed = False
        if any(not task.ready for task in tasks):
            stage = "Tiếp tục tải ảnh và nhãn vào task CVAT chưa hoàn tất"
            provision_batch(storage, dataset_id, row[3], plan.task, plan.labels, [], row[1], row[2])
            processed = True
        elif remaining_jobs > 0:
            stage = "Chia ảnh và giữ nguyên nhóm trang của từng tài liệu"
            if plan.images_per_job is None:
                pending = database.cvat_balanced_pending_assets(dataset_id, plan.task, remaining_jobs)
                batches = [pending] if pending else []
            else:
                # Choosing batches scans every image of the dataset; do it once for many tasks.
                batches = database.cvat_pending_batches(dataset_id, plan.task, plan.images_per_job,
                    min(remaining_jobs, BATCHES_PER_POLL))
            deadline = time.monotonic() + BATCH_SECONDS
            for hashes in batches:
                stage = "Tạo task CVAT, tải ảnh và nhập nhãn"
                provision_batch(storage, dataset_id, row[3], plan.task, plan.labels, hashes, row[1], row[2])
                processed = True
                if time.monotonic() > deadline:
                    break
        stage = "Kiểm tra các task đã tạo và phần dữ liệu còn lại"
        tasks = database.cvat_tasks(dataset_id)
        remaining_jobs = plan.target_jobs - (len(tasks) - plan.initial_task_count)
        if remaining_jobs > 0:
            state = "queued" if processed else "completed"
        else:
            # A fixed job size leaves the remaining images pending on purpose; they are split by a later run.
            if plan.images_per_job is None and database.cvat_pending_assets(dataset_id, plan.task, 1):
                raise ConflictError("New images arrived while jobs were being created. Retry job creation for the remaining images.")
            state = "completed"
        with database.comparison_connection() as connection:
            connection.execute("UPDATE cvat_provision_runs SET state=%s,updated_at=now() WHERE dataset_id=%s", (state, dataset_id))
    except Exception as error:
        # A failed run stops visibly; only an explicit retry restarts it.
        cause = f"HTTP {error.status_code}: {error.detail}" if isinstance(error, HTTPException) else f"{type(error).__name__}: {error}"
        with database.comparison_connection() as connection:
            connection.execute("UPDATE cvat_provision_runs SET state='failed',error=%s,updated_at=now() WHERE dataset_id=%s",
                (f"Bước: {stage}\nDataset: {dataset_id}\nNguyên nhân: {cause}", dataset_id))
        logger.exception("CVAT provisioning stopped", extra={"dataset_id": str(dataset_id), "stage": stage})
    finally:
        database.release_dataset_version_lock(lock, dataset_id)


def run(storage: StorageContext, stopped: Event) -> None:
    while not stopped.wait(2):
        try:
            close_old_connections()
            with storage.database.comparison_connection() as connection:
                rows = connection.execute("SELECT dataset_id FROM cvat_provision_runs WHERE state='queued' ORDER BY updated_at LIMIT 100").fetchall()
            for (dataset_id,) in rows:
                if stopped.is_set():
                    return
                advance(storage, dataset_id)
        except Exception:
            logger.exception("CVAT provisioning poll failed; durable queue retained")
        finally:
            close_old_connections()


def start_provision_worker(storage: StorageContext, stopped: Event) -> Thread:
    worker = Thread(target=run, args=(storage, stopped), name="hub-provision", daemon=True)
    worker.start()
    return worker
