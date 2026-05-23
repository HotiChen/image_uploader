"""
pytest fixtures for Photo Manager Phase 2 tests.
"""
import asyncio
import uuid
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase

from backend.database import Base
from backend.models.user import User
from backend.models.photo import Photo, StorageStat
from backend.models.service_token import ServiceToken
from backend.models.duplicate_group import DuplicateGroup, DuplicateMember
from backend.adapters.base import PhotoMeta, QuotaInfo


# ---------------------------------------------------------------------------
# In-memory SQLite engine for tests
# ---------------------------------------------------------------------------

TEST_DB_URL = "sqlite+aiosqlite:///:memory:"


@pytest.fixture(scope="session")
def event_loop():
    """Single event loop for all session-scoped async fixtures."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(scope="function")
async def db_engine():
    engine = create_async_engine(TEST_DB_URL, echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture(scope="function")
async def db_session(db_engine):
    """Yields a fresh AsyncSession for each test."""
    session_factory = async_sessionmaker(
        bind=db_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with session_factory() as session:
        yield session
        await session.rollback()


# ---------------------------------------------------------------------------
# Default user / token setup
# ---------------------------------------------------------------------------

TEST_USER_ID = "test_user"


@pytest_asyncio.fixture(scope="function")
async def test_user(db_session: AsyncSession):
    user = User(id=TEST_USER_ID, email="test@example.com")
    db_session.add(user)
    await db_session.commit()
    return user


# ---------------------------------------------------------------------------
# Sample PhotoMeta factory
# ---------------------------------------------------------------------------

def make_photo_meta(
    remote_id: str = "photo_001",
    filename: str = "test.jpg",
    file_size: int = 1024,
    width: int = 1920,
    height: int = 1080,
    taken_at: datetime | None = None,
    thumbnail_url: str = "https://example.com/thumb/001.jpg",
) -> PhotoMeta:
    return PhotoMeta(
        remote_id=remote_id,
        filename=filename,
        file_size=file_size,
        width=width,
        height=height,
        taken_at=taken_at or datetime(2024, 1, 1, 12, 0, 0),
        thumbnail_url=thumbnail_url,
    )


def make_quota_info(
    used_bytes: int = 1_000_000,
    total_bytes: int | None = 15_000_000_000,
    photo_count: int = 10,
) -> QuotaInfo:
    return QuotaInfo(
        used_bytes=used_bytes,
        total_bytes=total_bytes,
        photo_count=photo_count,
    )


# ---------------------------------------------------------------------------
# Photo DB record factory
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def sample_photos(db_session: AsyncSession, test_user):
    """Insert a few Photo records for testing."""
    photos = [
        Photo(
            id=str(uuid.uuid4()),
            user_id=TEST_USER_ID,
            service="google_photos",
            remote_id=f"gp_{i}",
            filename=f"photo_{i}.jpg",
            file_size=1000 + i,
            width=1920,
            height=1080,
            taken_at=datetime(2024, 1, i + 1, 12, 0, 0),
            synced_at=datetime(2024, 6, 1),
            thumbnail_url=f"https://example.com/thumb/gp_{i}.jpg",
            phash=None,
        )
        for i in range(3)
    ]
    for p in photos:
        db_session.add(p)
    await db_session.commit()
    return photos
