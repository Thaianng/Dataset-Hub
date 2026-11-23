import json
from datetime import datetime, timedelta, timezone

from storage_api.frame_work import ClientEvent, attribute_frames

START = datetime(2026, 11, 23, 8, 0, tzinfo=timezone.utc)


def event(second: float, scope: str = "zoom:image", job: int | None = 7, user: int = 1, duration: int = 0, **payload: object) -> ClientEvent:
    return ClientEvent(user_id=user, job_id=job, scope=scope, timestamp=START + timedelta(seconds=second),
        duration_ms=duration, payload=json.dumps({"is_active": True, **payload}))


def frames(events: list[ClientEvent]) -> dict[tuple[int, int, int | None], int]:
    return {key: work.working_ms for key, work in attribute_frames(events).items()}


def test_time_before_the_first_frame_change_belongs_to_the_frame_being_left() -> None:
    assert frames([event(0, "load:job"), event(10), event(30, "change:frame", **{"from": 0, "to": 1}),
                   event(50), event(60, "change:frame", **{"from": 1, "to": 2}), event(65)]) == {
        (1, 7, 0): 30_000, (1, 7, 1): 30_000, (1, 7, 2): 5_000}


def test_long_gaps_and_unfocused_tabs_are_not_work() -> None:
    idle = ClientEvent(user_id=1, job_id=7, scope="zoom:image", timestamp=START + timedelta(seconds=40),
        duration_ms=0, payload=json.dumps({"is_active": False}))
    assert frames([event(0, "change:frame", **{"from": 0, "to": 3}), event(20), idle, event(50),
                   event(200), event(210)]) == {(1, 7, 3): 30_000}


def test_only_frame_playback_carries_its_own_duration_and_jobs_and_people_stay_apart() -> None:
    result = frames([event(0, "change:frame", duration=3_000, **{"from": 0, "to": 1}), event(5, "draw:object", duration=4_000),
                     event(20, job=8), event(30, job=8), event(31, user=2), event(41, user=2)])
    assert result == {(1, 7, 0): 3_000, (1, 7, 1): 2_000, (1, 8, None): 10_000, (2, 7, None): 10_000}


def test_reopening_a_job_starts_a_new_visit() -> None:
    assert frames([event(0, "change:frame", **{"from": 0, "to": 4}), event(10), event(20, "load:job"), event(30),
                   event(40, "change:frame", **{"from": 2, "to": 3})]) == {(1, 7, 4): 10_000, (1, 7, 2): 20_000}


def test_a_visit_without_frame_changes_stays_on_the_frame_the_job_opened_at() -> None:
    events = [event(0, "load:job"), event(10), event(20), event(30, "load:job", job=8), event(40, job=8)]
    assert frames(events) == {(1, 7, None): 20_000, (1, 8, None): 10_000}
    assert {key: work.working_ms for key, work in attribute_frames(events, {7: 40, 8: 0}).items()} == {
        (1, 7, 40): 20_000, (1, 8, 0): 10_000}
