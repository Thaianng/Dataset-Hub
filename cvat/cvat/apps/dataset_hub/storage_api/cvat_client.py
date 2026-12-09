"""CVAT REST connector for Dataset Hub annotation workspaces.

The caller persists task IDs before uploading data. Task creation is deliberately
not replayed after an ambiguous network failure: creating a second remote task
would duplicate work. Idempotent reads, updates and deletes retry transient errors.
"""

from __future__ import annotations

import logging
import json
import os
import time
from typing import Literal
from uuid import UUID
from urllib.parse import urlencode

import requests
from pydantic import BaseModel, ConfigDict, Field, JsonValue
from storage_api.native_database import release_native_connection_for_http

logger = logging.getLogger(__name__)


class CVATError(RuntimeError):
    """CVAT rejected a request or did not finish an asynchronous operation."""


class CVATRequestError(CVATError):
    def __init__(self, method: str, path: str, status_code: int, response_body: str) -> None:
        self.status_code = status_code
        super().__init__(f"CVAT {method} {path}: status={status_code}, response={response_body}")


class CreatedCVATAccount(BaseModel):
    id: int = Field(gt=0)
    keycloak_subject: UUID | None


class CVATCloudBinding(BaseModel):
    id: int = Field(gt=0)
    bucket: str = Field(min_length=1)
    prefix: str = Field(min_length=1)


def create_cvat_account(hub_user_id: UUID, display_name: str, username: str, password: str, email: str, is_admin: bool, is_annotator: bool) -> CreatedCVATAccount:
    payload = {
        "hub_user_id": str(hub_user_id), "display_name": display_name, "username": username,
        "password": password, "email": email, "is_admin": is_admin, "is_annotator": is_annotator,
    }
    if os.environ.get("DJANGO_SETTINGS_MODULE"):
        from cvat.apps.iam.dataset_hub import create_native_account
        from rest_framework.exceptions import ValidationError

        try:
            return CreatedCVATAccount.model_validate(create_native_account(payload).data)
        except ValidationError as error:
            raise CVATRequestError("POST", "dataset-hub/accounts", 400, json.dumps(error.detail)) from error
    response = configured_cvat().request("POST", "dataset-hub/accounts", payload)
    return CreatedCVATAccount.model_validate_json(response.content)


def cvat_account_emails(cvat_user_ids: list[int]) -> dict[int, str]:
    """Addresses live on CVAT users; read them in-process (empty for a standalone storage-api)."""
    if not cvat_user_ids or not os.environ.get("DJANGO_SETTINGS_MODULE"):
        return {}
    from django.contrib.auth import get_user_model

    return dict(get_user_model().objects.filter(pk__in=cvat_user_ids).values_list("pk", "email"))


def update_cvat_account_password(cvat_user_id: int, password: str) -> None:
    configured_cvat().request("POST", f"dataset-hub/accounts/{cvat_user_id}/password", {
        "password": password,
    })


def configured_cvat() -> CVATConnector:
    base_url = os.environ.get("CVAT_URL")
    token = os.environ.get("CVAT_ACCESS_TOKEN")
    if not base_url or not token:
        raise CVATError("Configure CVAT_URL and CVAT_ACCESS_TOKEN on storage-api before using CVAT")
    return CVATConnector(CVATConfig(
        base_url=base_url, token=token,
        timeout_seconds=60, operation_timeout_seconds=600,
    ))


class CVATConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    base_url: str = Field(min_length=1)
    token: str = Field(min_length=1)
    timeout_seconds: float = Field(gt=0)
    operation_timeout_seconds: float = Field(gt=0)


