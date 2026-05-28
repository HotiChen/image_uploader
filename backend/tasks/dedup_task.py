"""APScheduler dedup task — Phase 2/3 background scheduling placeholder."""


async def run_scheduled_dedup() -> None:
    from backend.config import get_settings
    from backend.database import AsyncSessionLocal
    from backend.services.dedup import run_dedup_scan
    user_id = get_settings().local_user_id
    async with AsyncSessionLocal() as db:
        await run_dedup_scan(user_id, db)
        await db.commit()
