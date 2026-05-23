"""
Tests for POST /upload endpoint — Phase 3.

Covers:
- Successful upload to a connected service
- File type validation (only image MIME types accepted)
- Target service not found / not connected → 404 / 503
- Adapter upload() failure → 503
"""
import io
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import status
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.adapters.base import PhotoMeta
from backend.database import Base
from backend.models.service_token import ServiceToken
from backend.models.user import User
from backend.config import get_settings

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

TEST_USER_ID = "local"


@pytest.fixture
def sample_photo_meta() -> PhotoMeta:
    return PhotoMeta(
        remote_id="uploaded_001",
        filename="test_upload.jpg",
        file_size=2048,
        width=1920,
        height=1080,
        taken_at=None,
        thumbnail_url="https://example.com/thumb/uploaded_001.jpg",
    )


@pytest.fixture
def jpeg_file_bytes() -> bytes:
    """Minimal JPEG magic bytes."""
    return b"\xff\xd8\xff\xe0" + b"\x00" * 100


@pytest.fixture
def png_file_bytes() -> bytes:
    """Minimal PNG magic bytes."""
    return b"\x89PNG\r\n\x1a\n" + b"\x00" * 100


@pytest.fixture
def text_file_bytes() -> bytes:
    return b"this is not an image"


# ---------------------------------------------------------------------------
# App fixture with mocked DB + settings
# ---------------------------------------------------------------------------

@pytest.fixture
def app_with_db(db_engine, db_session, test_user):
    """Create a FastAPI test app using in-memory DB."""
    from backend.main import app
    from backend import database

    # Override DB dependency
    original_session_local = database.AsyncSessionLocal

    async def _override_get_db():
        yield db_session

    return app


# ---------------------------------------------------------------------------
# Helper: insert a service token for a given service
# ---------------------------------------------------------------------------

async def _insert_token(db: AsyncSession, service: str, user_id: str = TEST_USER_ID):
    # Use a deterministic test Fernet key so encrypt_token works without .env
    from cryptography.fernet import Fernet
    import backend.utils.crypto as crypto_mod

    _test_key = Fernet.generate_key()
    saved_fernet = crypto_mod._fernet
    crypto_mod._fernet = Fernet(_test_key)
    try:
        from backend.utils.crypto import encrypt_token
        token = ServiceToken(
            id=str(uuid.uuid4()),
            user_id=user_id,
            service=service,
            access_token=encrypt_token("test_access_token"),
            refresh_token=encrypt_token("test_refresh_token"),
        )
    finally:
        crypto_mod._fernet = saved_fernet

    db.add(token)
    await db.commit()
    return token


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestUploadEndpoint:
    """POST /api/v1/upload"""

    @pytest.mark.asyncio
    async def test_upload_success(self, db_session, test_user, sample_photo_meta, jpeg_file_bytes):
        """Successful upload returns PhotoMeta-like dict."""
        from backend.main import app
        from backend import database

        await _insert_token(db_session, "cloudflare_r2")

        mock_adapter = AsyncMock()
        mock_adapter.upload = AsyncMock(return_value=sample_photo_meta)

        with patch("backend.api.upload.get_adapter_for_service", return_value=mock_adapter), \
             patch("backend.services.upload.get_adapter_for_service", return_value=mock_adapter):

            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post(
                    "/api/v1/upload",
                    files={"file": ("test.jpg", io.BytesIO(jpeg_file_bytes), "image/jpeg")},
                    data={"target_service": "cloudflare_r2"},
                )

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["remote_id"] == "uploaded_001"
        assert data["filename"] == "test_upload.jpg"

    @pytest.mark.asyncio
    async def test_upload_unknown_service_returns_404(self, db_session, test_user, jpeg_file_bytes):
        """Uploading to an unknown/unconfigured service returns 404."""
        from backend.main import app

        with patch("backend.api.upload.get_adapter_for_service", return_value=None):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post(
                    "/api/v1/upload",
                    files={"file": ("test.jpg", io.BytesIO(jpeg_file_bytes), "image/jpeg")},
                    data={"target_service": "nonexistent_service"},
                )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.asyncio
    async def test_upload_non_image_file_returns_422(self, db_session, test_user, text_file_bytes):
        """Uploading a non-image file returns 422."""
        from backend.main import app

        mock_adapter = AsyncMock()
        with patch("backend.api.upload.get_adapter_for_service", return_value=mock_adapter):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post(
                    "/api/v1/upload",
                    files={"file": ("doc.txt", io.BytesIO(text_file_bytes), "text/plain")},
                    data={"target_service": "cloudflare_r2"},
                )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    @pytest.mark.asyncio
    async def test_upload_adapter_failure_returns_503(self, db_session, test_user, jpeg_file_bytes):
        """Adapter upload() failure after retries returns 503."""
        from backend.main import app

        mock_adapter = AsyncMock()
        mock_adapter.upload = AsyncMock(side_effect=Exception("R2 connection error"))

        with patch("backend.api.upload.get_adapter_for_service", return_value=mock_adapter):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post(
                    "/api/v1/upload",
                    files={"file": ("test.jpg", io.BytesIO(jpeg_file_bytes), "image/jpeg")},
                    data={"target_service": "cloudflare_r2"},
                )

        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE

    @pytest.mark.asyncio
    async def test_upload_png_accepted(self, db_session, test_user, sample_photo_meta, png_file_bytes):
        """PNG files are valid image types and should be accepted."""
        from backend.main import app

        mock_adapter = AsyncMock()
        mock_adapter.upload = AsyncMock(return_value=sample_photo_meta)

        with patch("backend.api.upload.get_adapter_for_service", return_value=mock_adapter):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post(
                    "/api/v1/upload",
                    files={"file": ("test.png", io.BytesIO(png_file_bytes), "image/png")},
                    data={"target_service": "cloudflare_r2"},
                )

        assert response.status_code == status.HTTP_200_OK

    @pytest.mark.asyncio
    async def test_upload_missing_target_service_returns_422(self, db_session, test_user, jpeg_file_bytes):
        """Missing target_service field returns 422."""
        from backend.main import app

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/api/v1/upload",
                files={"file": ("test.jpg", io.BytesIO(jpeg_file_bytes), "image/jpeg")},
                # No target_service
            )

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY

    @pytest.mark.asyncio
    async def test_upload_uses_current_user_id(self, db_session, test_user, jpeg_file_bytes, sample_photo_meta):
        """S2 — Upload endpoint must use get_current_user_id dependency."""
        from backend.main import app
        from backend.dependencies import get_current_user_id
        import inspect

        # Check that get_current_user_id is wired as a dependency in the upload route
        from backend.api.upload import upload_photo
        sig = inspect.signature(upload_photo)
        param_defaults = {name: param.default for name, param in sig.parameters.items()}

        # The upload_photo function must declare a user_id parameter with a Depends(get_current_user_id)
        has_user_id_dependency = False
        for name, param in sig.parameters.items():
            if name == "user_id":
                dep = param.default
                # FastAPI Depends wraps the callable; check the dependency
                if hasattr(dep, "dependency") and dep.dependency is get_current_user_id:
                    has_user_id_dependency = True
                    break

        assert has_user_id_dependency, (
            "upload_photo must declare 'user_id: str = Depends(get_current_user_id)'"
        )
