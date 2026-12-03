"""Merge stray classes of a dataset's CVAT project into its agreed classes, or remove them.

Prelabels sometimes name a class after a table column or a numbered paragraph, and provisioning used to add
every such name to the CVAT project. This moves the boxes of each stray class to its target class (or deletes
them when the target is None), deletes the emptied classes, and stores the same map as the dataset's label
aliases, so later Hub-to-CVAT conversions (hand-off comparison, restore, rebuild, new tasks) agree with it.

Image review decisions keep their verdict: a decision that matched the image before the merge is moved to the
merged labels. Open editors of an affected job are made to reload, so nobody saves a class that is gone.

Run inside the CVAT server, dry run first:
    python -m cvat.apps.dataset_hub.merge_cvat_labels <dataset_id> '<json map>' --actor <name> [--apply]
"""

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from uuid import UUID

from django.db import transaction
from django.db.models import F


@dataclass
class MergeReport:
    project_id: int
    moved: Counter = field(default_factory=Counter)
    deleted: Counter = field(default_factory=Counter)
    absent: list[str] = field(default_factory=list)
    jobs: dict[int, str] = field(default_factory=dict)
    decisions_kept: int = 0
    applied: bool = False


def merge_labels(storage, dataset_id: UUID, mapping: dict[str, str | None], actor: str, apply: bool) -> MergeReport:
    from cvat.apps.engine import models
    from cvat.apps.dataset_hub.frame_review import annotation_fingerprints

    project = storage.database.cvat_project(dataset_id)
    if project is None:
        raise ValueError(f"Dataset {dataset_id} has no CVAT project")
    labels = {label.name: label for label in models.Label.objects.filter(project_id=project.project_id, parent=None)}
    targets = {target for target in mapping.values() if target is not None}
    if missing := sorted(targets - labels.keys()):
        raise ValueError(f"Targets are not classes of project {project.project_id}: {missing}")
    if chained := sorted(targets & mapping.keys()):
        raise ValueError(f"Targets must not be merged themselves: {chained}")
    report = MergeReport(project_id=project.project_id)
    sources = {name: labels[name] for name in mapping if name in labels}
    report.absent = sorted(set(mapping) - sources.keys())
    tracks = models.LabeledTrack.objects.filter(label__in=sources.values()).count()
    if tracks:
        raise ValueError(f"{tracks} tracks use these classes; merge them in CVAT first")
    shapes = models.LabeledShape.objects.filter(label__in=sources.values())
    tags = models.LabeledImage.objects.filter(label__in=sources.values())
    for name, label in sources.items():
        count = shapes.filter(label=label).count() + tags.filter(label=label).count()
        (report.deleted if mapping[name] is None else report.moved)[name] = count
    touched: dict[int, set[int]] = defaultdict(set)
    for job_id, frame in list(shapes.values_list("job_id", "frame")) + list(tags.values_list("job_id", "frame")):
        touched[job_id].add(frame)
    jobs = {job.pk: job for job in models.Job.objects.select_related("segment__task").filter(pk__in=touched)}
    report.jobs = {job.pk: f"{job.stage}/{job.state}" for job in jobs.values()}
    if not apply:
        return report

    # Queue behind the background synchronizer instead of losing every race to it.
    lock = storage.database.acquire_dataset_version_lock(dataset_id, 120)
    if lock is None:
        raise RuntimeError("Dataset has an active annotation or version operation; retry later")
    try:
        # Aliases first: harmless before the merge, and conversions must never meet a class that is already gone.
        storage.database.replace_cvat_label_aliases(dataset_id, {**storage.database.cvat_label_aliases(dataset_id), **mapping}, actor)
        before = {job_id: annotation_fingerprints(job) for job_id, job in jobs.items()}
        with transaction.atomic():
            # Attribute values reference their box with DO_NOTHING, so they go (or move) before the box does.
            owners = ((models.LabeledShape, models.LabeledShapeAttributeVal, "shape"),
                      (models.LabeledImage, models.LabeledImageAttributeVal, "image"))
            for name, label in sources.items():
                target_name = mapping[name]
                for owner, values, link in owners:
                    owned = owner.objects.filter(label=label)
                    if target_name is None:
                        values.objects.filter(**{f"{link}__in": owned}).delete()
                        owned.delete()
                        continue
                    specs = {spec.name: spec for spec in labels[target_name].attributespec_set.all()}
                    for value in values.objects.filter(**{f"{link}__in": owned}).select_related("spec"):
                        spec = specs.get(value.spec.name)
                        if spec is None:
                            value.delete()
                        else:
                            value.spec = spec
                            value.save(update_fields=["spec"])
                    owned.update(label=labels[target_name])
            for label in sources.values():
                label.delete()
            models.Job.objects.filter(pk__in=jobs).update(hub_assignment_revision=F("hub_assignment_revision") + 1)
        for job_id, job in jobs.items():
            job.refresh_from_db()
            after = annotation_fingerprints(job)
            for decision in models.HubFrameReview.objects.filter(job_id=job_id, frame__in=touched[job_id]):
                if before[job_id].get(decision.frame) == decision.fingerprint and decision.frame in after:
                    decision.fingerprint = after[decision.frame]
                    decision.save(update_fields=["fingerprint"])
                    report.decisions_kept += 1
        report.applied = True
    finally:
        storage.database.release_dataset_version_lock(lock, dataset_id)
    return report


