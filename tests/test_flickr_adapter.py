"""
Tests for FlickrAdapter — mocks flickrapi (sync) calls wrapped in run_in_executor.
"""
import pytest
from unittest.mock import MagicMock, patch, AsyncMock
from datetime import datetime

from backend.adapters.flickr import FlickrAdapter
from backend.adapters.base import PhotoMeta, QuotaInfo


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_flickr_api():
    """Returns a mock flickrapi.FlickrAPI instance."""
    api = MagicMock()
    return api


@pytest.fixture
def adapter(mock_flickr_api):
    with patch("backend.adapters.flickr.flickrapi.FlickrAPI", return_value=mock_flickr_api):
        adpt = FlickrAdapter(
            api_key="fake_key",
            api_secret="fake_secret",
            access_token="fake_token",
            token_secret="fake_token_secret",
        )
    return adpt


# ---------------------------------------------------------------------------
# list_photos
# ---------------------------------------------------------------------------

class TestListPhotos:
    @pytest.mark.asyncio
    async def test_list_photos_returns_photos(self, adapter):
        """Should parse flickrapi photos.search response."""
        fake_resp = {
            "photos": {
                "photo": [
                    {
                        "id": "flickr_001",
                        "title": "Sunset",
                        "datetaken": "2024-01-15 18:30:00",
                        "url_m": "https://live.staticflickr.com/001_m.jpg",
                        "width_m": "500",
                        "height_m": "375",
                    }
                ],
                "page": 1,
                "pages": 1,
            }
        }

        with patch.object(adapter, "_call_api", new=AsyncMock(return_value=fake_resp)):
            photos, next_token = await adapter.list_photos()

        assert len(photos) == 1
        assert photos[0].remote_id == "flickr_001"
        assert photos[0].filename == "Sunset"
        assert next_token is None

    @pytest.mark.asyncio
    async def test_list_photos_paginates(self, adapter):
        """Should return next page token when more pages exist."""
        fake_resp = {
            "photos": {
                "photo": [
                    {
                        "id": "flickr_002",
                        "title": "Mountain",
                        "datetaken": "2024-02-01 10:00:00",
                        "url_m": "https://live.staticflickr.com/002_m.jpg",
                        "width_m": "800",
                        "height_m": "600",
                    }
                ],
                "page": 1,
                "pages": 3,
            }
        }

        with patch.object(adapter, "_call_api", new=AsyncMock(return_value=fake_resp)):
            photos, next_token = await adapter.list_photos(page_token="1")

        # pages=3, page=1 → still more pages
        assert next_token == "2"

    @pytest.mark.asyncio
    async def test_list_photos_last_page_no_token(self, adapter):
        """On last page, next_token should be None."""
        fake_resp = {
            "photos": {
                "photo": [],
                "page": 3,
                "pages": 3,
            }
        }

        with patch.object(adapter, "_call_api", new=AsyncMock(return_value=fake_resp)):
            photos, next_token = await adapter.list_photos(page_token="3")

        assert next_token is None

    @pytest.mark.asyncio
    async def test_list_photos_uses_run_in_executor(self, adapter):
        """The internal _call_api should be invoked (it wraps sync API in executor)."""
        fake_resp = {
            "photos": {
                "photo": [],
                "page": 1,
                "pages": 1,
            }
        }

        with patch.object(adapter, "_call_api", new=AsyncMock(return_value=fake_resp)) as mock_call:
            await adapter.list_photos()

        mock_call.assert_called_once()


# ---------------------------------------------------------------------------
# get_storage_quota
# ---------------------------------------------------------------------------

class TestGetStorageQuota:
    @pytest.mark.asyncio
    async def test_get_storage_quota(self, adapter):
        """Should parse people.getInfo bandwidth/storage response."""
        fake_person_resp = {
            "person": {
                "photos": {
                    "count": {"_content": "150"},
                },
                "bandwidth": {
                    "used": "5000000",
                    "max": "300000000",
                    "remainingbytes": "295000000",
                },
                "quota": {
                    "maxbytes": "1000000000",
                    "usedbytes": "50000000",
                },
            }
        }

        with patch.object(adapter, "_call_api", new=AsyncMock(return_value=fake_person_resp)):
            quota = await adapter.get_storage_quota()

        assert isinstance(quota, QuotaInfo)
        assert quota.photo_count == 150

    @pytest.mark.asyncio
    async def test_get_storage_quota_returns_quota_info_type(self, adapter):
        """Result must be a QuotaInfo instance."""
        fake_resp = {
            "person": {
                "photos": {"count": {"_content": "0"}},
                "bandwidth": {"used": "0", "max": "0"},
                "quota": {"maxbytes": "0", "usedbytes": "0"},
            }
        }

        with patch.object(adapter, "_call_api", new=AsyncMock(return_value=fake_resp)):
            quota = await adapter.get_storage_quota()

        assert isinstance(quota, QuotaInfo)


# ---------------------------------------------------------------------------
# validate_token
# ---------------------------------------------------------------------------

class TestValidateToken:
    @pytest.mark.asyncio
    async def test_validate_token_success(self, adapter):
        fake_resp = {
            "person": {
                "photos": {"count": {"_content": "1"}},
                "bandwidth": {"used": "0", "max": "0"},
                "quota": {"maxbytes": "0", "usedbytes": "0"},
            }
        }
        with patch.object(adapter, "_call_api", new=AsyncMock(return_value=fake_resp)):
            result = await adapter.validate_token()
        assert result is True

    @pytest.mark.asyncio
    async def test_validate_token_failure(self, adapter):
        with patch.object(adapter, "_call_api", new=AsyncMock(side_effect=Exception("Auth failed"))):
            result = await adapter.validate_token()
        assert result is False