class CVATAttribute(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    id: int = Field(exclude=True)
    name: str
    mutable: bool
    input_type: str
    default_value: str
    values: list[str]


class CVATLabel(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    id: int
    name: str
    type: str
    color: str
    attributes: list[CVATAttribute]
    sublabels: list[CVATLabel]


class CVATTask(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    id: int
    project_id: int | None
    name: str
    data: int | None
    status: str
    updated_date: str


class CVATJob(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    id: int
    task_id: int
    type: str
    stage: str
    state: str
    start_frame: int
    stop_frame: int
    included_frames: list[int] | None = None
    updated_date: str


class CVATJobPage(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    results: list[CVATJob]
    next: str | None


class CVATProject(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    id: int
    name: str


class CVATRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    id: str
    status: Literal["queued", "started", "finished", "failed"]
    message: str
    result_url: str | None


class CVATRequestID(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    rq_id: str = Field(min_length=1)


class CVATLabelPage(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    results: list[CVATLabel]
    next: str | None


class CVATTaskPage(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    results: list[CVATTask]
    next: str | None


class CVATConnector:
    def __init__(self, config: CVATConfig) -> None:
        self.config = config

    def request(
        self, method: str, path: str, payload: dict[str, JsonValue] | None
    ) -> requests.Response:
        release_native_connection_for_http()
        attempts = 3 if method in {"GET", "PUT", "PATCH", "DELETE"} else 1
        for attempt in range(1, attempts + 1):
            try:
                response = requests.request(
                    method,
                    f"{self.config.base_url.rstrip('/')}/api/{path.lstrip('/')}",
                    headers={"Authorization": f"{'Bearer' if '.' in self.config.token else 'Token'} {self.config.token}"},
                    json=payload,
                    timeout=self.config.timeout_seconds,
                    allow_redirects=False,
                )
            except (requests.ConnectionError, requests.Timeout) as error:
                if attempt == attempts:
                    raise CVATError(f"CVAT {method} {path} failed: {error}") from error
                logger.warning("CVAT transport retry", extra={"method": method, "path": path, "attempt": attempt})
                time.sleep(attempt)
                continue
            if response.ok or (method == "DELETE" and response.status_code == 404):
                return response
            error = CVATRequestError(method, path, response.status_code, response.text)
            if response.status_code not in {408, 429, 500, 502, 503, 504} or attempt == attempts:
                raise error
            logger.warning("CVAT HTTP retry", extra={"method": method, "path": path, "attempt": attempt, "status": response.status_code})
            time.sleep(attempt)
        raise CVATError(f"CVAT {method} {path} exhausted request attempts")

    def create_project(self, name: str) -> CVATProject:
        return CVATProject.model_validate_json(self.request("POST", "projects", {"name": name}).content)

    def project(self, project_id: int) -> CVATProject:
        return CVATProject.model_validate_json(self.request("GET", f"projects/{project_id}", None).content)

    def delete_project(self, project_id: int) -> None:
        self.request("DELETE", f"projects/{project_id}", None)

    def move_task(self, task_id: int, project_id: int) -> CVATTask:
        return CVATTask.model_validate_json(self.request("PATCH", f"tasks/{task_id}", {"project_id": project_id}).content)

    def create_task(self, name: str, project_id: int, assignee_id: int) -> CVATTask:
        response = self.request("POST", "tasks", {
            "name": name,
            "project_id": project_id,
            "assignee_id": assignee_id,
        })
        return CVATTask.model_validate_json(response.content)

    def task(self, task_id: int) -> CVATTask:
        return CVATTask.model_validate_json(self.request("GET", f"tasks/{task_id}", None).content)

    def task_by_name(self, project_id: int, name: str) -> CVATTask | None:
        tasks: list[CVATTask] = []
        page = 1
        while True:
            query = urlencode({"project_id": project_id, "search": name, "page": page})
            result = CVATTaskPage.model_validate_json(self.request("GET", f"tasks?{query}", None).content)
            tasks.extend(task for task in result.results if task.name == name)
            if result.next is None:
                break
            page += 1
        if len(tasks) > 1:
            raise CVATError(f"Duplicate rebuild tasks: project_id={project_id}, name={name!r}, task_ids={[task.id for task in tasks]}")
        return tasks[0] if tasks else None

    def delete_task(self, task_id: int) -> None:
        self.request("DELETE", f"tasks/{task_id}", None)

    def cloud_binding(self) -> CVATCloudBinding:
        return CVATCloudBinding.model_validate_json(
            self.request("POST", "dataset-hub/storage", None).content
        )

    def attach_cloud_images(self, task_id: int, storage_id: int, keys: list[str]) -> str:
        return self.attach_cloud_image_jobs(task_id, storage_id, keys, [keys])

    def attach_cloud_image_jobs(self, task_id: int, storage_id: int, keys: list[str], jobs: list[list[str]]) -> str:
        response = self.request("POST", f"tasks/{task_id}/data", {
            "image_quality": 100, "server_files": keys, "cloud_storage_id": storage_id,
            # Keep the first image usable without downloading dozens of document pages.
            "chunk_size": 8, "use_cache": True, "sorting_method": "lexicographical",
            "job_file_mapping": jobs,
        })
        return CVATRequestID.model_validate_json(response.content).rq_id

    def request_status(self, request_id: str) -> CVATRequest | None:
        """The request's state, or None once CVAT no longer keeps it (expired or unknown)."""
        try:
            return CVATRequest.model_validate_json(self.request("GET", f"requests/{request_id}", None).content)
        except CVATRequestError as error:
            if error.status_code == 404:
                return None
            raise

    def wait_for_request(self, request_id: str) -> CVATRequest:
        deadline = time.monotonic() + self.config.operation_timeout_seconds
        while time.monotonic() < deadline:
            operation = CVATRequest.model_validate_json(
                self.request("GET", f"requests/{request_id}", None).content
            )
            if operation.status == "finished":
                return operation
            if operation.status == "failed":
                raise CVATError(f"CVAT request {request_id} failed: {operation.message}")
            time.sleep(1)
        raise CVATError(f"CVAT request {request_id} did not finish within {self.config.operation_timeout_seconds}s")

    def labels(self, task_id: int) -> list[CVATLabel]:
        return self.label_list(f"task_id={task_id}")

    def project_labels(self, project_id: int) -> list[CVATLabel]:
        return self.label_list(f"project_id={project_id}")

    def jobs(self, task_id: int) -> list[CVATJob]:
        jobs: list[CVATJob] = []
        page_number = 1
        while True:
            page = CVATJobPage.model_validate_json(self.request(
                "GET", f"jobs?task_id={task_id}&page={page_number}", None,
            ).content)
            jobs.extend(job for job in page.results if job.type == "annotation")
            if page.next is None:
                return jobs
            page_number += 1

    def label_list(self, query: str) -> list[CVATLabel]:
        page_number = 1
        labels: list[CVATLabel] = []
        while True:
            page = CVATLabelPage.model_validate_json(
                self.request("GET", f"labels?{query}&page={page_number}", None).content
            )
            labels.extend(page.results)
            if page.next is None:
                return labels
            page_number += 1

    def put_annotations(self, task_id: int, shapes: list[dict[str, JsonValue]]) -> None:
        self.request("PUT", f"tasks/{task_id}/annotations", {"version": 0, "shapes": shapes, "tracks": [], "tags": []})
