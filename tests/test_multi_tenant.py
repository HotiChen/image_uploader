"""
Phase 4 — test_multi_tenant.py

Tests for multi-tenant data isolation:
- User A cannot see User B's photos, stats, or duplicate groups
- All API endpoints enforce user_id filtering
- get_current_user_id() dependency is injected into all data-reading endpoints
"""
import uuid
from datetime import datetime
from unittest.mock import patch, AsyncMock

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models.user import User
from backend.models.photo import Photo, StorageStat
from backend.models.duplicate_group import DuplicateGroup, DuplicateMember

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

USER_A_ID = "user_a_tenant_test"
USER_B_ID = "user_b_tenant_test"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def two_users(db_session: AsyncSession):
    """Create two distinct users in the DB."""
    user_a = User(id=USER_A_ID, email="usera@tenant.test")
    user_b = User(id=USER_B_ID, email="userb@tenant.test")
    db_session.add(user_a)
    db_session.add(user_b)
    await db_session.commit()
    return user_a, user_b


@pytest_asyncio.fixture
async def photos_for_two_users(db_session: AsyncSession, two_users):
    """Insert photos belonging to each user."""
    photos_a = [
        Photo(
            id=str(uuid.uuid4()),
            user_id=USER_A_ID,
            service="google_photos",
            remote_id=f"a_photo_{i}",
            filename=f"photo_a_{i}.jpg",
            file_size=1000,
            synced_at=datetime(2024, 1, 1),
        )
        for i in range(3)
    ]
    photos_b = [
        Photo(
            id=str(uuid.uuid4()),
            user_id=USER_B_ID,
            service="cloudflare_r2",
            remote_id=f"b_photo_{i}",
            filename=f"photo_b_{i}.jpg",
            file_size=2000,
            synced_at=datetime(2024, 1, 2),
        )
        for i in range(2)
    ]
    for p in photos_a + photos_b:
        db_session.add(p)
    await db_session.commit()
    return photos_a, photos_b


@pytest_asyncio.fixture
async def stats_for_two_users(db_session: AsyncSession, two_users):
    """Insert storage stats for each user."""
    stat_a = StorageStat(
        user_id=USER_A_ID,
        service="google_photos",
        used_bytes=500_000,
        total_bytes=15_000_000_000,
        photo_count=3,
        updated_at=datetime(2024, 1, 1),
    )
    stat_b = StorageStat(
        user_id=USER_B_ID,
        service="cloudflare_r2",
        used_bytes=200_000,
        total_bytes=None,
        photo_count=2,
        updated_at=datetime(2024, 1, 2),
    )
    db_session.add(stat_a)
    db_session.add(stat_b)
    await db_session.commit()
    return stat_a, stat_b


@pytest_asyncio.fixture
async def duplicates_for_two_users(db_session: AsyncSession, photos_for_two_users):
    """Insert duplicate groups for each user."""
    photos_a, photos_b = photos_for_two_users

    group_a = DuplicateGroup(id=str(uuid.uuid4()), user_id=USER_A_ID)
    group_b = DuplicateGroup(id=str(uuid.uuid4()), user_id=USER_B_ID)
    db_session.add(group_a)
    db_session.add(group_b)
    await db_session.flush()

    # Add members
    db_session.add(DuplicateMember(group_id=group_a.id, photo_id=photos_a[0].id))
    db_session.add(DuplicateMember(group_id=group_a.id, photo_id=photos_a[1].id))
    db_session.add(DuplicateMember(group_id=group_b.id, photo_id=photos_b[0].id))
    db_session.add(DuplicateMember(group_id=group_b.id, photo_id=photos_b[1].id))
    await db_session.commit()
    return group_a, group_b


# ---------------------------------------------------------------------------
# Helper: create app with DB override + user_id override
# ---------------------------------------------------------------------------

def _make_app_with_user(db_session: AsyncSession, user_id: str):
    """Return (app, override_cleanup) configured for a specific user_id."""
    from backend.main import app
    from backend import database
    from backend import dependencies

    async def _override_get_db():
        yield db_session

    def _override_user_id():
        return user_id

    app.dependency_overrides[database.get_db] = _override_get_db
    app.dependency_overrides[dependencies.get_current_user_id] = _override_user_id
    return app


# ---------------------------------------------------------------------------
# Photos isolation
# ---------------------------------------------------------------------------

