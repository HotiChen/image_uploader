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

    groups_result = await db.execute(
        select(DuplicateGroup)
        .where(DuplicateGroup.user_id == user_id)
        .order_by(DuplicateGroup.detected_at.desc())
    )
    groups = groups_result.scalars().all()

    response: list[DuplicateGroupResponse] = []
    for group in groups:
        members_result = await db.execute(
            select(DuplicateMember).where(DuplicateMember.group_id == group.id)
        )
        members = members_result.scalars().all()

        photo_summaries: list[PhotoSummary] = []
        for member in members:
            photo_result = await db.execute(
                select(Photo).where(Photo.id == member.photo_id)
            )
            photo = photo_result.scalar_one_or_none()
            if photo:
                photo_summaries.append(
                    PhotoSummary(
                        id=photo.id,
                        service=photo.service,
                        filename=photo.filename,
                        thumbnail_url=photo.thumbnail_url,
                        remote_id=photo.remote_id,
                    )
                )

        response.append(
            DuplicateGroupResponse(
                group_id=group.id,
                detected_at=group.detected_at,
                members=photo_summaries,
            )
        )

    return response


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