def hub_storage():
    """The Hub storage context, built the way the application builds it, for a one-off command."""
    from storage_api.app import app as hub_application
    from storage_api.database import DatabaseConnector
    from storage_api.deps import StorageContext
    from storage_api.iceberg import IcebergConnector, sql_catalog
    from storage_api.s3 import S3Connector
    from storage_api.settings import load_settings

    settings = load_settings()
    database = DatabaseConnector(settings.database_url, 1, 2)
    # The running server already applied schema.sql; a one-off command only needs connections.
    database._pool.open(wait=True, timeout=30.0)
    s3 = S3Connector(internal_endpoint=settings.s3_internal_endpoint, public_endpoint=settings.s3_public_endpoint,
        access_key_id=settings.s3_access_key_id, secret_access_key=settings.s3_secret_access_key, region=settings.s3_region,
        addressing_style=settings.s3_addressing_style, bucket=settings.s3_bucket, key_prefix=settings.s3_key_prefix,
        presigned_url_ttl_seconds=settings.presigned_url_ttl_seconds, max_pool_connections=2)
    iceberg = IcebergConnector(sql_catalog(database_url=settings.database_url,
        warehouse=f"s3://{settings.s3_bucket}/{s3.curated_root}iceberg", s3_endpoint=settings.s3_internal_endpoint,
        access_key_id=settings.s3_access_key_id, secret_access_key=settings.s3_secret_access_key, region=settings.s3_region,
        addressing_style=settings.s3_addressing_style))
    storage = StorageContext(settings=settings, database=database, s3=s3, iceberg=iceberg)
    hub_application.state.storage = storage
    return storage


def main() -> None:
    import django
    django.setup()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dataset_id", type=UUID)
    parser.add_argument("mapping", type=json.loads, help='JSON object: {"stray class": "target class" or null}')
    parser.add_argument("--actor", required=True)
    parser.add_argument("--apply", action="store_true", help="change data; without it only report")
    arguments = parser.parse_args()
    storage = hub_storage()
    report = merge_labels(storage, arguments.dataset_id, arguments.mapping, arguments.actor, arguments.apply)
    if report.applied:
        storage.database.record_audit(None, "cvat.labels_merged", arguments.dataset_id,
            {"actor": arguments.actor, "mapping": arguments.mapping, "moved": dict(report.moved), "deleted": dict(report.deleted)})
    print(json.dumps({"project_id": report.project_id, "applied": report.applied, "moved": report.moved,
        "deleted": report.deleted, "absent": report.absent, "jobs": report.jobs,
        "decisions_kept": report.decisions_kept}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
