"""Verify API key replacement leaves CVAT login and identity unchanged."""

import json
import os
import secrets
from pathlib import Path
from uuid import uuid4

import pytest
import requests

from test_cvat_integration import Credentials, login, require_status


@pytest.mark.skipif(not os.environ.get("CVAT_INTEGRATION_ADMIN"), reason="Requires live CVAT")
def test_admin_rotates_api_key_without_changing_password_or_identity() -> None:
    url = os.environ["CVAT_INTEGRATION_URL"].rstrip("/")
    admin = login(url, Credentials.model_validate_json(Path(os.environ["CVAT_INTEGRATION_ADMIN"]).read_bytes()))
    hub = f"{url}/api/dataset-hub/v1"
    credentials = Credentials(username=f"key-test-{uuid4().hex[:12]}", password=secrets.token_urlsafe(24))
    user = require_status(admin.post(f"{hub}/admin/users", json={**credentials.model_dump(),
        "display_name": credentials.username, "is_admin": False}, timeout=30), 201).json()
    target = f"{hub}/admin/users/{user['user_id']}"
    try:
        original = require_status(requests.get(f"{url}/v1/me", headers={"X-API-Key": user["api_key"]}, timeout=30), 200).json()
        session = login(url, credentials)
        require_status(session.post(f"{target}/api-key", timeout=30), 403)
        require_status(requests.post(f"{target}/api-key", timeout=30), 401)
        response = require_status(admin.post(f"{target}/api-key", timeout=30), 200)
        assert response.headers["Cache-Control"] == "no-store"
        regenerated = response.json()
        assert regenerated["user_id"] == user["user_id"]
        assert regenerated["api_key"] != user["api_key"]
        require_status(requests.get(f"{url}/v1/me", headers={"X-API-Key": user["api_key"]}, timeout=30), 401)
        identity = require_status(requests.get(f"{url}/v1/me", headers={"X-API-Key": regenerated["api_key"]}, timeout=30), 200).json()
        assert identity == original
        logged_in = login(url, credentials)
        assert require_status(logged_in.get(f"{hub}/me", timeout=30), 200).json() == original
        assert require_status(session.get(f"{hub}/me", timeout=30), 200).json() == original
    finally:
        require_status(admin.delete(target, timeout=30), 204)
    require_status(admin.post(f"{target}/api-key", timeout=30), 404)
