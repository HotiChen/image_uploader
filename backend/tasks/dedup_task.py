"""APScheduler dedup task — Phase 2/3 background scheduling placeholder."""


async def run_scheduled_dedup() -> None:
    from backend.config import get_settings
    from backend.services.dedup import scan_duplicates
    user_id = get_settings().local_user_id
    await scan_duplicates(user_id)
