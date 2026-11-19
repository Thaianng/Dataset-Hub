"""Stream ZIP downloads without buffering the whole archive in the ASGI proxy."""

import os
from uuid import UUID

import httpx
from asgiref.sync import async_to_sync
from django.http import HttpResponse, StreamingHttpResponse
from fastapi import HTTPException
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from storage_api.app import app as hub_application
from storage_api.dataset_download import download_chunks_async, download_headers
from storage_api.dataset_exports import ExportStatus
from storage_api.deps import StorageContext

from cvat.apps.dataset_hub import audit
from cvat.apps.iam.dataset_hub import invoke_hub


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def download(request: Request, dataset_id: UUID, export_id: UUID) -> HttpResponse | Response:
    # Authenticate and authorize through the same middleware and status route as every Hub request.
    prepared = httpx.Request("GET",f"http://dataset-hub/v1/datasets/{dataset_id}/exports/{export_id}",headers={
        "X-CVAT-Proxy-Secret":os.environ["CVAT_PROXY_SECRET"],"X-CVAT-User-ID":str(request.user.pk),
    })
    authorized = async_to_sync(invoke_hub)(prepared)
    if authorized.status_code != 200:
        return HttpResponse(authorized.content,status=authorized.status_code,content_type="application/json")
    status = ExportStatus.model_validate_json(authorized.content)
    storage: StorageContext = hub_application.state.storage
    try:
        headers = download_headers(storage,status)
    except HTTPException as error:
        return Response({"detail":error.detail},status=error.status_code)
    audit.record(request, "data", "dataset.export_downloaded", target=status.filename, detail={
        "dataset_id": str(dataset_id), "export_id": str(export_id), "dataset_version": status.dataset_version,
        "size_bytes": status.size_bytes, "n_images": status.n_images, "via": "ui"})
    return StreamingHttpResponse(download_chunks_async(storage,status),content_type="application/zip",headers=headers)
