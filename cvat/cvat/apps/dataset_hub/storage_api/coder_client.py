"""Read the single configured Coder workspace without exposing its credential."""

import logging
import os
import subprocess
import time
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, SecretStr

logger = logging.getLogger(__name__)


class CoderBuild(BaseModel):
    model_config = ConfigDict(extra="ignore")
    status: str


class CoderWorkspace(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: UUID
    name: str
    owner_name: str
    template_name: str
    latest_build: CoderBuild


class CoderWorkspaces(BaseModel):
    model_config = ConfigDict(extra="ignore")
    workspaces: list[CoderWorkspace]


class CoderConnectionError(RuntimeError):
    pass


class CoderConnector:
    def __init__(self, url: str, token: SecretStr):
        self.url = url.rstrip("/")
        self.token = token

    def workspace(self) -> CoderWorkspace:
        path = "/api/v2/workspaces"
        for attempt in range(1, 4):
            try:
                response = httpx.get(self.url + path, headers={
                    "Coder-Session-Token": self.token.get_secret_value(),
                }, timeout=15, follow_redirects=False)
                response.raise_for_status()
                workspaces = CoderWorkspaces.model_validate(response.json()).workspaces
                if len(workspaces) != 1:
                    raise CoderConnectionError(f"Expected exactly one Coder workspace; found {len(workspaces)}")
                return workspaces[0]
            except (httpx.HTTPStatusError, httpx.TransportError) as error:
                code = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None
                detail = error.response.text[:500] if isinstance(error, httpx.HTTPStatusError) else str(error)
                detail = detail.replace(self.token.get_secret_value(), "<redacted>")
                if attempt == 3 or (code is not None and code < 500 and code != 429):
                    raise CoderConnectionError(f"Coder GET {path} failed: status={code}, response={detail}") from error
                logger.warning("Coder request will be retried", extra={"path": path, "status": code, "attempt": attempt})
                time.sleep(attempt)
        raise CoderConnectionError("Coder workspace request exhausted its attempts")

    def run(self, workspace: CoderWorkspace, script: str, timeout: float = 30, stdin_text: str | None = None) -> str:
        """Run a fixed script in the workspace over `coder ssh`; never pass user input into `script`.

        Secrets go through `stdin_text`, never the script, so they stay out of process arguments."""
        target = f"{workspace.owner_name}/{workspace.name}"
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": "/tmp",
            "CODER_URL": self.url, "CODER_SESSION_TOKEN": self.token.get_secret_value(),
            "CODER_CONFIG_DIR": "/tmp/dataset-hub-coder"}
        try:
            # uvicorn serves on fd 0 (`--fd 0`); an inherited stdin makes `coder ssh` fail reading the socket.
            stdin = {"input": stdin_text} if stdin_text is not None else {"stdin": subprocess.DEVNULL}
            result = subprocess.run(["coder", "ssh", target, "--", script], env=env, **stdin,
                capture_output=True, text=True, timeout=timeout, check=False)
        except FileNotFoundError as error:
            raise CoderConnectionError("Coder CLI is not installed on the server") from error
        except subprocess.TimeoutExpired as error:
            raise CoderConnectionError(f"Coder ssh {target} timed out after {timeout:g}s") from error
        if result.returncode != 0:
            detail = result.stderr[-500:].replace(self.token.get_secret_value(), "<redacted>").strip()
            if stdin_text:
                detail = detail.replace(stdin_text.strip(), "<redacted>")
            raise CoderConnectionError(f"Coder ssh {target} failed: exit={result.returncode}, stderr={detail}")
        return result.stdout


def configured_coder() -> CoderConnector:
    token = os.environ.get("CODER_SESSION_TOKEN", "")
    if not token:
        raise CoderConnectionError("CODER_SESSION_TOKEN is missing from the server environment")
    return CoderConnector(os.environ.get("CODER_URL", "https://coder.vts-ai.space"), SecretStr(token))