class TestPhotosIsolation:
    """GET /photos must only return photos for the authenticated user."""

    @pytest.mark.asyncio
    async def test_user_a_sees_only_own_photos(self, db_session, photos_for_two_users):
        """User A's GET /photos returns only User A's photos."""
        photos_a, photos_b = photos_for_two_users
        app = _make_app_with_user(db_session, USER_A_ID)

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.get("/api/v1/photos")

            assert response.status_code == 200
            data = response.json()
            returned_ids = {p["remote_id"] for p in data}
            # Should contain only user A's photos
            for p in photos_a:
                assert p.remote_id in returned_ids
            for p in photos_b:
                assert p.remote_id not in returned_ids
        finally:
            app.dependency_overrides.clear()

    @pytest.mark.asyncio
    async def test_user_b_sees_only_own_photos(self, db_session, photos_for_two_users):
        """User B's GET /photos returns only User B's photos."""
        photos_a, photos_b = photos_for_two_users
        app = _make_app_with_user(db_session, USER_B_ID)

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.get("/api/v1/photos")

            assert response.status_code == 200
            data = response.json()
            returned_ids = {p["remote_id"] for p in data}
            for p in photos_b:
                assert p.remote_id in returned_ids
            for p in photos_a:
                assert p.remote_id not in returned_ids
        finally:
            app.dependency_overrides.clear()

    @pytest.mark.asyncio
    async def test_user_a_cannot_access_user_b_photo_by_id(self, db_session, photos_for_two_users):
        """User A cannot fetch a specific photo that belongs to User B."""
        photos_a, photos_b = photos_for_two_users
        app = _make_app_with_user(db_session, USER_A_ID)

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                # Try to get User B's first photo as User A
                response = await client.get(f"/api/v1/photos/{photos_b[0].id}")

            assert response.status_code == 404
        finally:
            app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Stats isolation
# ---------------------------------------------------------------------------

class TestStatsIsolation:
    """GET /stats must only return stats for the authenticated user."""

    @pytest.mark.asyncio
    async def test_user_a_stats_do_not_contain_user_b_services(self, db_session, stats_for_two_users):
        """User A's stats only include User A's service data."""
        app = _make_app_with_user(db_session, USER_A_ID)

        with patch("backend.api.stats.get_enabled_services", return_value=["google_photos", "cloudflare_r2"]):
            try:
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                    response = await client.get("/api/v1/stats")

                assert response.status_code == 200
                data = response.json()
                # User A has google_photos data; cloudflare_r2 should be null (belongs to user B)
                assert data.get("google_photos", {}).get("photo_count") == 3
                assert data.get("cloudflare_r2", {}).get("photo_count") is None
            finally:
                app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Duplicates isolation
# ---------------------------------------------------------------------------

class TestDuplicatesIsolation:
    """GET /duplicates must only return duplicate groups for the authenticated user."""

    @pytest.mark.asyncio
    async def test_user_a_sees_only_own_duplicate_groups(self, db_session, duplicates_for_two_users):
        """User A's GET /duplicates returns only User A's groups."""
        group_a, group_b = duplicates_for_two_users
        app = _make_app_with_user(db_session, USER_A_ID)

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.get("/api/v1/duplicates")

            assert response.status_code == 200
            data = response.json()
            returned_group_ids = {g["group_id"] for g in data}
            assert group_a.id in returned_group_ids
            assert group_b.id not in returned_group_ids
        finally:
            app.dependency_overrides.clear()

    @pytest.mark.asyncio
    async def test_user_b_sees_only_own_duplicate_groups(self, db_session, duplicates_for_two_users):
        """User B's GET /duplicates returns only User B's groups."""
        group_a, group_b = duplicates_for_two_users
        app = _make_app_with_user(db_session, USER_B_ID)

        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.get("/api/v1/duplicates")

            assert response.status_code == 200
            data = response.json()
            returned_group_ids = {g["group_id"] for g in data}
            assert group_b.id in returned_group_ids
            assert group_a.id not in returned_group_ids
        finally:
            app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# DB query isolation unit tests
# ---------------------------------------------------------------------------

class TestUserIdFilteringInQueries:
    """Direct DB query tests — confirm user_id is always in WHERE clause."""

    @pytest.mark.asyncio
    async def test_photos_query_filters_by_user_id(self, db_session, photos_for_two_users):
        """Selecting photos with user_id=USER_A_ID returns only User A's photos."""
        result = await db_session.execute(
            select(Photo).where(Photo.user_id == USER_A_ID)
        )
        photos = result.scalars().all()
        assert len(photos) == 3
        for p in photos:
            assert p.user_id == USER_A_ID

    @pytest.mark.asyncio
    async def test_duplicate_groups_query_filters_by_user_id(self, db_session, duplicates_for_two_users):
        """Selecting duplicate groups with user_id=USER_B_ID returns only User B's groups."""
        result = await db_session.execute(
            select(DuplicateGroup).where(DuplicateGroup.user_id == USER_B_ID)
        )
        groups = result.scalars().all()
        assert len(groups) == 1
        assert groups[0].user_id == USER_B_ID

    @pytest.mark.asyncio
    async def test_storage_stats_query_filters_by_user_id(self, db_session, stats_for_two_users):
        """Selecting storage stats with user_id=USER_A_ID returns only User A's stats."""
        result = await db_session.execute(
            select(StorageStat).where(StorageStat.user_id == USER_A_ID)
        )
        stats = result.scalars().all()
        assert len(stats) == 1
        assert stats[0].user_id == USER_A_ID
        assert stats[0].service == "google_photos"
