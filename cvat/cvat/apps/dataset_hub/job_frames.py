"""Use native segment membership, including non-contiguous image jobs."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cvat.apps.engine.models import Job


def relative_frames(job: "Job") -> set[int]:
    if job.hub_retired:
        return set()
    data = job.segment.task.data
    return {(frame - data.start_frame) // data.get_frame_step() for frame in job.segment.frame_set}
