import asyncio
from fastapi import APIRouter, Depends, HTTPException

from backend.config import get_enabled_services
from backend.dependencies import get_current_user_id
from backend.services.sync import sync_all, sync_service, get_sync_status

router = APIRouter(prefix="/sync", tags=["sync"])


@router.post("")
async def trigger_sync_all(user_id: str = Depends(get_current_user_id)):
    asyncio.create_task(sync_all())
    return {"status": "started", "message": "Sync running in background. Poll /sync/status for progress."}


@router.post("/{service}")
async def trigger_sync_service(
    service: str,
    user_id: str = Depends(get_current_user_id),
):
    if service not in get_enabled_services():
        raise HTTPException(status_code=404, detail=f"Service '{service}' not found or not enabled")
    asyncio.create_task(sync_service(service))
    return {"status": "started", "service": service, "message": "Sync running in background. Poll /sync/status for progress."}


@router.get("/status")
async def sync_status(user_id: str = Depends(get_current_user_id)):
    return get_sync_status()
