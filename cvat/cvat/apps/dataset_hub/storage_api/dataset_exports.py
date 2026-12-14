"""Durable archive requests with progress, cancellation and expiry cleanup."""

import logging
import time
from datetime import datetime
from threading import Event, Thread
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from psycopg.rows import dict_row
from pydantic import BaseModel

from storage_api.cvat_sync import checkpoint_cvat, job_assets
from storage_api.dataset_export_plan import export_plan
from storage_api.dataset_zip import build_zip
from storage_api.deps import StorageContext

logger = logging.getLogger(__name__)
WORKER_LOCK = 4387912322


class ExportStatus(BaseModel):
    export_id: UUID
    dataset_id: UUID
    dataset_version: str | None
    state: Literal["queued","building","ready","failed","cancelled"]
    filename: str
    n_images: int
    n_annotation_sets: int
    total_files: int
    processed_files: int
    total_bytes: int
    processed_bytes: int
    size_bytes: int | None
    error: str | None
    expires_at: datetime


def get_export(storage: StorageContext, dataset_id: UUID, export_id: UUID, actor: UUID) -> ExportStatus:
    with storage.database.comparison_connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute("SELECT * FROM dataset_exports WHERE dataset_id=%s AND export_id=%s AND requested_by=%s AND expires_at>clock_timestamp()",
            (dataset_id,export_id,actor)).fetchone()
    if row is None:
        raise HTTPException(404,"Gói ZIP không tồn tại, đã hết hạn hoặc thuộc người dùng khác; bấm Tải ZIP để tạo lại.")
    return ExportStatus.model_validate(row)


def cleanup_exports(storage: StorageContext) -> None:
    with storage.database.comparison_connection() as connection:
        rows = connection.execute("SELECT export_id,s3_key FROM dataset_exports e WHERE expires_at<clock_timestamp() "
            "OR state='cancelled' OR NOT EXISTS(SELECT 1 FROM datasets d WHERE d.dataset_id=e.dataset_id AND d.deleted_at IS NULL)").fetchall()
    for export_id,key in rows:
        upload_id = storage.s3.find_multipart(storage.s3.bucket,key)
        if upload_id is not None:
            storage.s3.abort_multipart(storage.s3.bucket,key,upload_id)
        storage.s3.delete_object(key)
        with storage.database.comparison_connection() as connection:
            connection.execute("DELETE FROM dataset_exports WHERE export_id=%s",(export_id,))


