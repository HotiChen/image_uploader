"""
Tests for APScheduler background sync task — Phase 3.

We test the business logic (run_scheduled_sync), NOT the scheduler itself.
- run_scheduled_sync() calls sync_all()
- run_scheduled_sync() calls dedup after sync
- Errors in sync_all do not propagate (graceful failure)

Also covers S3 security: sync endpoints must require authentication.
"""
from unittest.mock import AsyncMock, MagicMock, patch, call
import inspect

import pytest


class TestRunScheduledSync:
    """Tests for backend.tasks.sync_task.run_scheduled_sync"""

    @pytest.mark.asyncio
    async def test_calls_sync_all(self):
        """run_scheduled_sync must call sync_all()."""
        mock_sync_all = AsyncMock(return_value=[{"service": "cloudflare_r2", "synced": 5}])

        with patch("backend.tasks.sync_task.sync_all", mock_sync_all):
            from backend.tasks.sync_task import run_scheduled_sync
            await run_scheduled_sync()

        mock_sync_all.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_calls_dedup_after_sync(self):
        """After sync_all completes, dedup scan should be triggered."""
        mock_sync_all = AsyncMock(return_value=[{"service": "cloudflare_r2", "synced": 5}])
        mock_run_dedup = AsyncMock()

        with patch("backend.tasks.sync_task.sync_all", mock_sync_all), \
             patch("backend.tasks.sync_task.run_scheduled_dedup", mock_run_dedup):
            from backend.tasks import sync_task
            # Force reimport to pick up fresh mocks
            import importlib
            importlib.reload(sync_task)
            sync_task.sync_all = mock_sync_all
            sync_task.run_scheduled_dedup = mock_run_dedup
            await sync_task.run_scheduled_sync()

        mock_sync_all.assert_awaited_once()
        mock_run_dedup.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_sync_error_is_handled_gracefully(self):
        """If sync_all raises, run_scheduled_sync should not propagate exception."""
        mock_sync_all = AsyncMock(side_effect=Exception("Network error"))

        with patch("backend.tasks.sync_task.sync_all", mock_sync_all):
            from backend.tasks import sync_task
            import importlib
            importlib.reload(sync_task)
            sync_task.sync_all = mock_sync_all

            # Should NOT raise
            try:
                await sync_task.run_scheduled_sync()
            except Exception as e:
                pytest.fail(f"run_scheduled_sync raised unexpectedly: {e}")

    @pytest.mark.asyncio
    async def test_dedup_error_is_handled_gracefully(self):
        """If dedup fails, run_scheduled_sync should not propagate exception."""
        mock_sync_all = AsyncMock(return_value=[])
        mock_run_dedup = AsyncMock(side_effect=Exception("Dedup error"))

        with patch("backend.tasks.sync_task.sync_all", mock_sync_all):
            from backend.tasks import sync_task
            import importlib
            importlib.reload(sync_task)
            sync_task.sync_all = mock_sync_all
            sync_task.run_scheduled_dedup = mock_run_dedup

            try:
                await sync_task.run_scheduled_sync()
            except Exception as e:
                pytest.fail(f"run_scheduled_sync raised unexpectedly: {e}")


class TestSyncEndpointAuth:
    """S3 — Sync endpoints must declare get_current_user_id dependency."""

    def test_sync_all_requires_auth(self):
        """POST /sync must wire get_current_user_id as a dependency."""
        from backend.api.sync import trigger_sync_all
        from backend.dependencies import get_current_user_id

        sig = inspect.signature(trigger_sync_all)
        has_user_id_dep = False
        for name, param in sig.parameters.items():
            if name == "user_id":
                dep = param.default
                if hasattr(dep, "dependency") and dep.dependency is get_current_user_id:
                    has_user_id_dep = True
                    break

        assert has_user_id_dep, (
            "trigger_sync_all must declare 'user_id: str = Depends(get_current_user_id)'"
        )

    def test_sync_service_requires_auth(self):
        """POST /sync/{service} must wire get_current_user_id as a dependency."""
        from backend.api.sync import trigger_sync_service
        from backend.dependencies import get_current_user_id

        sig = inspect.signature(trigger_sync_service)
        has_user_id_dep = False
        for name, param in sig.parameters.items():
            if name == "user_id":
                dep = param.default
                if hasattr(dep, "dependency") and dep.dependency is get_current_user_id:
                    has_user_id_dep = True
                    break

        assert has_user_id_dep, (
            "trigger_sync_service must declare 'user_id: str = Depends(get_current_user_id)'"
        )


class TestSchedulerInit:
    """Tests for APScheduler initialization helpers."""

    def test_create_scheduler_returns_asyncio_scheduler(self):
        """create_scheduler() must return an AsyncIOScheduler instance."""
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        from backend.tasks.sync_task import create_scheduler
        scheduler = create_scheduler()
        assert isinstance(scheduler, AsyncIOScheduler)

    def test_scheduler_has_sync_job(self):
        """The scheduler must have at least one job registered."""
        from backend.tasks.sync_task import create_scheduler
        scheduler = create_scheduler()
        jobs = scheduler.get_jobs()
        assert len(jobs) >= 1, "Scheduler should have at least one job"

    def test_scheduler_job_interval(self):
        """The sync job interval should match config.yaml sync.interval_minutes."""
        from backend.tasks.sync_task import create_scheduler
        scheduler = create_scheduler()
        jobs = scheduler.get_jobs()
        # Find the sync job
        assert jobs, "No jobs registered"
        job = jobs[0]
        # IntervalTrigger stores interval as hours or minutes
        trigger = job.trigger
        # APScheduler IntervalTrigger: check interval attribute
        # interval is a timedelta
        import datetime
        interval_seconds = trigger.interval.total_seconds()
        # config.yaml: interval_minutes: 60 → 3600 seconds
        assert interval_seconds == 3600.0, f"Expected 3600s but got {interval_seconds}s"
