"""Checkpoint saved labels before resumable deletion of the CVAT workspace.

The caller holds the dataset lock. The persistent marker prevents native saves
after the last checkpoint, including across process restarts. Browser changes
that have never reached the CVAT server cannot be checkpointed here.
"""

from uuid import UUID

from cvat.apps.dataset_hub.workforce_capacity import capacity_transaction
from cvat.apps.engine.models import HubAllocation
from storage_api.cvat_client import CVATError, CVATRequestError, configured_cvat
from storage_api.cvat_sync import sync_task
from storage_api.deps import StorageContext


def delete_saved_assignment(storage: StorageContext, dataset_id: UUID, actor: str) -> tuple[int, bool]:
    # Wait for in-flight native saves before making the write barrier visible.
    with capacity_transaction(), storage.database.comparison_connection() as connection:
        from cvat.apps.engine.models import HubDatasetEngagement
        if HubDatasetEngagement.objects.filter(dataset_id=dataset_id, closed_at=None).exists():
            raise CVATError("Complete acceptance and close the partner engagement before removing its CVAT assignment")
        connection.execute("INSERT INTO cvat_assignment_deletions(dataset_id,phase) VALUES(%s,'saving') ON CONFLICT DO NOTHING", (dataset_id,))
    client = configured_cvat()
    if storage.database.cvat_assignment_deletion(dataset_id) == "saving":
        for row in storage.database.cvat_tasks(dataset_id):
            try:
                remote = client.task(row.task_id)
            except CVATRequestError as error:
                if error.status_code != 404:
                    raise
                storage.database.record_audit(None, "cvat.task_missing_before_delete", dataset_id, {
                    "task_id": row.task_id, "last_synced_at": row.synced_at.isoformat() if row.synced_at else None,
                })
                continue
            if not row.ready:
                raise CVATError(f"Task {remote.id} has unfinished provisioning. Finish or reconcile its upload before deleting the assignment; no remote resources were deleted.")
            sync_task(storage, row, actor)
        with storage.database.comparison_connection() as connection:
            connection.execute("UPDATE cvat_assignment_deletions SET phase='deleting' WHERE dataset_id=%s", (dataset_id,))
    # Archived tasks share the project but must not overwrite current Hub labels.
    for row in storage.database.cvat_revert_tasks(dataset_id):
        client.delete_task(row.task_id)
    project = storage.database.cvat_project(dataset_id)
    if project is not None:
        client.delete_project(project.project_id)
    with capacity_transaction():
        HubAllocation.objects.filter(dataset_id=dataset_id).delete()
    result = storage.database.delete_cvat_assignment_mappings(dataset_id)
    with storage.database.comparison_connection() as connection:
        connection.execute("DELETE FROM cvat_assignment_deletions WHERE dataset_id=%s", (dataset_id,))
    return result
