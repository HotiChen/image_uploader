"""
Tests for duplicates API endpoints:
  POST /api/v1/duplicates/scan
  GET  /api/v1/duplicates
  DELETE /api/v1/duplicates/{group_id}/{photo_id}
"""
import uuid
import pytest
import pytest_asyncio
from datetime import datetime
from httpx import AsyncClient, ASGITransport
from unittest.mock import patch, AsyncMock

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker

from backend.main import app
from backend.database import Base, get_db
from backend.dependencies import get_current_user_id
from backend.models.photo import Photo
from backend.models.user import User
from backend.models.duplicate_group import DuplicateGroup, DuplicateMember
from tests.conftest import TEST_USER_ID

TEST_DB_URL = "sqlite+aiosqlite:///:memory:"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def test_db():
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
async def duplicate_data(test_db):
    """Insert 2 photos with a duplicate group linking them."""
    group_id = str(uuid.uuid4())
    photo_ids = [str(uuid.uuid4()), str(uuid.uuid4())]

    async with test_db() as session:
        for i, pid in enumerate(photo_ids):
            session.add(Photo(
                id=pid,
                user_id=TEST_USER_ID,
                service="google_photos" if i == 0 else "flickr",
                remote_id=f"dup_remote_{i}",
                filename=f"dup_{i}.jpg",
                file_size=1000,
                synced_at=datetime.now(),
                thumbnail_url=f"https://example.com/dup_{i}.jpg",
                phash="aabbccdd00112233",
            ))

        session.add(DuplicateGroup(
            id=group_id,
            user_id=TEST_USER_ID,
            detected_at=datetime.now(),
        ))
        for pid in photo_ids:
            session.add(DuplicateMember(group_id=group_id, photo_id=pid))

        await session.commit()

    return {"group_id": group_id, "photo_ids": photo_ids}


# ---------------------------------------------------------------------------
# POST /api/v1/duplicates/scan
# ---------------------------------------------------------------------------

class TestDuplicatesScan:
    @pytest.mark.asyncio
    async def test_scan_returns_200(self, client):
        with patch("backend.api.duplicates.run_dedup_scan", new=AsyncMock(return_value=None)):
            resp = await client.post("/api/v1/duplicates/scan")
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_scan_response_has_status(self, client):
        with patch("backend.api.duplicates.run_dedup_scan", new=AsyncMock(return_value=None)):
            resp = await client.post("/api/v1/duplicates/scan")
        data = resp.json()
        assert "status" in data

    @pytest.mark.asyncio
    async def test_scan_calls_run_dedup_scan(self, client):
        with patch("backend.api.duplicates.run_dedup_scan", new=AsyncMock(return_value=None)) as mock_scan:
            await client.post("/api/v1/duplicates/scan")
        mock_scan.assert_called_once()


# ---------------------------------------------------------------------------
# GET /api/v1/duplicates
# ---------------------------------------------------------------------------

class TestListDuplicates:
    @pytest.mark.asyncio
    async def test_list_duplicates_returns_200(self, client, duplicate_data):
        resp = await client.get("/api/v1/duplicates")
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_list_duplicates_returns_groups(self, client, duplicate_data):
        resp = await client.get("/api/v1/duplicates")
        data = resp.json()
        assert isinstance(data, list)
        assert len(data) >= 1

    @pytest.mark.asyncio
    async def test_list_duplicates_group_has_members(self, client, duplicate_data):
        resp = await client.get("/api/v1/duplicates")
        data = resp.json()
        group = data[0]
        assert "members" in group
        assert len(group["members"]) == 2

    @pytest.mark.asyncio
    async def test_list_duplicates_members_have_thumbnail_url(self, client, duplicate_data):
        resp = await client.get("/api/v1/duplicates")
        data = resp.json()
        for member in data[0]["members"]:
            assert "thumbnail_url" in member

    @pytest.mark.asyncio
    async def test_list_duplicates_members_have_service(self, client, duplicate_data):
        resp = await client.get("/api/v1/duplicates")
        data = resp.json()
        services_in_group = {m["service"] for m in data[0]["members"]}
        assert len(services_in_group) == 2  # from different services

    @pytest.mark.asyncio
    async def test_list_duplicates_empty_when_no_groups(self, client):
        resp = await client.get("/api/v1/duplicates")
        assert resp.status_code == 200
        assert resp.json() == []


