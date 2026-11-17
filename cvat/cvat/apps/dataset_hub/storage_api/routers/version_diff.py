"""Compare immutable image labels in bounded pages, ignoring record renumbering."""

import json
import hashlib
import time
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from storage_api.native_database import NativeDatabaseRoute
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from storage_api.deps import StorageContext, context, require_owner
from storage_api.models import AliasItem
from storage_api.comparison_models import ComparisonIndex, ComparisonSummary, IndexedLabel
from storage_api.comparison_builder import working_key
from storage_api.db.comparisons import JOIN, CHANGED, get_index, queue_index, summary
from storage_api.routers.versions import _require_version_by_dataset
from storage_api.workspace_models import ImageLabels
from storage_api.workspace_state import WorkspaceMember

router = APIRouter(route_class=NativeDatabaseRoute)


class VersionDiffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    before: str | None
    after: str | None
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=60)


class VersionImageChange(BaseModel):
    asset_id: str
    image: AliasItem
    image_before: AliasItem | None
    image_after: AliasItem | None
    image_changed: bool
    labels_changed: bool
    kind: Literal["added", "removed", "modified"]
    split_before: str | None
    split_after: str | None
    labels_before: list[ImageLabels]
    labels_after: list[ImageLabels]


class VersionImageChanges(ComparisonSummary):
    items: list[VersionImageChange]
    next_offset: int | None
    scanned: int
    total_candidates: int


EMPTY_HASH=hashlib.sha256(b"").digest()


from storage_api.label_semantics import label_content, normalize_geometry


def member_image(storage: StorageContext, member: WorkspaceMember) -> AliasItem:
    return AliasItem.model_validate({**member.model_dump(), "content_sha256": member.content_sha256.hex(),
        "attrs": json.loads(member.attrs_json), "url": storage.s3.presign_preview_get(member.s3_bucket, member.s3_key)})


def indexed_page(storage: StorageContext, before: ComparisonIndex, after: ComparisonIndex, offset: int, limit: int) -> VersionImageChanges:
    totals=summary(storage.database,before,after)
    with storage.database.comparison_connection() as connection:
        rows=connection.execute(f"SELECT coalesce(b.asset_id,a.asset_id),b.member,a.member,b.labels,a.labels,b.label_hash,a.label_hash {JOIN} "
            f"WHERE {CHANGED} ORDER BY coalesce(b.asset_id,a.asset_id) OFFSET %s LIMIT %s",
            (before.index_key,after.index_key,after.kind=="working",offset,limit)).fetchall()
        items=[]
        for key,old_raw,new_raw,old_refs,new_refs,old_hash,new_hash in rows:
            old=WorkspaceMember.model_validate(old_raw) if old_raw else None
            new=WorkspaceMember.model_validate(new_raw) if new_raw else None
            sides=[]
            for refs in (old_refs or [],new_refs or []):
                labels=[]
                for raw in refs:
                    reference=IndexedLabel.model_validate(raw)
                    cached=connection.execute("SELECT label FROM comparison_label_rows WHERE artifact_key=%s AND reference=%s",
                        (reference.artifact,reference.reference)).fetchone()
                    if cached is None:
                        raise ValueError(f"Indexed label row disappeared: artifact={reference.artifact},reference={reference.reference}")
                    records=cached[0] if isinstance(cached[0],list) else [cached[0]]
                    labels.extend(ImageLabels.model_validate({**reference.revision,"label":record}) for record in records)
                sides.append(labels)
            old_image=member_image(storage,old) if old else None
            new_image=member_image(storage,new) if new else None
            items.append(VersionImageChange(asset_id=str(key),image=new_image or old_image,image_before=old_image,image_after=new_image,
                image_changed=old is None or new is None or old.content_sha256!=new.content_sha256,
                labels_changed=(bytes(old_hash) if old_hash is not None else EMPTY_HASH)!=(bytes(new_hash) if new_hash is not None else EMPTY_HASH),
                kind="added" if old is None else "removed" if new is None else "modified",
                split_before=old.split if old else None,
                split_after=(old.split if old and new and after.kind=="working" and not new.split else new.split) if new else None,
                labels_before=sides[0],labels_after=sides[1]))
    scanned=totals.images_before+totals.added_count
    return VersionImageChanges(**totals.model_dump(),items=items,scanned=scanned,total_candidates=scanned,
        next_offset=offset+limit if offset+limit<totals.changed_count else None)


