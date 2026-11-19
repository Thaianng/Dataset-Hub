"""Freeze a completed prelabel revision once, shared by automatic and manual publication."""

from uuid import UUID

from fastapi import HTTPException, status

from storage_api.deps import StorageContext
from storage_api.errors import ConflictError
from storage_api.models import FreezeVersionRequest, SplitRatio, VersionResponse, VersionSelector
from storage_api.versioning import describe_version, freeze_version_from_annotation_sets


def release_prelabel_version(
    storage: StorageContext, run_id: UUID, dataset_version: str, created_by: str, actor_id: UUID | None,
) -> VersionResponse:
    run = storage.database.prelabel_run(run_id)
    if run is None or run["annotation_set_id"] is None:
        raise ConflictError(f"Prelabel annotation is not committed: run_id={run_id}")
    batch_ids = run.get("annotation_set_ids") or [run["annotation_set_id"]]
    for identifier in batch_ids:
        annotation_set = storage.database.annotation_set_metadata(identifier)
        if (
            annotation_set is None
            or annotation_set.dataset_id != run["dataset_id"]
            or annotation_set.source_system != "idp-prelabel"
            or annotation_set.metadata.get("prelabel_run_id") != str(run_id)
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Prelabel batch does not match its run provenance: run_id={run_id}, annotation_set_id={identifier}",
            )

    lock = storage.database.try_acquire_dataset_version_lock(run["dataset_id"])
    if lock is None:
        try:
            lock = storage.database.wait_for_dataset_version_lock(run["dataset_id"], 30)
        except ConflictError as error:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    try:
        existing = storage.database.version_by_dataset(run["dataset_id"], dataset_version)
        if existing is not None:
            selector = existing.get("selector") or {}
            if selector.get("prelabel_run_id") != str(run_id):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "dataset version already belongs to another snapshot: "
                        f"dataset_id={run['dataset_id']!s}, dataset_version={dataset_version!r}"
                    ),
                )
            if not storage.database.link_prelabel_release(run_id, dataset_version):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"prelabel run could not be linked to its released version: run_id={run_id!s}",
                )
            return describe_version(existing)

        dataset = storage.database.dataset(run["dataset_id"])
        if dataset is None:
            raise ValueError(f"Dataset does not exist: dataset_id={run['dataset_id']!s}")
        freeze_request = FreezeVersionRequest(
            dataset_name=str(dataset["slug"]),
            dataset_version=dataset_version,
            dataset_id=run["dataset_id"],
            created_by=created_by,
            selector=VersionSelector(dataset_id=run["dataset_id"]),
            split=SplitRatio(train=100, val=0, test=0),
        )
        version = freeze_version_from_annotation_sets(
            storage.s3,
            storage.database,
            storage.iceberg,
            freeze_request,
            batch_ids,
            run_id,
        )
        if not storage.database.link_prelabel_release(run_id, dataset_version):
            raise RuntimeError(
                "prelabel version was frozen but could not be linked to its run: "
                f"run_id={run_id!s}, dataset_version={dataset_version!r}"
            )
        storage.database.record_audit(
            actor_id,
            "prelabel.released",
            run["dataset_id"],
            {
                "run_id": str(run_id),
                "annotation_set_ids": [str(identifier) for identifier in batch_ids],
                "dataset_version": dataset_version,
            },
        )
        return version
    except ConflictError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    finally:
        storage.database.release_dataset_version_lock(lock, run["dataset_id"])
