"""
Tests for GET /api/v1/photos and GET /api/v1/photos/{photo_id}.
"""
import uuid
import pytest
import pytest_asyncio
from datetime import datetime
from httpx import AsyncClient, ASGITransport
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

from backend.main import app
from backend.database import Base, get_db
from backend.dependencies import get_current_user_id
from backend.models.photo import Photo
from backend.models.user import User
from tests.conftest import TEST_USER_ID

# ---------------------------------------------------------------------------
# Per-test in-memory database + override
# ---------------------------------------------------------------------------

TEST_DB_URL = "sqlite+aiosqlite:///:memory:"


@pytest_asyncio.fixture
async def test_db():
    """Create fresh in-memory DB, yield sessionmaker, teardown."""
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    yield factory

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def client(test_db):
    """AsyncClient with DB override."""
    async def _override_get_db():
        async with test_db() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_current_user_id] = lambda: TEST_USER_ID

    # Insert test user
    async with test_db() as session:
        session.add(User(id=TEST_USER_ID, email="test@example.com"))
        await session.commit()

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def inserted_photos(test_db):
    """Insert test Photo rows."""
    photos = []
    services = ["google_photos", "flickr", "cloudflare_r2"]
    async with test_db() as session:
        for i, svc in enumerate(services):
            p = Photo(
                id=str(uuid.uuid4()),
                user_id=TEST_USER_ID,
                service=svc,
                remote_id=f"remote_{i}",
                filename=f"photo_{i}.jpg",
                file_size=1000 * (i + 1),
                width=1920,
                height=1080,
                taken_at=datetime(2024, i + 1, 1, 12, 0, 0),
                synced_at=datetime(2024, 6, 1),
                thumbnail_url=f"https://example.com/thumb/{i}.jpg",
                phash=None,
            )
            session.add(p)
            photos.append(p)
        await session.commit()
    return photos


# ---------------------------------------------------------------------------
# GET /api/v1/photos
# ---------------------------------------------------------------------------

class TestListPhotos:
    @pytest.mark.asyncio
    async def test_list_photos_returns_200(self, client, inserted_photos):
        resp = await client.get("/api/v1/photos")
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_list_photos_returns_list(self, client, inserted_photos):
        resp = await client.get("/api/v1/photos")
        data = resp.json()
        assert isinstance(data, list)

    @pytest.mark.asyncio
    async def test_list_photos_filter_by_service(self, client, inserted_photos):
        resp = await client.get("/api/v1/photos?service=flickr")
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        for item in data:
            assert item["service"] == "flickr"

    @pytest.mark.asyncio
    async def test_list_photos_pagination(self, client, inserted_photos):
        resp = await client.get("/api/v1/photos?page=1&limit=2")
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, list)
        assert len(data) <= 2

    @pytest.mark.asyncio
    async def test_list_photos_sort_by_taken_at(self, client, inserted_photos):
        resp = await client.get("/api/v1/photos?sort_by=taken_at")
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_list_photos_sort_by_synced_at(self, client, inserted_photos):
        resp = await client.get("/api/v1/photos?sort_by=synced_at")
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_list_photos_each_item_has_required_fields(self, client, inserted_photos):
        resp = await client.get("/api/v1/photos")
        data = resp.json()
        assert isinstance(data, list)
        assert len(data) > 0
        item = data[0]
        assert "id" in item
        assert "service" in item
        assert "filename" in item


# ---------------------------------------------------------------------------
# GET /api/v1/photos/{photo_id}
# ---------------------------------------------------------------------------

class TestGetPhoto:
    @pytest.mark.asyncio
    async def test_get_photo_returns_200(self, client, inserted_photos):
        photo_id = inserted_photos[0].id
        resp = await client.get(f"/api/v1/photos/{photo_id}")
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_get_photo_returns_correct_photo(self, client, inserted_photos):
        photo = inserted_photos[1]
        resp = await client.get(f"/api/v1/photos/{photo.id}")
        data = resp.json()
        assert data["id"] == photo.id
        assert data["service"] == photo.service
        assert data["filename"] == photo.filename

    @pytest.mark.asyncio
    async def test_get_photo_not_found_returns_404(self, client, inserted_photos):
        resp = await client.get("/api/v1/photos/nonexistent_id")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_get_photo_has_thumbnail_url(self, client, inserted_photos):
        photo = inserted_photos[0]
        resp = await client.get(f"/api/v1/photos/{photo.id}")
        data = resp.json()
        assert "thumbnail_url" in data
