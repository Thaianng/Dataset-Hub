from fastapi import APIRouter, HTTPException, Request, status
from storage_api.native_database import NativeDatabaseRoute
from fastapi.responses import Response

from storage_api.deps import Sha256Path, context, require_blob_access, require_owner
from storage_api.errors import (
    CursorValidationError,
    ObjectMissingError,
    ObjectTooLargeError,
)
from storage_api.models import (
    AliasItem,
    ImageResponse,
    SearchRequest,
    SearchResponse,
    StatsResponse,
)
from storage_api.thumbnail import MAX_THUMBNAIL_BYTES, create_thumbnail

router = APIRouter(route_class=NativeDatabaseRoute)


# ── Query ──────────────────────────────────────────────────────────────────────
@router.post("/v1/assets/search", response_model=SearchResponse)
def search_assets(body: SearchRequest, request: Request) -> SearchResponse:
    storage = context(request)
    # SearchRequest.dataset_id là bắt buộc (không None) — luôn thao tác trên
    # đúng 1 dataset, nên kiểm quyền y hệt route có dataset_id trong path.
    require_owner(storage, request, body.dataset_id, min_role="viewer")
    try:
        page = storage.database.search(body)
    except CursorValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    # Presign là tính HMAC cục bộ, không gọi network — an toàn cho tới limit
    # tối đa 500 item/trang mà không cần cache hay giới hạn riêng.
    items = [
        AliasItem(
            **row.__dict__,
            url=storage.s3.presign_preview_get(row.s3_bucket, row.s3_key),
        )
        for row in page.items
    ]
    return SearchResponse(items=items, next_cursor=page.next_cursor)


@router.get("/v1/images/{content_sha256}", response_model=ImageResponse)
def get_image(content_sha256: Sha256Path, request: Request) -> ImageResponse:
    storage = context(request)
    content_hash = bytes.fromhex(content_sha256)
    require_blob_access(storage, request, content_hash)
    row = storage.database.image(content_hash)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"image does not exist: content_sha256={content_sha256!r}",
        )
    return ImageResponse(
        **row,
        url=storage.s3.presign_preview_get(str(row["s3_bucket"]), str(row["s3_key"])),
    )


@router.get("/v1/images/{content_sha256}/thumbnail", response_class=Response)
def get_image_thumbnail(content_sha256: Sha256Path, request: Request) -> Response:
    storage = context(request)
    require_blob_access(storage, request, bytes.fromhex(content_sha256))
    row = storage.database.image(bytes.fromhex(content_sha256))
    if row is None or row["status"] != "active":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"active image does not exist: content_sha256={content_sha256!r}",
        )

    thumbnail_key = storage.s3.thumbnail_key(content_sha256)
    try:
        if storage.s3.thumbnail_exists(thumbnail_key):
            content = storage.s3.read_object(
                storage.s3.bucket,
                thumbnail_key,
                MAX_THUMBNAIL_BYTES,
                "MAX_THUMBNAIL_BYTES",
            )
        else:
            source = storage.s3.read_object(
                str(row["s3_bucket"]),
                str(row["s3_key"]),
                storage.settings.max_image_bytes,
                "MAX_IMAGE_BYTES",
            )
            content = create_thumbnail(source)
            storage.s3.put_thumbnail(thumbnail_key, content)
    except ObjectTooLargeError as error:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(error),
        ) from error
    except ObjectMissingError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(error),
        ) from error

    return Response(
        content=content,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-store, max-age=0, must-revalidate",
            "Pragma": "no-cache",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/v1/stats", response_model=StatsResponse)
def get_stats(request: Request) -> StatsResponse:
    return context(request).database.stats()
