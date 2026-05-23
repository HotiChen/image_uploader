"""
Phase 4 — test_celery_tasks.py

Tests for Celery task definitions:
- celery_app is properly configured (broker, backend)
- sync_task and dedup_task are registered as Celery tasks
- Task logic itself is testable by calling the underlying function directly
  (no real Celery worker needed — we mock the Celery infrastructure)
- TASK_BACKEND=apscheduler still works (backward compat)
- TASK_BACKEND=celery uses the Celery-wrapped functions
"""
from unittest.mock import patch, MagicMock, AsyncMock, call
import pytest


# ---------------------------------------------------------------------------
# Celery app configuration tests
# ---------------------------------------------------------------------------

class TestCeleryAppConfig:
    """Test that celery_app is configured correctly."""

    def test_celery_app_exists(self):
        """celery_app can be imported from backend.tasks.celery_app."""
        from backend.tasks.celery_app import celery_app
        assert celery_app is not None

    def test_celery_app_has_correct_name(self):
        """Celery app is named 'photo_manager'."""
        from backend.tasks.celery_app import celery_app
        assert celery_app.main == "photo_manager"

    def test_celery_app_broker_from_env(self):
        """Celery broker URL comes from REDIS_URL environment variable."""
        with patch.dict("os.environ", {"REDIS_URL": "redis://testredis:6379/0"}):
            # Re-import to pick up new env
            import importlib
            import backend.tasks.celery_app as celery_module
            importlib.reload(celery_module)
            assert "redis" in celery_module.celery_app.conf.broker_url or \
                   "redis" in str(celery_module.celery_app.conf.broker_url or "")
            # Restore
            importlib.reload(celery_module)

    def test_celery_tasks_registered(self):
        """sync_all_task and dedup_task are registered in the Celery app."""
        from backend.tasks.celery_app import celery_app
        task_names = list(celery_app.tasks.keys())
        # Check that our tasks are registered (by searching for substring)
        has_sync = any("sync" in name for name in task_names)
        has_dedup = any("dedup" in name for name in task_names)
        assert has_sync, f"No sync task found in: {task_names}"
        assert has_dedup, f"No dedup task found in: {task_names}"


# ---------------------------------------------------------------------------
# Sync task logic tests (test the inner async function directly)
# ---------------------------------------------------------------------------

class TestSyncTaskLogic:
    """Test the sync task's async logic without a real Celery worker."""

    @pytest.mark.asyncio
    async def test_run_scheduled_sync_calls_sync_all(self):
        """run_scheduled_sync calls sync_all() and logs results."""
        mock_results = [{"service": "google_drive", "synced": 5}]

        with patch("backend.tasks.sync_task.sync_all", new_callable=AsyncMock, return_value=mock_results):
            with patch("backend.tasks.sync_task.run_scheduled_dedup", new_callable=AsyncMock) as mock_dedup:
                from backend.tasks.sync_task import run_scheduled_sync
                await run_scheduled_sync()
                mock_dedup.assert_called_once()

    @pytest.mark.asyncio
    async def test_run_scheduled_sync_continues_on_sync_error(self):
        """run_scheduled_sync does not raise if sync_all() throws."""
        with patch("backend.tasks.sync_task.sync_all", new_callable=AsyncMock, side_effect=Exception("network error")):
            from backend.tasks.sync_task import run_scheduled_sync
            # Should not raise — errors are logged, not re-raised
            await run_scheduled_sync()

    @pytest.mark.asyncio
    async def test_run_scheduled_dedup_calls_dedup_scan(self):
        """run_scheduled_dedup calls run_dedup_scan with the local user_id."""
        with patch("backend.services.dedup.run_dedup_scan", new_callable=AsyncMock) as mock_scan:
            with patch("backend.database.AsyncSessionLocal") as mock_session_cls:
                # Mock the async context manager
                mock_session = AsyncMock()
                mock_session.__aenter__ = AsyncMock(return_value=mock_session)
                mock_session.__aexit__ = AsyncMock(return_value=False)
                mock_session_cls.return_value = mock_session

                from backend.tasks.sync_task import run_scheduled_dedup
                with patch.dict("os.environ", {"LOCAL_USER_ID": "local"}):
                    await run_scheduled_dedup()

                mock_scan.assert_called_once()


# ---------------------------------------------------------------------------
# Celery task wrapper tests
# ---------------------------------------------------------------------------

class TestCeleryTaskWrappers:
    """Test that Celery tasks wrap the async logic correctly."""

    def test_celery_sync_task_is_callable(self):
        """The Celery sync task object is callable (has .delay / .apply_async)."""
        from backend.tasks.celery_app import sync_all_task
        assert hasattr(sync_all_task, "delay")
        assert hasattr(sync_all_task, "apply_async")

    def test_celery_dedup_task_is_callable(self):
        """The Celery dedup task object is callable."""
        from backend.tasks.celery_app import dedup_task
        assert hasattr(dedup_task, "delay")
        assert hasattr(dedup_task, "apply_async")

    def test_celery_sync_task_apply_sends_to_broker(self):
        """Calling .apply() on sync_all_task (with ALWAYS_EAGER) executes task synchronously."""
        from backend.tasks.celery_app import celery_app, sync_all_task

        celery_app.conf.task_always_eager = True
        celery_app.conf.task_eager_propagates = False

        with patch("backend.tasks.celery_app._run_async_task") as mock_runner:
            mock_runner.return_value = None
            result = sync_all_task.apply()
            # When ALWAYS_EAGER is True, the task runs synchronously
            assert result is not None

        celery_app.conf.task_always_eager = False


# ---------------------------------------------------------------------------
# TASK_BACKEND switching tests
# ---------------------------------------------------------------------------

class TestTaskBackendSwitching:
    """Test that TASK_BACKEND env var controls which backend is used."""

    def test_task_backend_default_is_apscheduler(self):
        """Without TASK_BACKEND set, the default is 'apscheduler'."""
        import os
        os.environ.pop("TASK_BACKEND", None)
        from backend.config import get_settings
        # Settings should have a task_backend field defaulting to 'apscheduler'
        settings = get_settings()
        # get_settings is cached, so check the field exists and has default
        assert hasattr(settings, "task_backend")
        # default value
        assert settings.task_backend in ("apscheduler", "")

    def test_task_backend_celery_setting(self):
        """With TASK_BACKEND=celery, settings.task_backend == 'celery'."""
        # Use a fresh settings instance by bypassing the cache
        with patch.dict("os.environ", {"TASK_BACKEND": "celery"}):
            from backend.config import Settings
            s = Settings()
            assert s.task_backend == "celery"

    def test_task_backend_apscheduler_setting(self):
        """With TASK_BACKEND=apscheduler, settings.task_backend == 'apscheduler'."""
        with patch.dict("os.environ", {"TASK_BACKEND": "apscheduler"}):
            from backend.config import Settings
            s = Settings()
            assert s.task_backend == "apscheduler"
