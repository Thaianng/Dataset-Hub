"""One audit row per MCP tool call: who opened which image or labels, of which job.

Rows go to the Hub `audit_log` as `mcp.<tool>` with the job id, frame and image hash when the call names them, so an
acceptance decision can be checked against the images its author really opened. `save_labels` writes its own row.
"""

from datetime import timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

from storage_api.deps import StorageContext
from storage_api.cvat_annotations import CVATAnnotationError, frame_hash

if TYPE_CHECKING:
    from pydantic import BaseModel

    from cvat.apps.engine.models import Job

IMAGE_TOOLS = ("mcp.view_image", "mcp.get_frame")
DECISIONS = {"accept_job", "return_job"}
# Kept by the decision's own audit row, or of no use without the labels they came with.
OMITTED = {"labels_version", "note", "problems", "max_side", "draw_labels", "index_key", "cursor"}
VIEW_WINDOW = timedelta(days=30)


def image_job(storage: StorageContext, dataset_id: UUID, content_sha256: str) -> tuple[int, int] | None:
    """The live annotation job and frame showing this image, if the image is in a CVAT task."""
    from cvat.apps.dataset_hub.job_frames import relative_frames
    from cvat.apps.engine.models import Image, Job

    with storage.database.comparison_connection() as db:
        tasks = [row[0] for row in db.execute("""SELECT t.task_id FROM cvat_tasks t JOIN cvat_task_assets a USING (task_id)
            WHERE t.dataset_id = %s AND a.content_sha256 = %s""", (dataset_id, bytes.fromhex(content_sha256))).fetchall()]
    jobs = Job.objects.filter(segment__task_id__in=tasks, type="annotation", hub_retired=False)
    for job in jobs.select_related("segment__task__data").order_by("-pk"):
        frames = Image.objects.filter(data_id=job.segment.task.data_id, path__contains=content_sha256).values_list("frame", flat=True)
        for frame in relative_frames(job).intersection(frames):
            return job.pk, frame
    return None


def job_place(storage: StorageContext, job_id: int, frame: int | None) -> tuple[UUID | None, str | None]:
    """The job's dataset and, for one frame, the hash of its image."""
    from cvat.apps.engine.models import Image, Job

    row = Job.objects.filter(pk=job_id).values_list("segment__task_id", "segment__task__data_id").first()
    if row is None:
        return None, None
    path = None if frame is None else Image.objects.filter(data_id=row[1], frame=frame).values_list("path", flat=True).first()
    try:
        content = frame_hash(path) if path else None
    except CVATAnnotationError:
        content = None
    return storage.database.cvat_task_dataset(row[0]), content


def images_viewed(storage: StorageContext, user_id: UUID | None, job_id: int) -> int:
    """Distinct images of the job this person opened through MCP since the job was last decided."""
    from django.utils import timezone

    from cvat.apps.engine.models import HubAuditEvent

    since = timezone.now() - VIEW_WINDOW
    decided = HubAuditEvent.objects.filter(job_id=job_id, action__in=("job.accepted", "acceptance.returned",
        "acceptance.reopened"), at__gt=since).order_by("-at").values_list("at", flat=True).first()
    with storage.database.comparison_connection() as db:
        return db.execute("""SELECT count(DISTINCT detail->>'content_sha256') FROM audit_log
            WHERE actor_id = %s AND at > %s AND action = ANY(%s) AND detail->>'job_id' = %s AND detail->>'image' = 'true'""",
            (user_id, decided or since, list(IMAGE_TOOLS), str(job_id))).fetchone()[0]


def decision_facts(storage: StorageContext, user_id: UUID | None, job_id: int) -> dict[str, int]:
    """Read before the decision, which itself starts a new round for the job."""
    from cvat.apps.dataset_hub.job_frames import relative_frames
    from cvat.apps.engine.models import Job

    job = Job.objects.select_related("segment__task__data").filter(pk=job_id).first()
    if job is None:
        return {}
    return {"images": len(relative_frames(job)), "images_viewed": images_viewed(storage, user_id, job_id)}


def record(storage: StorageContext, user_id: UUID | None, client: str, tool: str, args: "BaseModel",
           facts: dict[str, Any]) -> None:
    detail = args.model_dump(mode="json", exclude_defaults=True, exclude=OMITTED)
    dataset = detail.pop("dataset_id", None)
    dataset_id = UUID(dataset) if dataset else None
    if "job_id" in detail:
        dataset_id, content = job_place(storage, detail["job_id"], detail.get("frame"))
        if content is not None:
            detail["content_sha256"] = content
    elif dataset_id is not None and "content_sha256" in detail:
        place = image_job(storage, dataset_id, detail["content_sha256"])
        if place is not None:
            detail["job_id"], detail["frame"] = place
    storage.database.record_audit(user_id, f"mcp.{tool}", dataset_id, {**detail, **facts, "user_agent": client[:300]})


def accepted_views(storage: StorageContext, accepted: dict[int, tuple[int, Any]]) -> dict[int, int]:
    """Images opened before each MCP acceptance, by job; jobs accepted before calls were logged are absent.

    `accepted` maps a job to its acceptor's CVAT account and the time of its latest acceptance.
    """
    if not accepted:
        return {}
    with storage.database.comparison_connection() as db:
        rows = db.execute("""SELECT a.detail->>'job_id', a.at, (a.detail->>'images_viewed')::int FROM audit_log a
            JOIN users u ON u.user_id = a.actor_id
            WHERE u.cvat_user_id = ANY(%s) AND a.at >= %s AND a.action = 'mcp.accept_job' AND a.detail ? 'images_viewed'
            ORDER BY a.at""", (list({actor for actor, _ in accepted.values()}),
            min(at for _, at in accepted.values()))).fetchall()
    # The call's row follows the acceptance it reports, so an older round's row is never taken for the latest one.
    return {int(job): viewed for job, at, viewed in rows if int(job) in accepted and at >= accepted[int(job)][1]}
