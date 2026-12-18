"""Use native segment membership, including non-contiguous image jobs."""

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cvat.apps.engine.models import Job


def relative_frames(job: "Job") -> set[int]:
    if job.hub_retired:
        return set()
    data = job.segment.task.data
    return {(frame - data.start_frame) // data.get_frame_step() for frame in job.segment.frame_set}


def image_count_fields(prefix: str = "") -> list[str]:
    """Columns image_count needs, for values_list on Job (prefix "") or on a model pointing at a job ("job__")."""
    return [prefix + field for field in ("segment__type", "segment__start_frame", "segment__stop_frame",
        "segment__frames", "segment__task__data__start_frame", "segment__task__data__stop_frame",
        "segment__task__data__frame_filter")]


def image_count(segment_type: str, start: int, stop: int, frames: list[int] | None, data_start: int, data_stop: int,
                frame_filter: str) -> int:
    """len(relative_frames(job)) of a live job from plain column values, the same rule as Segment.frame_set.

    Load counts run under the capacity lock; building Job, Task and Data rows for every open job there costs
    about a second on a large engagement, reading these columns a few milliseconds.
    """
    match = re.search(r"step\s*=\s*([1-9]\d*)", frame_filter or "")
    step = int(match.group(1)) if match else 1
    frame_range = range(data_start + start * step, min(data_start + stop * step, data_stop) + step, step)
    if segment_type == "range":
        return len(frame_range)
    return sum(frame in frame_range for frame in set(frames or ()))
