"""Run tokens may reach only the CLI download routes of their pinned versions; job scripts must parse."""

import subprocess
from datetime import UTC, datetime
from uuid import uuid4

from storage_api.training import TrainingPlan
from storage_api.training_prepare import launch_script, parse_status, status_script
from storage_api.training_tokens import run_token_allows

DATASET = uuid4()
OTHER = uuid4()
PAIRS = frozenset({(DATASET, "v1.0.0")})


def test_download_routes_of_pinned_version_are_allowed() -> None:
    assert run_token_allows("GET", "/v1/client/python", PAIRS)
    assert run_token_allows("GET", f"/v1/datasets/{DATASET}", PAIRS)
    assert run_token_allows("GET", f"/v1/datasets/{DATASET}/versions", PAIRS)
    assert run_token_allows("GET", f"/v1/datasets/{DATASET}/versions/v1.0.0/members", PAIRS)
    assert run_token_allows("GET", f"/v1/datasets/{DATASET}/versions/v1.0.0/manifest", PAIRS)
    assert run_token_allows("POST", "/v1/annotation-sets/search", PAIRS)


def test_everything_else_is_denied() -> None:
    denied = [
        ("GET", f"/v1/datasets/{DATASET}/versions/v2.0.0/members"),
        ("GET", f"/v1/datasets/{OTHER}"),
        ("GET", f"/v1/datasets/{OTHER}/versions/v1.0.0/members"),
        ("GET", f"/v1/datasets/{DATASET}/versions/v2.0.0/manifest"),
        ("GET", f"/v1/datasets/{OTHER}/versions/v1.0.0/manifest"),
        ("GET", f"/v1/datasets/{DATASET}/image-orientations"),
        ("DELETE", f"/v1/datasets/{DATASET}"),
        ("PATCH", f"/v1/datasets/{DATASET}"),
        ("GET", "/v1/training/plans"),
        ("POST", "/v1/training/plans"),
        ("GET", "/v1/admin/users"),
        ("POST", "/v1/datasets/search"),
        ("GET", f"/v1/datasets/{DATASET}/versions/v1.0.0/members/extra"),
        ("GET", "/v1/datasets/not-a-uuid-but-thirty-six-characters!!"),
    ]
    for method, path in denied:
        assert not run_token_allows(method, path, PAIRS), (method, path)


def plan() -> TrainingPlan:
    return TrainingPlan.model_validate({
        "id": str(uuid4()), "created_at": datetime.now(UTC).isoformat(), "created_by": str(uuid4()),
        "workspace_id": str(uuid4()), "workspace": "idp-lab/frontier", "status": "draft", "config": {"model": "m"},
        "draft": {"name": "n", "recipe": "kie", "seed": 1, "yaml_config": "model: m",
            "sources": [{"dataset_id": str(DATASET), "version": "v1.0.0 'quoted'", "take_percent": 100, "train": 80, "val": 10, "test": 10}]},
        "sources": [{"dataset_id": str(DATASET), "version": "v1.0.0 'quoted'", "take_percent": 100, "train": 80, "val": 10,
            "test": 10, "content_digest": "d", "members_snapshot_id": "s", "member_count": 3}],
    })


def test_generated_scripts_are_valid_bash_and_carry_no_token() -> None:
    launch = launch_script(plan(), "http://hub:8086")
    assert "dhrun_" not in launch
    for script in (launch, status_script(uuid4())):
        subprocess.run(["bash", "-n"], input=script, text=True, check=True)
    job = launch.split("<<'DATASET_HUB_JOB'\n", 1)[1].split("DATASET_HUB_JOB\n", 1)[0]
    subprocess.run(["bash", "-n"], input=job, text=True, check=True)
    assert "--version 'v1.0.0 '\"'\"'quoted'\"'\"''" in job


def test_status_parsing() -> None:
    assert parse_status("@@none\n").state == "none"
    running = '{"state":"running","step":"download 1/2","updated_at":"2026-09-24T03:00:00Z"}\n@@alive\nyes\n@@size\n2048\n@@log\n== download\n'
    status = parse_status(running)
    assert (status.state, status.step, status.data_bytes, status.log_tail) == ("running", "download 1/2", 2048, "== download")
    dead = parse_status(running.replace("@@alive\nyes", "@@alive\nno"))
    assert dead.state == "failed" and dead.step == "interrupted during download 1/2"
    done = parse_status('{"state":"succeeded","step":"done","updated_at":"2026-09-24T03:00:00Z"}\n@@alive\nno\n@@size\n\n@@log\n')
    assert done.state == "succeeded" and done.data_bytes is None
