"""Read persisted Prelabel failures through the real API and PostgreSQL authorization."""

import os
from uuid import uuid4

import pytest
import httpx

from storage_api.auth import hash_api_key
from storage_api.database import DatabaseConnector


@pytest.mark.skipif(not os.environ.get("PRELABEL_FAILURES_TEST_DATABASE_URL") or not os.environ.get("PRELABEL_FAILURES_TEST_URL"),
    reason="Requires an isolated Hub API and PostgreSQL")
def test_failure_api_paginates_authorizes_and_preserves_diagnostics() -> None:
    database = DatabaseConnector(os.environ["PRELABEL_FAILURES_TEST_DATABASE_URL"], 1, 4)
    database.open()
    owner, viewer, outsider, dataset, first, second, empty = [uuid4() for _ in range(7)]
    keys = {person: f"dh_{uuid4().hex}" for person in [owner, viewer, outsider]}
    client = httpx.Client(base_url=os.environ["PRELABEL_FAILURES_TEST_URL"], timeout=10)
    try:
        with database.comparison_connection() as connection:
            for person, key in keys.items():
                connection.execute("INSERT INTO users(user_id,display_name,api_key_hash) VALUES(%s,%s,%s)",
                    (person, str(person), hash_api_key(key)))
            connection.execute("INSERT INTO datasets(dataset_id,owner_id,slug,pretty_name) VALUES(%s,%s,%s,%s)",
                (dataset, owner, str(dataset), "Prelabel failures integration"))
            connection.execute("INSERT INTO dataset_members(dataset_id,user_id,role,added_by) VALUES(%s,%s,'viewer',%s)",
                (dataset, viewer, owner))
            for run in [first, second, empty]:
                connection.execute("INSERT INTO prelabel_runs(run_id,dataset_id,status,n_total,created_by) "
                    "VALUES(%s,%s,'failed',55,'integration')", (run, dataset))
            for index in range(52):
                connection.execute("INSERT INTO prelabel_run_items(run_id,content_sha256,original_name,status,retry_count,error_msg,failed_at) "
                    "VALUES(%s,%s,%s,'failed',3,%s,clock_timestamp())", (first, f"{index:064x}", "ảnh trùng tên.png",
                    f"HTTP 401: image={index}\nEndpoint rejected the request; response={{\"error\":\"unauthorized\"}}"))
            connection.execute("INSERT INTO prelabel_run_items(run_id,content_sha256,original_name,status,retry_count) "
                "VALUES(%s,%s,'legacy.png','failed',0)", (second, "a" * 64))
            for index, status in enumerate(["pending", "claimed", "done", "cancelled"], start=52):
                connection.execute("INSERT INTO prelabel_run_items(run_id,content_sha256,original_name,status,error_msg) "
                    "VALUES(%s,%s,'excluded.png',%s,'previous retry failed')", (first, f"{index:064x}", status))
        headers = {"X-API-Key": keys[owner]}
        path = f"/v1/prelabel/runs/{first}/failures"
        response = client.get(path, params={"limit": 50, "offset": 0}, headers=headers)
        assert response.status_code == 200, response.text
        page = response.json()
        assert page["total"] == 52 and len(page["items"]) == 50
        assert page["items"][0]["content_sha256"] == "0" * 64
        assert page["items"][0]["error_msg"].startswith("HTTP 401: image=0\n")
        assert page["items"][0]["retry_count"] == 3 and page["items"][0]["failed_at"]
        tail = client.get(path, params={"limit": 50, "offset": 50}, headers=headers).json()
        assert tail["total"] == 52 and len(tail["items"]) == 2
        assert not ({row["content_sha256"] for row in page["items"]} & {row["content_sha256"] for row in tail["items"]})
        beyond = client.get(path, params={"limit": 50, "offset": 100}, headers=headers).json()
        assert beyond == {"total": 52, "items": []}
        legacy = client.get(f"/v1/prelabel/runs/{second}/failures?limit=50&offset=0", headers=headers).json()
        assert legacy["total"] == 1 and legacy["items"][0]["error_msg"] is None
        assert legacy["items"][0]["failed_at"] is None
        assert client.get(f"/v1/prelabel/runs/{empty}/failures?limit=50&offset=0", headers=headers).json() == {"total": 0, "items": []}
        assert client.get(path+"?limit=50&offset=0", headers={"X-API-Key": keys[viewer]}).status_code == 200
        assert client.get(path+"?limit=50&offset=0", headers={"X-API-Key": keys[outsider]}).status_code == 403
        assert client.get(path+"?limit=50&offset=0").status_code == 401
        assert client.get(f"/v1/prelabel/runs/{uuid4()}/failures?limit=50&offset=0", headers=headers).status_code == 404
        for params in [{"limit": 101, "offset": 0}, {"limit": 0, "offset": 0}, {"limit": 50, "offset": -1}, {}]:
            assert client.get(path, params=params, headers=headers).status_code == 422
    finally:
        client.close()
        with database.comparison_connection() as connection:
            connection.execute("DELETE FROM prelabel_runs WHERE dataset_id=%s", (dataset,))
            connection.execute("DELETE FROM datasets WHERE dataset_id=%s", (dataset,))
            connection.execute("DELETE FROM users WHERE user_id=ANY(%s)", (list(keys),))
        database.close()
