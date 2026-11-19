"""Read CVAT work events from ClickHouse for Hub activity reports.

Both the FastAPI workforce routes and the Django partner views read work time
here, so this module depends on neither web framework. Callers translate
ActivityUnavailableError into their own 503 response.
"""

from datetime import datetime, timezone
from typing import Annotated

import clickhouse_connect
from clickhouse_connect.driver.exceptions import ClickHouseError
from clickhouse_connect.driver.query import QueryResult
from django.conf import settings
from pydantic import AfterValidator

from storage_api.errors import ActivityUnavailableError

EventParameters = dict[str, int | list[int] | str]
EventRow = dict[str, object]

# Annotation edits counted as "changes" in activity reports.
EDIT_SCOPES = "'create:shapes','update:shapes','delete:shapes','create:tags','update:tags','delete:tags'"


def utc_timestamp(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


EventTime = Annotated[datetime, AfterValidator(utc_timestamp)]


def event_query(query: str, parameters: EventParameters, *, subject: str) -> QueryResult:
    """Run one bounded query; `subject` names what was being measured in the error."""
    config = settings.CLICKHOUSE["events"]
    try:
        with clickhouse_connect.get_client(host=config["HOST"], port=config["PORT"], database=config["NAME"],
                username=config["USER"], password=config["PASSWORD"], connect_timeout=5, send_receive_timeout=15,
                query_retries=2) as client:
            return client.query(query, parameters=parameters, settings={"max_execution_time": 10})
    except ClickHouseError as error:
        raise ActivityUnavailableError(f"Activity statistics unavailable for {subject}: {error}") from error


def rows_by_person(result: QueryResult) -> dict[int, EventRow]:
    return {row[0]: dict(zip(result.column_names, row)) for row in result.result_rows}


def work_logs(task_ids: list[int], days: int, people: list[int] | None, *, subject: str) -> dict[int, EventRow]:
    """Working time, edit count and last event per person; `people=None` keeps every actor."""
    if people == []:
        return {}
    people_filter = "" if people is None else "AND user_id IN {people:Array(UInt64)}"
    parameters: EventParameters = {"tasks": task_ids, "days": days}
    if people is not None:
        parameters["people"] = people
    result = event_query(f"""SELECT user_id, argMax(user_name,timestamp) AS name,
        coalesce(sumIf(JSONExtractInt(payload,'working_time'),scope='send:working_time'),0) AS working_ms,
        coalesce(sumIf(count, scope IN ({EDIT_SCOPES})),0) AS changes,
        max(timestamp) AS last_seen FROM events
        WHERE task_id IN {{tasks:Array(UInt64)}} AND timestamp >= now() - toIntervalDay({{days:UInt32}})
        AND user_id IS NOT NULL {people_filter}
        GROUP BY user_id ORDER BY working_ms DESC""", parameters, subject=subject)
    return rows_by_person(result)


def workflow_outcomes(task_ids: list[int], days: int, people: list[int] | None, *, subject: str) -> dict[int, EventRow]:
    """Submit, accept and reject counts per annotator from Hub workflow events."""
    if people == []:
        return {}
    people_filter = "" if people is None else "AND person IN {people:Array(UInt64)}"
    parameters: EventParameters = {"tasks": task_ids, "days": days}
    if people is not None:
        parameters["people"] = people
    result = event_query(f"""SELECT person AS user_id, argMax(name,last_event) AS name,
        countIf(submitted > 0) AS submitted_jobs, countIf(accepted > 0) AS accepted_jobs,
        countIf(rejected > 0) AS rejected_jobs, sum(submitted) AS submissions,
        sum(accepted) AS acceptances, sum(rejected) AS rejections,
        coalesce(sumIf(frames,accepted > 0),0) AS accepted_images
        FROM (SELECT JSONExtractInt(payload,'assignee_id') AS person, job_id,
            argMax(JSONExtractString(payload,'assignee_name'),timestamp) AS name,
            max(timestamp) AS last_event, countIf(obj_val='submitted') AS submitted,
            countIf(obj_val='accepted') AS accepted, countIf(obj_val='rejected') AS rejected,
            maxIf(JSONExtractInt(payload,'frames'),obj_val='accepted') AS frames
            FROM events WHERE task_id IN {{tasks:Array(UInt64)}}
            AND timestamp >= now() - toIntervalDay({{days:UInt32}})
            AND scope='update:job' AND obj_name='workflow' AND person > 0 {people_filter}
            GROUP BY person,job_id)
        GROUP BY person""", parameters, subject=subject)
    return rows_by_person(result)
