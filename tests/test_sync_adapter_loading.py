"""
Tests for sync.py adapter loading — Phase 3 (issue #6).

Verifies that _load_adapter_for_service() correctly loads:
- google_photos  → GooglePhotosAdapter
- flickr         → FlickrAdapter
- cloudflare_r2  → CloudflareR2Adapter
- google_drive   → GoogleDriveAdapter
- unknown        → None
"""
import json
import os
import uuid
from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from cryptography.fernet import Fernet
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.service_token import ServiceToken

TEST_USER_ID = "local"

# A fixed test Fernet key so encrypt/decrypt works without a real SECRET_KEY in .env
_TEST_SECRET_KEY = Fernet.generate_key().decode()


@contextmanager
def _crypto_test_key():
    """Context manager: install a test Fernet key and clean up after."""
    import backend.utils.crypto as crypto_mod
    from cryptography.fernet import Fernet as _Fernet
    saved = crypto_mod._fernet
    crypto_mod._fernet = _Fernet(_TEST_SECRET_KEY.encode())
    try:
        yield
    finally:
        crypto_mod._fernet = saved


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _insert_google_token(db: AsyncSession, user_id: str = TEST_USER_ID):
    """Insert a fake google service token (used by both google_drive and google_photos)."""
    from backend.utils.crypto import encrypt_token
    with _crypto_test_key():
        extra = json.dumps({"client_id": "fake_id", "client_secret": "fake_secret"})
        token = ServiceToken(
            id=str(uuid.uuid4()),
            user_id=user_id,
            service="google",
            access_token=encrypt_token("fake_access_token"),
            refresh_token=encrypt_token("fake_refresh_token"),
            extra_data=encrypt_token(extra),
        )
    db.add(token)
    await db.commit()
    return token


