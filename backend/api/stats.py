from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from backend.config import get_enabled_services
from backend.database import get_db
from backend.dependencies import get_current_user_id
from backend.models.photo import StorageStat

router = APIRouter(prefix="/stats", tags=["stats"])


@router.get("")
async def get_all_stats(
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    result = await db.execute(
        select(StorageStat).where(StorageStat.user_id == user_id)
    )
    stats = result.scalars().all()
    stat_map = {s.service: s for s in stats}

    response = {}
    for service in get_enabled_services():
        stat = stat_map.get(service)
        response[service] = _serialize_stat(stat)

    return response


@router.get("/{service}")
async def get_service_stats(
    service: str,
    db: AsyncSession = Depends(get_db),
    user_id: str = Depends(get_current_user_id),
):
    if service not in get_enabled_services():
        raise HTTPException(status_code=404, detail=f"Service '{service}' not found or not enabled")
    result = await db.execute(
        select(StorageStat).where(
            StorageStat.user_id == user_id,
            StorageStat.service == service,
        )
    )
    stat = result.scalar_one_or_none()
    return _serialize_stat(stat)


def _serialize_stat(stat: StorageStat | None) -> dict:
    if stat is None:
        return {
            "used_bytes": None,
            "total_bytes": None,
            "photo_count": None,
            "updated_at": None,
        }
    return {
        "used_bytes": stat.used_bytes,
        "total_bytes": stat.total_bytes,
        "photo_count": stat.photo_count,
        "updated_at": stat.updated_at.isoformat() if stat.updated_at else None,
    }
