"""Validate model correction feedback and the durable PostgreSQL retry budget."""

import os
from uuid import uuid4

import pytest
from psycopg.types.json import Jsonb

from storage_api.database import DatabaseConnector
from storage_api.inference_geometry import LAYOUT_ERROR_PREFIX, LayoutPredictionError, parse_regions
from storage_api.models import PrelabelEndpointConfig
from storage_api.prelabel_endpoint import PrelabelRetryState, prelabel_correction_config


def endpoint_config() -> PrelabelEndpointConfig:
    return PrelabelEndpointConfig(preset=None, url="https://model.example", model="chandra",
        task="object-detection", prompt="Read the complete layout", max_tokens=16384, temperature=0)


@pytest.mark.parametrize("block", [
    '<div data-bbox="648 90 596 199" data-label="Table"><table><tr><td>A</td></tr></table></div>',
    '<div data-bbox="648 80 945 9tax">A</div>',
    '<div data-bbox="648 80 945 9" data-label="Paragraph">A</div>',
])
def test_invalid_layout_produces_specific_feedback_without_changing_run_config(block: str) -> None:
    with pytest.raises(LayoutPredictionError) as failure:
        parse_regions(block)
    error_msg = str(failure.value)
    assert error_msg.startswith(LAYOUT_ERROR_PREFIX) and "data-bbox=" in error_msg
    assert "input_value=" not in error_msg
    config = endpoint_config()
    original = config.model_dump()
    corrected = prelabel_correction_config(config, error_msg, 2)
    assert error_msg in corrected.prompt and corrected.prompt.startswith(config.prompt)
    assert prelabel_correction_config(config, error_msg, 3).prompt != corrected.prompt
    assert config.model_dump() == original
    assert corrected.model_dump(exclude={"prompt"}) == config.model_dump(exclude={"prompt"})


@pytest.mark.skipif(not os.environ.get("PRELABEL_GEOMETRY_TEST_DATABASE_URL"),
    reason="Requires a disposable PostgreSQL database")
def test_claims_keep_validation_feedback_and_exhaust_only_the_existing_retry_budget() -> None:
    database = DatabaseConnector(os.environ["PRELABEL_GEOMETRY_TEST_DATABASE_URL"], 1, 4)
    database.open()
    owner, dataset, run = [uuid4() for _ in range(3)]
    first, second = "a" * 64, "b" * 64
    config = endpoint_config()
    try:
        with database._pool.connection() as connection:
            connection.execute("INSERT INTO users(user_id,display_name) VALUES(%s,'retry integration')", (owner,))
            connection.execute("INSERT INTO datasets(dataset_id,owner_id,slug,pretty_name) VALUES(%s,%s,%s,'Retry integration')",
                (dataset, owner, str(dataset)))
            connection.execute("INSERT INTO prelabel_runs(run_id,dataset_id,status,n_total,created_by,endpoint_config) "
                "VALUES(%s,%s,'running',2,'integration',%s)", (run, dataset, Jsonb(config.model_dump(mode="json"))))
            for digest in (first, second):
                connection.execute("INSERT INTO prelabel_run_items(run_id,content_sha256,original_name,status) "
                    "VALUES(%s,%s,%s,'pending')", (run, digest, digest + ".png"))
        [claimed] = database.claim_prelabel_items(run, 1, 900)
        assert claimed["content_sha256"] == first
        assert PrelabelRetryState.model_validate(claimed).error_msg is None
        with pytest.raises(LayoutPredictionError) as failure:
            parse_regions('<div data-bbox="648 80 945 9" data-label="Paragraph">A</div>')
        error_msg = str(failure.value)
        database.mark_prelabel_item_failed(run, first, error_msg)
        [retried] = database.claim_prelabel_items(run, 1, 900)
        retry = PrelabelRetryState.model_validate(retried)
        assert retry.retry_count == 1 and retry.error_msg == error_msg
        assert retry.error_msg in prelabel_correction_config(config, retry.error_msg, 2).prompt
        database.mark_prelabel_item_done(run, first, "integration/result.json")
        with database._pool.connection() as connection:
            row = connection.execute("SELECT status,error_msg FROM prelabel_run_items WHERE run_id=%s "
                "AND content_sha256=%s", (run, first)).fetchone()
        assert row == ("done", None)
        for attempt in range(3):
            [claimed] = database.claim_prelabel_items(run, 1, 900)
            assert claimed["content_sha256"] == second and claimed["retry_count"] == attempt
            if attempt:
                assert claimed["error_msg"] == error_msg
            database.mark_prelabel_item_failed(run, second, error_msg)
        assert database.claim_prelabel_items(run, 1, 900) == []
        row = database.prelabel_run(run)
        assert row["n_done"] == 1 and row["n_failed"] == 1 and row["n_total"] == 2
        assert database.prelabel_run_fully_resolved(run)
        with database._pool.connection() as connection:
            row = connection.execute("SELECT status,retry_count,error_msg FROM prelabel_run_items WHERE run_id=%s "
                "AND content_sha256=%s", (run, second)).fetchone()
        assert row == ("failed", 3, error_msg)
    finally:
        with database._pool.connection() as connection:
            connection.execute("DELETE FROM prelabel_runs WHERE run_id=%s", (run,))
            connection.execute("DELETE FROM datasets WHERE dataset_id=%s", (dataset,))
            connection.execute("DELETE FROM users WHERE user_id=%s", (owner,))
        database.close()