def select_index(storage: StorageContext,dataset_id: UUID,version: str | None,kind: str) -> ComparisonIndex:
    if version is not None:
        row=_require_version_by_dataset(storage,dataset_id,version)
        key=f"v3:{dataset_id}:{row['members_snapshot_id']}:{row['manifest_sha256']}"
        return queue_index(storage.database,key,dataset_id,version,"version",None,int(row["member_count"]))
    if kind=="empty":
        return queue_index(storage.database,f"v3:{dataset_id}:empty",dataset_id,None,"empty",None,0)
    key,revision=working_key(storage,dataset_id)
    return queue_index(storage.database,key,dataset_id,None,"working",revision,0)


class ComparisonRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    before: str | None
    after: str | None


class ComparisonTicket(BaseModel):
    before_key: str
    after_key: str


class ComparisonProgress(BaseModel):
    state: str
    processed: int
    total: int
    error: str | None
    result: VersionImageChanges | None


@router.post("/v1/datasets/{dataset_id}/versions/comparisons",response_model=ComparisonTicket)
def start_comparison(dataset_id: UUID,body: ComparisonRequest,request: Request) -> ComparisonTicket:
    storage=context(request)
    require_owner(storage,request,dataset_id,min_role="viewer")
    try:
        before=select_index(storage,dataset_id,body.before,"empty")
        after=select_index(storage,dataset_id,body.after,"working")
    except ValueError as error:
        raise HTTPException(409,str(error)) from error
    return ComparisonTicket(before_key=before.index_key,after_key=after.index_key)


@router.get("/v1/datasets/{dataset_id}/versions/comparisons",response_model=ComparisonProgress)
def comparison_progress(dataset_id: UUID,request: Request,before_key: str,after_key: str,offset: int=Query(0,ge=0),limit: int=Query(30,ge=1,le=60)) -> ComparisonProgress:
    storage=context(request)
    require_owner(storage,request,dataset_id,min_role="viewer")
    try:
        indexes=[get_index(storage.database,key) for key in (before_key,after_key)]
    except ValueError as error:
        raise HTTPException(404,str(error)) from error
    if any(index.dataset_id!=dataset_id for index in indexes):
        raise HTTPException(403,"Comparison indexes belong to a different dataset")
    for index in indexes:
        if index.kind=="working":
            try:
                current=working_key(storage,dataset_id)[0]
            except ValueError as error:
                raise HTTPException(409,str(error)) from error
            if current!=index.index_key:
                raise HTTPException(409,"Bản đang làm đã thay đổi. Mở lại so sánh để lấy dữ liệu mới.")
    failed=next((index for index in indexes if index.state=="failed"),None)
    failure=failed.error if failed else None
    ready=all(index.state=="ready" for index in indexes)
    return ComparisonProgress(state="failed" if failed else "ready" if ready else "building",
        processed=sum(index.processed for index in indexes),total=sum(index.total for index in indexes),error=failure,
        result=indexed_page(storage,*indexes,offset,limit) if ready else None)


@router.post("/v1/datasets/{dataset_id}/versions/comparisons/retry")
def retry_comparison(dataset_id: UUID,body: ComparisonTicket,request: Request) -> ComparisonTicket:
    storage=context(request)
    require_owner(storage,request,dataset_id,min_role="viewer")
    for key in (body.before_key,body.after_key):
        try:
            index=get_index(storage.database,key)
        except ValueError as error:
            raise HTTPException(404,str(error)) from error
        if index.dataset_id!=dataset_id:
            raise HTTPException(403,"Comparison index belongs to a different dataset")
    with storage.database.comparison_connection() as connection:
        connection.execute("UPDATE comparison_indexes SET state='queued',error=NULL,processed=0 WHERE index_key=ANY(%s) AND state='failed'",
            ([body.before_key,body.after_key],))
    return body


@router.post("/v1/datasets/{dataset_id}/versions/diff",response_model=VersionImageChanges)
def version_image_changes(dataset_id: UUID,body: VersionDiffRequest,request: Request) -> VersionImageChanges:
    """Compatibility endpoint; clients needing progress use the comparison ticket API."""
    ticket=start_comparison(dataset_id,ComparisonRequest(before=body.before,after=body.after),request)
    deadline=time.monotonic()+90
    while time.monotonic()<deadline:
        progress=comparison_progress(dataset_id,request,ticket.before_key,ticket.after_key,body.offset,body.limit)
        if progress.result is not None:
            return progress.result
        if progress.error:
            raise HTTPException(422,progress.error)
        time.sleep(0.25)
    raise HTTPException(503,"Comparison index is still building; use /versions/comparisons to monitor progress")