def build_export(storage: StorageContext, identifier: UUID, stopped: Event) -> None:
    with storage.database.comparison_connection() as connection, connection.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute("SELECT e.*,d.pretty_name FROM dataset_exports e JOIN datasets d USING(dataset_id) "
            "WHERE export_id=%s AND d.deleted_at IS NULL",(identifier,)).fetchone()
    if row is None:
        raise ValueError(f"Dataset đã bị xoá trong khi đóng gói: export={identifier}")
    dataset_id = row["dataset_id"]
    key = row["s3_key"]
    upload_id = storage.s3.find_multipart(storage.s3.bucket,key)
    if upload_id is not None:
        storage.s3.abort_multipart(storage.s3.bucket,key,upload_id)
    storage.s3.delete_object(key)
    lock = storage.database.try_acquire_dataset_version_lock(dataset_id)
    if lock is None:
        raise ValueError("Dataset đang cập nhật hoặc tạo version; đợi thao tác đó hoàn tất rồi tải lại ZIP.")
    try:
        if storage.database.working_state(dataset_id).reverting_to is not None:
            raise ValueError("Dataset đang cập nhật hoặc revert; hoàn tất thao tác đó trước khi tải ZIP.")
        cvat_jobs = None
        if row["dataset_version"] is None:
            if storage.database.active_prelabel_run_for_dataset(dataset_id) is not None:
                raise ValueError("Dataset đang chạy prelabel; đợi hoàn tất hoặc chọn một version đã đóng.")
            if row.get("cvat_job_ids"):
                cvat_jobs, task_ids = job_assets(storage,dataset_id,row["cvat_job_ids"])
                checkpoint_cvat(storage,dataset_id,row["created_by"],task_ids)
            else:
                checkpoint_cvat(storage,dataset_id,row["created_by"])
        revision = storage.database.workspace_content_revision(dataset_id)
        plan = export_plan(storage,dataset_id,row["pretty_name"],row["dataset_version"],cvat_jobs)
        if row["dataset_version"] is None and storage.database.workspace_content_revision(dataset_id) != revision:
            raise ValueError("Nhãn vừa thay đổi trong lúc chụp dữ liệu; bấm Tải ZIP để chụp lại.")
    finally:
        storage.database.release_dataset_version_lock(lock,dataset_id)
    total_bytes = sum(item.size_bytes for item in plan.files)
    n_images = sum(item.annotation_set_id is None for item in plan.files)
    with storage.database.comparison_connection() as connection:
        connection.execute("UPDATE dataset_exports SET n_images=%s,n_annotation_sets=%s,total_files=%s,total_bytes=%s,"
            "processed_files=0,processed_bytes=0 WHERE export_id=%s",(n_images,len(plan.files)-n_images,len(plan.files),total_bytes,identifier))
    previous_update = 0.0

    def progress(files: int, size: int) -> None:
        nonlocal previous_update
        if stopped.is_set():
            raise InterruptedError("ZIP worker stopped")
        now = time.monotonic()
        if now-previous_update < 0.5 and files != len(plan.files):
            return
        with storage.database.comparison_connection() as connection:
            status = connection.execute("UPDATE dataset_exports e SET processed_files=%s,processed_bytes=%s WHERE export_id=%s "
                "AND state='building' AND expires_at>clock_timestamp() AND EXISTS(SELECT 1 FROM datasets d WHERE d.dataset_id=e.dataset_id "
                "AND d.deleted_at IS NULL) RETURNING export_id",(files,size,identifier)).fetchone()
        if status is None:
            raise InterruptedError("Tải ZIP đã bị huỷ, hết hạn hoặc dataset đã bị xoá.")
        previous_update = now

    size = build_zip(storage.s3,key,plan,progress)
    with storage.database.comparison_connection() as connection:
        ready = connection.execute("UPDATE dataset_exports SET state='ready',size_bytes=%s,processed_files=total_files,processed_bytes=total_bytes "
            "WHERE export_id=%s AND state='building' RETURNING export_id",(size,identifier)).fetchone()
    if ready is None:
        storage.s3.delete_object(key)


def run_export_worker(storage: StorageContext, stopped: Event) -> None:
    while not stopped.wait(1):
        try:
            with storage.database.comparison_connection() as connection:
                if not connection.execute("SELECT pg_try_advisory_lock(%s)",(WORKER_LOCK,)).fetchone()[0]:
                    continue
                try:
                    cleanup_exports(storage)
                    row = connection.execute("SELECT export_id FROM dataset_exports WHERE state IN ('queued','building') ORDER BY created_at LIMIT 1").fetchone()
                    if row is not None:
                        identifier = row[0]
                        claimed = connection.execute("UPDATE dataset_exports SET state='building',error=NULL WHERE export_id=%s "
                            "AND state IN ('queued','building') RETURNING export_id",(identifier,)).fetchone()
                        connection.commit()
                        if claimed is None:
                            continue
                        try:
                            build_export(storage,identifier,stopped)
                        except Exception as error:
                            # Failed requests expose the root cause to the UI and never publish a partial ZIP.
                            state = "queued" if stopped.is_set() else "failed"
                            connection.execute("UPDATE dataset_exports SET state=%s,error=%s WHERE export_id=%s AND state='building'",(state,str(error),identifier))
                            connection.commit()
                            logger.exception("Dataset ZIP failed",extra={"export_id":str(identifier)})
                finally:
                    connection.rollback()
                    connection.execute("SELECT pg_advisory_unlock(%s)",(WORKER_LOCK,))
                    connection.commit()
        except Exception:
            logger.exception("Dataset ZIP queue unavailable; retrying on next poll")


def start_export_worker(storage: StorageContext, stopped: Event) -> Thread:
    worker = Thread(target=run_export_worker,args=(storage,stopped),name="dataset-zip",daemon=True)
    worker.start()
    return worker
