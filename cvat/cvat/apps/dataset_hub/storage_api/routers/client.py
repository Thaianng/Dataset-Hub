"""Distribute the remote CLI from the same server version as its API."""

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from storage_api.native_database import NativeDatabaseRoute
from fastapi.responses import FileResponse

from storage_api.deps import current_user

router = APIRouter(route_class=NativeDatabaseRoute)
WHEEL_DIRECTORY = Path(__file__).resolve().parents[1] / "client_dist"


@router.get("/v1/client/python")
def download_python_client(request: Request) -> FileResponse:
    if current_user(request) is None:
        raise HTTPException(status_code=403, detail="A Dataset Hub account is required to download the CLI")
    wheels = sorted(WHEEL_DIRECTORY.glob("dataset_hub_cli-*.whl"))
    if len(wheels) != 1:
        raise HTTPException(status_code=503, detail=f"CLI package is unavailable: found={len(wheels)}")
    wheel = wheels[0]
    return FileResponse(wheel, media_type="application/zip", filename=wheel.name,
        headers={"Cache-Control": "no-store"})
