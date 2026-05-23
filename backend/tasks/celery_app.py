"""
backend/tasks/celery_app.py — Phase 4

Celery application setup and task registration.

Usage:
    TASK_BACKEND=celery  → use Celery for background tasks
    TASK_BACKEND=apscheduler (default) → use APScheduler (Phase 1-3 behavior)

The Celery broker URL comes from the REDIS_URL environment variable.
"""
import asyncio
import os

from celery import Celery

# ---------------------------------------------------------------------------
# Celery app creation
# ---------------------------------------------------------------------------

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

celery_app = Celery(
    "photo_manager",
    broker=REDIS_URL,
    backend=REDIS_URL,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    # Keep results for 1 hour
    result_expires=3600,
    # Worker concurrency
    worker_prefetch_multiplier=1,
    task_acks_late=True,
)


# ---------------------------------------------------------------------------
# Helper: run async functions inside a sync Celery task
# ---------------------------------------------------------------------------

def _run_async_task(coro):
    """Run an async coroutine from a synchronous Celery task context."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# ---------------------------------------------------------------------------
# Celery tasks
# ---------------------------------------------------------------------------

@celery_app.task(name="photo_manager.tasks.sync_all", bind=True, max_retries=3)
def sync_all_task(self):
    """Celery task: sync all cloud services and run dedup."""
    from backend.tasks.sync_task import run_scheduled_sync
    return _run_async_task(run_scheduled_sync())


@celery_app.task(name="photo_manager.tasks.dedup", bind=True, max_retries=3)
def dedup_task(self):
    """Celery task: compute pHash for new photos and run duplicate detection."""
    from backend.tasks.sync_task import run_scheduled_dedup
    return _run_async_task(run_scheduled_dedup())