async def _insert_flickr_token(db: AsyncSession, user_id: str = TEST_USER_ID):
    """Insert a fake flickr service token."""
    from backend.utils.crypto import encrypt_token
    with _crypto_test_key():
        extra = json.dumps({"access_token": "flickr_tok", "token_secret": "flickr_sec"})
        token = ServiceToken(
            id=str(uuid.uuid4()),
            user_id=user_id,
            service="flickr",
            access_token=encrypt_token("flickr_access"),
            refresh_token=None,
            extra_data=encrypt_token(extra),
        )
    db.add(token)
    await db.commit()
    return token


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestLoadAdapterForService:
    """_load_adapter_for_service() returns the correct adapter type."""

    @pytest.mark.asyncio
    async def test_loads_cloudflare_r2_adapter(self, db_session, test_user):
        """cloudflare_r2 → CloudflareR2Adapter when credentials present."""
        from backend.adapters.cloudflare_r2 import CloudflareR2Adapter
        from backend.services.sync import _load_adapter_for_service

        with patch("backend.services.sync.get_settings") as mock_settings:
            mock_settings.return_value.r2_access_key = "test_key"
            mock_settings.return_value.r2_secret_key = "test_secret"
            mock_settings.return_value.r2_endpoint = "https://test.r2.dev"
            mock_settings.return_value.r2_bucket = "test_bucket"
            mock_settings.return_value.local_user_id = TEST_USER_ID

            adapter = await _load_adapter_for_service("cloudflare_r2", db_session)

        assert adapter is not None
        assert isinstance(adapter, CloudflareR2Adapter)

    @pytest.mark.asyncio
    async def test_cloudflare_r2_returns_none_when_no_key(self, db_session, test_user):
        """cloudflare_r2 → None when r2_access_key is empty."""
        from backend.services.sync import _load_adapter_for_service

        with patch("backend.services.sync.get_settings") as mock_settings:
            mock_settings.return_value.r2_access_key = ""
            mock_settings.return_value.local_user_id = TEST_USER_ID

            adapter = await _load_adapter_for_service("cloudflare_r2", db_session)

        assert adapter is None

    @pytest.mark.asyncio
    async def test_loads_google_drive_adapter(self, db_session, test_user):
        """google_drive → GoogleDriveAdapter when token exists."""
        from backend.adapters.google_drive import GoogleDriveAdapter
        from backend.services.sync import _load_adapter_for_service

        await _insert_google_token(db_session)

        with patch("backend.services.sync.get_settings") as mock_settings:
            mock_settings.return_value.local_user_id = TEST_USER_ID
            mock_settings.return_value.google_client_id = "fake_id"
            mock_settings.return_value.google_client_secret = "fake_secret"

            with _crypto_test_key():
                adapter = await _load_adapter_for_service("google_drive", db_session)

        assert adapter is not None
        assert isinstance(adapter, GoogleDriveAdapter)

    @pytest.mark.asyncio
    async def test_loads_google_photos_adapter(self, db_session, test_user):
        """google_photos → GooglePhotosAdapter when token exists."""
        from backend.adapters.google_photos import GooglePhotosAdapter
        from backend.services.sync import _load_adapter_for_service

        await _insert_google_token(db_session)

        with patch("backend.services.sync.get_settings") as mock_settings:
            mock_settings.return_value.local_user_id = TEST_USER_ID
            mock_settings.return_value.google_client_id = "fake_id"
            mock_settings.return_value.google_client_secret = "fake_secret"

            with _crypto_test_key():
                adapter = await _load_adapter_for_service("google_photos", db_session)

        assert adapter is not None
        assert isinstance(adapter, GooglePhotosAdapter)

    @pytest.mark.asyncio
    async def test_google_photos_returns_none_when_no_token(self, db_session, test_user):
        """google_photos → None when no token in DB."""
        from backend.services.sync import _load_adapter_for_service

        with patch("backend.services.sync.get_settings") as mock_settings:
            mock_settings.return_value.local_user_id = TEST_USER_ID

            adapter = await _load_adapter_for_service("google_photos", db_session)

        assert adapter is None

    @pytest.mark.asyncio
    async def test_loads_flickr_adapter(self, db_session, test_user):
        """flickr → FlickrAdapter when token exists."""
        from backend.adapters.flickr import FlickrAdapter
        from backend.services.sync import _load_adapter_for_service

        await _insert_flickr_token(db_session)

        with patch("backend.services.sync.get_settings") as mock_settings:
            mock_settings.return_value.local_user_id = TEST_USER_ID
            mock_settings.return_value.flickr_api_key = "test_api_key"
            mock_settings.return_value.flickr_api_secret = "test_api_secret"

            with patch("flickrapi.FlickrAPI"), _crypto_test_key():
                adapter = await _load_adapter_for_service("flickr", db_session)

        assert adapter is not None
        assert isinstance(adapter, FlickrAdapter)

    @pytest.mark.asyncio
    async def test_flickr_returns_none_when_no_token(self, db_session, test_user):
        """flickr → None when no token in DB."""
        from backend.services.sync import _load_adapter_for_service

        with patch("backend.services.sync.get_settings") as mock_settings:
            mock_settings.return_value.local_user_id = TEST_USER_ID

            adapter = await _load_adapter_for_service("flickr", db_session)

        assert adapter is None

    @pytest.mark.asyncio
    async def test_unknown_service_returns_none(self, db_session, test_user):
        """Unknown service names return None."""
        from backend.services.sync import _load_adapter_for_service

        with patch("backend.services.sync.get_settings") as mock_settings:
            mock_settings.return_value.local_user_id = TEST_USER_ID

            adapter = await _load_adapter_for_service("unknown_service", db_session)

        assert adapter is None

    @pytest.mark.asyncio
    async def test_google_drive_returns_none_when_no_token(self, db_session, test_user):
        """google_drive → None when no token in DB."""
        from backend.services.sync import _load_adapter_for_service

        with patch("backend.services.sync.get_settings") as mock_settings:
            mock_settings.return_value.local_user_id = TEST_USER_ID

            adapter = await _load_adapter_for_service("google_drive", db_session)

        assert adapter is None
