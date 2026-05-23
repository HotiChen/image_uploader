"""
Tests for GooglePhotosAdapter — mocks Google Photos Library API REST calls.
"""
import pytest
import pytest_asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime

from backend.adapters.google_photos import GooglePhotosAdapter
from backend.adapters.base import PhotoMeta, QuotaInfo


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_credentials():
    creds = MagicMock()
    creds.token = "fake_access_token"
    creds.refresh_token = "fake_refresh_token"
    creds.expiry = None
    creds.expired = False
    return creds


@pytest.fixture
def adapter(mock_credentials):
    return GooglePhotosAdapter(credentials=mock_credentials)


# ---------------------------------------------------------------------------
# list_photos
# ---------------------------------------------------------------------------

class TestListPhotos:
    @pytest.mark.asyncio
    async def test_list_photos_returns_photos_and_no_next_token(self, adapter):
        """Single page of photos should return (photos, None)."""
        fake_response = {
            "mediaItems": [
                {
                    "id": "photo_001",
                    "filename": "IMG_001.jpg",
                    "mediaMetadata": {
                        "creationTime": "2024-01-01T12:00:00Z",
                        "width": "1920",
                        "height": "1080",
                        "photo": {},
                    },
                    "baseUrl": "https://lh3.googleusercontent.com/photo_001",
                    "mimeType": "image/jpeg",
                }
            ]
        }

        with patch.object(adapter, "_http_get", new=AsyncMock(return_value=fake_response)):
            photos, next_token = await adapter.list_photos()

        assert len(photos) == 1
        assert photos[0].remote_id == "photo_001"
        assert photos[0].filename == "IMG_001.jpg"
        assert photos[0].width == 1920
        assert photos[0].height == 1080
        assert next_token is None

    @pytest.mark.asyncio
    async def test_list_photos_returns_next_page_token(self, adapter):
        """When API returns nextPageToken, it should be forwarded."""
        fake_response = {
            "mediaItems": [
                {
                    "id": "photo_002",
                    "filename": "IMG_002.jpg",
                    "mediaMetadata": {
                        "creationTime": "2024-02-01T00:00:00Z",
                        "width": "800",
                        "height": "600",
                        "photo": {},
                    },
                    "baseUrl": "https://lh3.googleusercontent.com/photo_002",
                    "mimeType": "image/jpeg",
                }
            ],
            "nextPageToken": "TOKEN_PAGE_2",
        }

        with patch.object(adapter, "_http_get", new=AsyncMock(return_value=fake_response)):
            photos, next_token = await adapter.list_photos()

        assert len(photos) == 1
        assert next_token == "TOKEN_PAGE_2"

    @pytest.mark.asyncio
    async def test_list_photos_with_page_token(self, adapter):
        """Should pass pageToken in request when provided."""
        fake_response = {"mediaItems": [], "nextPageToken": None}

        with patch.object(adapter, "_http_get", new=AsyncMock(return_value=fake_response)) as mock_get:
            await adapter.list_photos(page_token="SOME_TOKEN")
            call_kwargs = mock_get.call_args
            # The page_token must appear somewhere in the call
            assert "SOME_TOKEN" in str(call_kwargs)

    @pytest.mark.asyncio
    async def test_list_photos_empty_response(self, adapter):
        """Empty mediaItems should return ([], None)."""
        fake_response = {}

        with patch.object(adapter, "_http_get", new=AsyncMock(return_value=fake_response)):
            photos, next_token = await adapter.list_photos()

        assert photos == []
        assert next_token is None

    @pytest.mark.asyncio
    async def test_list_photos_thumbnail_url_has_size(self, adapter):
        """thumbnail_url should include =w256 size suffix."""
        fake_response = {
            "mediaItems": [
                {
                    "id": "p1",
                    "filename": "p1.jpg",
                    "mediaMetadata": {"creationTime": "2024-01-01T00:00:00Z", "width": "100", "height": "100", "photo": {}},
                    "baseUrl": "https://lh3.googleusercontent.com/p1",
                    "mimeType": "image/jpeg",
                }
            ]
        }

        with patch.object(adapter, "_http_get", new=AsyncMock(return_value=fake_response)):
            photos, _ = await adapter.list_photos()

        assert "=w256" in photos[0].thumbnail_url


# ---------------------------------------------------------------------------
# get_storage_quota
# ---------------------------------------------------------------------------

class TestGetStorageQuota:
    @pytest.mark.asyncio
    async def test_get_storage_quota_returns_quota_info(self, adapter):
        """Should map Google userinfo storageQuota to QuotaInfo."""
        fake_response = {
            "storageQuota": {
                "usage": "500000000",
                "limit": "15000000000",
                "usageInDrive": "300000000",
                "usageInDriveTrash": "10000000",
            }
        }

        with patch.object(adapter, "_http_get_drive", new=AsyncMock(return_value=fake_response)):
            with patch.object(adapter, "_count_photos", new=AsyncMock(return_value=42)):
                quota = await adapter.get_storage_quota()

        assert isinstance(quota, QuotaInfo)
        assert quota.used_bytes == 500_000_000
        assert quota.total_bytes == 15_000_000_000
        assert quota.photo_count == 42

    @pytest.mark.asyncio
    async def test_get_storage_quota_unlimited(self, adapter):
        """When no limit is returned, total_bytes should be None."""
        fake_response = {
            "storageQuota": {
                "usage": "100000",
            }
        }

        with patch.object(adapter, "_http_get_drive", new=AsyncMock(return_value=fake_response)):
            with patch.object(adapter, "_count_photos", new=AsyncMock(return_value=5)):
                quota = await adapter.get_storage_quota()

        assert quota.total_bytes is None


# ---------------------------------------------------------------------------
# get_thumbnail_url
# ---------------------------------------------------------------------------

class TestGetThumbnailUrl:
    @pytest.mark.asyncio
    async def test_get_thumbnail_url_returns_sized_url(self, adapter):
        """Should return a URL ending with =w{size}."""
        fake_item = {
            "baseUrl": "https://lh3.googleusercontent.com/abc123",
        }

        with patch.object(adapter, "_http_get", new=AsyncMock(return_value=fake_item)):
            url = await adapter.get_thumbnail_url("abc123", size=256)

        assert "abc123" in url
        assert "=w256" in url

    @pytest.mark.asyncio
    async def test_get_thumbnail_url_custom_size(self, adapter):
        """Should respect custom size parameter."""
        fake_item = {
            "baseUrl": "https://lh3.googleusercontent.com/xyz",
        }

        with patch.object(adapter, "_http_get", new=AsyncMock(return_value=fake_item)):
            url = await adapter.get_thumbnail_url("xyz", size=512)

        assert "=w512" in url


# ---------------------------------------------------------------------------
# validate_token
# ---------------------------------------------------------------------------

class TestValidateToken:
    @pytest.mark.asyncio
    async def test_validate_token_true_on_success(self, adapter):
        with patch.object(adapter, "_http_get", new=AsyncMock(return_value={"mediaItems": []})):
            result = await adapter.validate_token()
        assert result is True

    @pytest.mark.asyncio
    async def test_validate_token_false_on_exception(self, adapter):
        with patch.object(adapter, "_http_get", new=AsyncMock(side_effect=Exception("Unauthorized"))):
            result = await adapter.validate_token()
        assert result is False
