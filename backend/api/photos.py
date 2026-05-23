"""
Photos API — GET /photos and GET /photos/{photo_id}
"""
from datetime import datetime
from typing import Literal
from functools import partial

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database import get_db
from backend.dependencies import get_current_user_id
from backend.models.photo import Photo

router = APIRouter(prefix="/photos", tags=["photos"])


def _resolve_thumbnail_url(photo: Photo, request_base: str = "") -> str | None:
    """把 r2:// 協議轉成後端 proxy URL，其他服務的 URL 直接回傳。"""
    url = photo.thumbnail_url
    if not url:
        return None
    if url.startswith("r2://"):
        # r2://bucket/key → /api/v1/photos/{id}/thumbnail
        return f"/api/v1/photos/{photo.id}/thumbnail"
    return url


class PhotoResponse(BaseModel):
    id: str
    user_id: str
    service: str
    remote_id: str
    filename: str | None
    file_size: int | None
    width: int | None
    height: int | None
    taken_at: datetime | None
    synced_at: datetime | None
    thumbnail_url: str | None
    phash: str | None

    model_config = {"from_attributes": True}


@router.get("", response_model=list[PhotoResponse])
async def list_photos(
    service: str | None = Query(None, description="Filter by service name"),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=500),
    sort_by: Literal["taken_at", "synced_at"] = Query("synced_at"),
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):

    stmt = select(Photo).where(Photo.user_id == user_id)

    if service:
        stmt = stmt.where(Photo.service == service)

    if sort_by == "taken_at":
        stmt = stmt.order_by(Photo.taken_at.desc().nulls_last())
    else:
        stmt = stmt.order_by(Photo.synced_at.desc().nulls_last())

    offset = (page - 1) * limit
    stmt = stmt.offset(offset).limit(limit)

    result = await db.execute(stmt)
    photos = result.scalars().all()
    responses = []
    for p in photos:
        r = PhotoResponse.model_validate(p)
        r.thumbnail_url = _resolve_thumbnail_url(p)
        responses.append(r)
    return responses


@router.get("/{photo_id}/thumbnail")
async def get_photo_thumbnail(
    photo_id: str,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    """為 R2 照片動態產生 presigned URL 並 redirect。"""
    import asyncio
    result = await db.execute(
        select(Photo).where(Photo.id == photo_id, Photo.user_id == user_id)
    )
    photo = result.scalar_one_or_none()
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")

    url = photo.thumbnail_url or ""
    if not url.startswith("r2://"):
        return RedirectResponse(url=url)

    # r2://bucket/key → presigned URL
    rest = url[5:]  # 移除 r2://
    bucket, key = rest.split("/", 1)

    from backend.config import get_settings
    from backend.adapters.cloudflare_r2 import CloudflareR2Adapter
    settings = get_settings()
    adapter = CloudflareR2Adapter(
        access_key=settings.r2_access_key,
        secret_key=settings.r2_secret_key,
        endpoint=settings.r2_endpoint,
        bucket=bucket,
    )
    presigned = await adapter.get_thumbnail_url(key)
    return RedirectResponse(url=presigned)


@router.get("/{photo_id}", response_model=PhotoResponse)
async def get_photo(
    photo_id: str,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    result = await db.execute(
        select(Photo).where(Photo.id == photo_id, Photo.user_id == user_id)
    )
    photo = result.scalar_one_or_none()
    if not photo:
        raise HTTPException(status_code=404, detail="Photo not found")

    r = PhotoResponse.model_validate(photo)
    r.thumbnail_url = _resolve_thumbnail_url(photo)
    return r