# ---------------------------------------------------------------------------
# DELETE /api/v1/duplicates/{group_id}/{photo_id}
# ---------------------------------------------------------------------------

class TestDeleteDuplicate:
    @pytest.mark.asyncio
    async def test_delete_member_returns_200(self, client, duplicate_data):
        group_id = duplicate_data["group_id"]
        photo_id = duplicate_data["photo_ids"][0]
        resp = await client.delete(f"/api/v1/duplicates/{group_id}/{photo_id}")
        assert resp.status_code == 200

    @pytest.mark.asyncio
    async def test_delete_member_removes_from_db(self, client, test_db, duplicate_data):
        group_id = duplicate_data["group_id"]
        photo_id = duplicate_data["photo_ids"][0]

        await client.delete(f"/api/v1/duplicates/{group_id}/{photo_id}")

        async with test_db() as session:
            result = await session.execute(
                select(DuplicateMember).where(
                    DuplicateMember.group_id == group_id,
                    DuplicateMember.photo_id == photo_id,
                )
            )
            assert result.scalar_one_or_none() is None

    @pytest.mark.asyncio
    async def test_delete_member_does_not_delete_photo(self, client, test_db, duplicate_data):
        """The cloud photo record should NOT be deleted, only the duplicate_member."""
        group_id = duplicate_data["group_id"]
        photo_id = duplicate_data["photo_ids"][0]

        await client.delete(f"/api/v1/duplicates/{group_id}/{photo_id}")

        async with test_db() as session:
            result = await session.execute(
                select(Photo).where(Photo.id == photo_id)
            )
            photo = result.scalar_one_or_none()
            assert photo is not None

    @pytest.mark.asyncio
    async def test_delete_nonexistent_member_returns_404(self, client, duplicate_data):
        group_id = duplicate_data["group_id"]
        resp = await client.delete(f"/api/v1/duplicates/{group_id}/nonexistent_photo")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_delete_nonexistent_group_returns_404(self, client, duplicate_data):
        photo_id = duplicate_data["photo_ids"][0]
        resp = await client.delete(f"/api/v1/duplicates/fake_group/{photo_id}")
        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_delete_member_of_another_user_returns_404(self, test_db):
        """S1 — IDOR: user A must NOT be able to delete user B's duplicate group member."""
        import uuid
        from datetime import datetime

        USER_A = "user_a"
        USER_B = "user_b"

        group_id = str(uuid.uuid4())
        photo_id = str(uuid.uuid4())

        # Seed users, photo, group, and member belonging to USER_B
        async with test_db() as session:
            session.add(User(id=USER_A, email="a@example.com"))
            session.add(User(id=USER_B, email="b@example.com"))
            session.add(Photo(
                id=photo_id,
                user_id=USER_B,
                service="google_photos",
                remote_id="remote_b_001",
                filename="b_photo.jpg",
                file_size=1000,
                synced_at=datetime.now(),
                thumbnail_url="https://example.com/b.jpg",
                phash="aabbccdd00112233",
            ))
            session.add(DuplicateGroup(
                id=group_id,
                user_id=USER_B,
                detected_at=datetime.now(),
            ))
            session.add(DuplicateMember(group_id=group_id, photo_id=photo_id))
            await session.commit()

        # Build a client authenticated as USER_A
        async def _override_get_db_a():
            async with test_db() as s:
                try:
                    yield s
                    await s.commit()
                except Exception:
                    await s.rollback()
                    raise

        from backend.main import app
        from backend.database import get_db
        from backend.dependencies import get_current_user_id

        app.dependency_overrides[get_db] = _override_get_db_a
        app.dependency_overrides[get_current_user_id] = lambda: USER_A

        try:
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as ac:
                resp = await ac.delete(f"/api/v1/duplicates/{group_id}/{photo_id}")
        finally:
            app.dependency_overrides.clear()

        # USER_A should not be able to delete USER_B's group member
        assert resp.status_code == 404
