from fastapi import APIRouter, Depends, HTTPException

from backend.config import get_enabled_services
from backend.dependencies import get_current_user_id
from backend.services.sync import sync_all, sync_service, get_sync_status

router = APIRouter(prefix="/sync", tags=["sync"])


@router.post("")
async def trigger_sync_all(user_id: str = Depends(get_current_user_id)):
    results = await sync_all()
    return {"results": results}


@router.post("/{service}")
async def trigger_sync_service(
    service: str,
    user_id: str = Depends(get_current_user_id),
):
    if service not in get_enabled_services():
        raise HTTPException(status_code=404, detail=f"Service '{service}' not found or not enabled")
    result = await sync_service(service)
    return result


@router.get("/status")
async def sync_status():
    return get_sync_status()
