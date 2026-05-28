"""
Duplicates API:
  POST /duplicates/scan
  GET  /duplicates
  DELETE /duplicates/{group_id}/{photo_id}
"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database import get_db
from backend.dependencies import get_current_user_id
from backend.models.duplicate_group import DuplicateGroup, DuplicateMember
from backend.models.photo import Photo
from backend.services.dedup import run_dedup_scan

router = APIRouter(prefix="/duplicates", tags=["duplicates"])


class PhotoSummary(BaseModel):
    id: str
    service: str
    filename: str | None
    thumbnail_url: str | None
    remote_id: str

    model_config = {"from_attributes": True}


class DuplicateGroupResponse(BaseModel):
    group_id: str
    detected_at: datetime
    members: list[PhotoSummary]


@router.post("/scan")
async def scan_duplicates(
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    """Trigger a duplicate scan for the current user."""
    await run_dedup_scan(user_id, db)
    return {"status": "completed"}


@router.get("", response_model=list[DuplicateGroupResponse])
async def list_duplicates(
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    """List all duplicate groups with member photo details."""
    # Query 1: all groups for this user
    groups_result = await db.execute(
        select(DuplicateGroup)
        .where(DuplicateGroup.user_id == user_id)
        .order_by(DuplicateGroup.detected_at.desc())
    )
    groups = groups_result.scalars().all()
    if not groups:
        return []

    group_ids = [g.id for g in groups]

    # Query 2: all members + their photos in one JOIN (replaces N*M queries)
    rows_result = await db.execute(
        select(DuplicateMember, Photo)
        .join(Photo, DuplicateMember.photo_id == Photo.id)
        .where(DuplicateMember.group_id.in_(group_ids))
    )
    rows = rows_result.all()

    # Group members by group_id
    members_by_group: dict[str, list[PhotoSummary]] = {g.id: [] for g in groups}
    for member, photo in rows:
        url = photo.thumbnail_url or ""
        if url.startswith("r2://"):
            url = f"/api/v1/photos/{photo.id}/thumbnail"
        members_by_group[member.group_id].append(
            PhotoSummary(
                id=photo.id,
                service=photo.service,
                filename=photo.filename,
                thumbnail_url=url or None,
                remote_id=photo.remote_id,
            )
        )

    return [
        DuplicateGroupResponse(
            group_id=g.id,
            detected_at=g.detected_at,
            members=members_by_group[g.id],
        )
        for g in groups
    ]


@router.delete("/{group_id}/{photo_id}")
async def remove_duplicate_member(
    group_id: str,
    photo_id: str,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    """Remove a photo from a duplicate group (does NOT delete the cloud photo)."""
    # Verify the member exists AND belongs to the current user (prevent IDOR)
    result = await db.execute(
        select(DuplicateMember)
        .join(DuplicateGroup, DuplicateMember.group_id == DuplicateGroup.id)
        .where(
            DuplicateMember.group_id == group_id,
            DuplicateMember.photo_id == photo_id,
            DuplicateGroup.user_id == user_id,
        )
    )
    member = result.scalar_one_or_none()
    if not member:
        raise HTTPException(status_code=404, detail="Duplicate member not found")

    await db.execute(
        delete(DuplicateMember).where(
            DuplicateMember.group_id == group_id,
            DuplicateMember.photo_id == photo_id,
        )
    )
    await db.commit()
    return {"status": "removed", "group_id": group_id, "photo_id": photo_id}
