"""/api/schema/ is built once per process and survives concurrent first requests; Hub views stay out of it.
/api/lambda/functions reports no functions (not a 503) when no serverless backend is deployed."""

import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import django
import requests

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "cvat.settings.production")
django.setup()

from django.contrib.auth import get_user_model

from cvat.apps.engine.api_schema import CachedSchemaView, exclude_hub_endpoints

BASE = "http://localhost:8080"


def test_concurrent_schema_requests_all_succeed_without_hub_paths():
    CachedSchemaView._schemas.clear()  # only this process; the server keeps its own copy
    url = f"{BASE}/api/schema/?scheme=json"
    with ThreadPoolExecutor(6) as pool:
        responses = list(pool.map(lambda _: requests.get(url, timeout=120), range(6)))
    assert [response.status_code for response in responses] == [200] * 6
    paths = responses[0].json()["paths"]
    assert "/api/tasks" in paths
    assert not [path for path in paths if path.startswith("/api/dataset-hub/")]


def test_hub_endpoints_are_excluded():
    endpoints = [("/api/dataset-hub/v1/partners", "", "GET", None), ("/api/tasks", "", "GET", None)]
    assert [endpoint[0] for endpoint in exclude_hub_endpoints(endpoints)] == ["/api/tasks"]


def test_lambda_functions_empty_without_serverless():
    assert not os.environ.get("CVAT_SERVERLESS")
    name, password = f"schema-{uuid4().hex[:8]}", "Zx9-quiet-harbor-71"
    person = get_user_model().objects.create_user(username=name, password=password, email="")
    try:
        session = requests.Session()
        assert session.post(f"{BASE}/api/auth/login", json={"username": name, "password": password}).status_code == 200
        assert session.head(f"{BASE}/api/lambda/functions?org=").status_code == 200
        response = session.get(f"{BASE}/api/lambda/functions")
        assert response.status_code == 200 and response.json() == []
    finally:
        person.delete()
