"""
APScheduler background sync task — Phase 3.

Provides:
- run_scheduled_sync(): sync all services then trigger pHash dedup
- run_scheduled_dedup(): compute pHash for photos without one, then find duplicates
- create_scheduler(): build a configured AsyncIOScheduler (not yet started)
"""
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from backend.services.sync import sync_all
from backend.config import get_yaml_config

logger = logging.getLogger(__name__)


async def run_scheduled_dedup() -> None:
    """Compute pHash for new photos and run dedup scan."""
    from backend.database import AsyncSessionLocal
    from backend.services.dedup import run_dedup_scan
    from backend.config import get_settings

    settings = get_settings()
    user_id = settings.local_user_id

    async with AsyncSessionLocal() as db:
        await run_dedup_scan(user_id, db)
        await db.commit()


async def run_scheduled_sync() -> None:
    """
    Scheduled entry point: sync all enabled services, then trigger dedup.
    Errors are logged but not re-raised so the scheduler stays alive.
    """
    try:
        results = await sync_all()
        synced_total = sum(r.get("synced", 0) for r in results)
        logger.info("Scheduled sync complete: %d photos across %d service(s)", synced_total, len(results))
    except Exception as exc:
        logger.error("Scheduled sync failed: %s", exc)
        return

    try:
        await run_scheduled_dedup()
        logger.info("Post-sync dedup scan complete")
    except Exception as exc:
        logger.error("Post-sync dedup scan failed: %s", exc)


def create_scheduler() -> AsyncIOScheduler:
    """
    Build an AsyncIOScheduler with a single sync job.
    Interval comes from config.yaml sync.interval_minutes (default 60).
    """
    config = get_yaml_config()
    interval_minutes: int = config.get("sync", {}).get("interval_minutes", 60)

    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        run_scheduled_sync,
        trigger=IntervalTrigger(minutes=interval_minutes),
        id="scheduled_sync",
        name="Sync all cloud services",
        replace_existing=True,
        misfire_grace_time=300,
    )
    return scheduler
