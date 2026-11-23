"""Attribute CVAT client working time to the image (frame) that was open.

The gap and activity rules match cvat.apps.events.utils.compute_working_time_per_ids, so the
per-frame times of a job add up to the job's send:working_time total for the same events.
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from cvat.apps.events.const import COMPRESSED_EVENT_SCOPES, MAX_EVENT_DURATION
from pydantic import JsonValue

IGNORED_SCOPES = frozenset({"debug:info", "send:exception", "load:cvat"})
# Key: (user_id, job_id, frame). frame is None when the open frame cannot be known.
FrameKey = tuple[int, int, int | None]


@dataclass(frozen=True)
class ClientEvent:
    user_id: int
    job_id: int | None
    scope: str
    timestamp: datetime
    duration_ms: int
    payload: str | None


@dataclass
class FrameWork:
    working_ms: int = 0
    first_seen: datetime | None = None
    last_seen: datetime | None = None

    def add(self, milliseconds: int, at: datetime) -> None:
        self.working_ms += milliseconds
        self.first_seen = at if self.first_seen is None else min(self.first_seen, at)
        self.last_seen = at if self.last_seen is None else max(self.last_seen, at)


def payload_of(event: ClientEvent) -> dict[str, JsonValue]:
    try:
        value = json.loads(event.payload or "{}")
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def frame_number(value: JsonValue) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def attribute_frames(events: list[ClientEvent], opening_frames: Mapping[int, int] | None = None) -> dict[FrameKey, FrameWork]:
    """Events must be ordered by (user_id, timestamp).

A job visit starts at load:job or at a change of job. Time before the visit's first change:frame
belongs to that event's `from` frame; afterwards it belongs to the latest `to` frame. A visit without
any frame change stayed on the frame CVAT opened the job at, which is the job's first frame
(`opening_frames`, job -> frame); without it the frame is unknown (None).
"""
    opening = opening_frames or {}
    result: dict[FrameKey, FrameWork] = {}
    visit: list[tuple[int, int | None, int, datetime]] = []  # (user, job, ms, at) waiting for a frame

    def credit(user: int, job: int | None, frame: int | None, milliseconds: int, at: datetime) -> None:
        if job is None or milliseconds <= 0:
            return
        result.setdefault((user, job, frame), FrameWork()).add(milliseconds, at)

    def close_visit(frame: int | None) -> None:
        for user, job, milliseconds, at in visit:
            credit(user, job, frame if frame is not None or job is None else opening.get(job), milliseconds, at)
        visit.clear()

    previous: ClientEvent | None = None
    previous_end: datetime | None = None
    previous_active = False
    current: int | None = None  # open frame of the current visit, once known
    for event in events:
        if event.scope in IGNORED_SCOPES:
            continue
        payload = payload_of(event)
        active = payload.get("is_active") is not False
        same_context = previous is not None and previous.user_id == event.user_id and previous.job_id == event.job_id
        if not same_context or event.scope == "load:job":
            close_visit(current)
            current = None
            previous_end = None
        milliseconds = 0
        if previous_end is not None and event.timestamp > previous_end:
            gap = event.timestamp - previous_end
            if gap < MAX_EVENT_DURATION and previous_active and active:
                milliseconds += int(gap / timedelta(milliseconds=1))
            previous_end = event.timestamp
        elif previous_end is None:
            previous_end = event.timestamp
        # Like CVAT, only compressed events (frame playback) carry their own duration.
        end = event.timestamp + timedelta(milliseconds=event.duration_ms if event.scope in COMPRESSED_EVENT_SCOPES else 0)
        if end > previous_end:
            if active:
                milliseconds += int((end - previous_end) / timedelta(milliseconds=1))
            previous_end = end
        # The gap before a frame change was spent on the frame being left.
        if event.scope == "change:frame":
            source, target = frame_number(payload.get("from")), frame_number(payload.get("to"))
            if current is None:
                visit.append((event.user_id, event.job_id, milliseconds, event.timestamp))
                close_visit(source)
            else:
                credit(event.user_id, event.job_id, current, milliseconds, event.timestamp)
            current = target
        elif current is None:
            visit.append((event.user_id, event.job_id, milliseconds, event.timestamp))
        else:
            credit(event.user_id, event.job_id, current, milliseconds, event.timestamp)
        previous, previous_active = event, active
    close_visit(current)
    return result
