"""Annotation jobs that currently carry a Hub dataset's CVAT work."""

from typing import TYPE_CHECKING
from uuid import UUID

from django.db.models import QuerySet

if TYPE_CHECKING:
    from cvat.apps.engine.models import Job
    from storage_api.database import DatabaseConnector


def dataset_annotation_jobs(database: "DatabaseConnector", dataset_id: UUID) -> "QuerySet[Job]":
    """Retired jobs were replaced by redistribution and keep only their history."""
    from cvat.apps.engine.models import Job

    tasks = [row.task_id for row in database.cvat_tasks(dataset_id)]
    return Job.objects.filter(type="annotation", hub_retired=False, segment__task_id__in=tasks)
