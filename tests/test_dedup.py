"""
Tests for dedup service — pHash computation and BK-tree duplicate detection.
"""
import uuid
import pytest
import pytest_asyncio
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from backend.models.photo import Photo
from backend.models.duplicate_group import DuplicateGroup, DuplicateMember
from backend.services.dedup import compute_phash, run_dedup_scan
from tests.conftest import TEST_USER_ID


# ---------------------------------------------------------------------------
# compute_phash
# ---------------------------------------------------------------------------

class TestComputePhash:
    @pytest.mark.asyncio
    async def test_compute_phash_returns_hex_string(self):
        """compute_phash should return a non-empty hex string."""
        # Create a tiny 1x1 white PNG in memory
        from PIL import Image
        import io
        img = Image.new("RGB", (4, 4), color=(255, 255, 255))
        buf = io.BytesIO()
        img.save(buf, format="JPEG")
        buf.seek(0)

        with patch("backend.services.dedup.httpx") as mock_httpx:
            mock_response = MagicMock()
            mock_response.content = buf.read()
            mock_response.raise_for_status = MagicMock()
            mock_httpx.AsyncClient.return_value.__aenter__ = AsyncMock(return_value=MagicMock(
                get=AsyncMock(return_value=mock_response)
            ))
            mock_httpx.AsyncClient.return_value.__aexit__ = AsyncMock(return_value=False)

            result = await compute_phash("https://example.com/thumb.jpg")

        assert isinstance(result, str)
        assert len(result) > 0
        # Should be hex characters
        int(result, 16)  # raises ValueError if not valid hex

    @pytest.mark.asyncio
    async def test_compute_phash_raises_on_download_error(self):
        """compute_phash should propagate errors from HTTP client."""
        with patch("backend.services.dedup.httpx") as mock_httpx:
            mock_httpx.AsyncClient.return_value.__aenter__ = AsyncMock(return_value=MagicMock(
                get=AsyncMock(side_effect=Exception("Network error"))
            ))
            mock_httpx.AsyncClient.return_value.__aexit__ = AsyncMock(return_value=False)

            with pytest.raises(Exception):
                await compute_phash("https://bad-url.example.com/thumb.jpg")

    @pytest.mark.asyncio
    async def test_compute_phash_same_image_same_hash(self):
        """Same image content should produce same pHash."""
        from PIL import Image
        import io
        img = Image.new("RGB", (16, 16), color=(128, 64, 32))
        buf = io.BytesIO()
        img.save(buf, format="JPEG")
        img_bytes = buf.getvalue()

        async def mock_download(_url):
            mock_response = MagicMock()
            mock_response.content = img_bytes
            mock_response.raise_for_status = MagicMock()
            return mock_response

        with patch("backend.services.dedup.httpx") as mock_httpx:
            client_mock = MagicMock()
            client_mock.get = AsyncMock(side_effect=mock_download)
            mock_httpx.AsyncClient.return_value.__aenter__ = AsyncMock(return_value=client_mock)
            mock_httpx.AsyncClient.return_value.__aexit__ = AsyncMock(return_value=False)

            hash1 = await compute_phash("https://example.com/a.jpg")
            hash2 = await compute_phash("https://example.com/b.jpg")

        assert hash1 == hash2


# ---------------------------------------------------------------------------
# run_dedup_scan
# ---------------------------------------------------------------------------

class TestRunDedupScan:
    @pytest_asyncio.fixture
    async def photos_with_phash(self, db_session: AsyncSession, test_user):
        """Insert photos: 2 identical phash (duplicates) + 1 unique."""
        # Identical phash: hamming distance = 0 → duplicates
        dup_hash = "aabbccdd00112233"
        unique_hash = "ffffffffffffffff"

        photos = [
            Photo(
                id=str(uuid.uuid4()),
                user_id=TEST_USER_ID,
                service="google_photos",
                remote_id="gp_dup_1",
                filename="dup1.jpg",
                file_size=1000,
                synced_at=datetime.now(),
                thumbnail_url="https://example.com/dup1.jpg",
                phash=dup_hash,
            ),
            Photo(
                id=str(uuid.uuid4()),
                user_id=TEST_USER_ID,
                service="flickr",
                remote_id="fl_dup_2",
                filename="dup2.jpg",
                file_size=1000,
                synced_at=datetime.now(),
                thumbnail_url="https://example.com/dup2.jpg",
                phash=dup_hash,
            ),
            Photo(
                id=str(uuid.uuid4()),
                user_id=TEST_USER_ID,
                service="google_photos",
                remote_id="gp_unique",
                filename="unique.jpg",
                file_size=2000,
                synced_at=datetime.now(),
                thumbnail_url="https://example.com/unique.jpg",
                phash=unique_hash,
            ),
        ]
        for p in photos:
            db_session.add(p)
        await db_session.commit()
        return photos

    @pytest_asyncio.fixture
    async def photos_no_phash(self, db_session: AsyncSession, test_user):
        """Insert 2 photos without phash — to test phash computation trigger."""
        from PIL import Image
        import io
        img = Image.new("RGB", (8, 8), color=(200, 100, 50))
        buf = io.BytesIO()
        img.save(buf, format="JPEG")
        img_bytes = buf.getvalue()

        photos = [
            Photo(
                id=str(uuid.uuid4()),
                user_id=TEST_USER_ID,
                service="google_photos",
                remote_id="gp_nophash_1",
                filename="nophash1.jpg",
                file_size=500,
                synced_at=datetime.now(),
                thumbnail_url="https://example.com/nophash1.jpg",
                phash=None,
            ),
            Photo(
                id=str(uuid.uuid4()),
                user_id=TEST_USER_ID,
                service="flickr",
                remote_id="fl_nophash_2",
                filename="nophash2.jpg",
                file_size=600,
                synced_at=datetime.now(),
                thumbnail_url="https://example.com/nophash2.jpg",
                phash=None,
            ),
        ]
        for p in photos:
            db_session.add(p)
        await db_session.commit()
        return photos, img_bytes

    @pytest.mark.asyncio
    async def test_run_dedup_scan_creates_duplicate_group(
        self, db_session: AsyncSession, photos_with_phash
    ):
        """When two photos have same phash, a duplicate_group should be created."""
        await run_dedup_scan(TEST_USER_ID, db_session)

        result = await db_session.execute(
            select(DuplicateGroup).where(DuplicateGroup.user_id == TEST_USER_ID)
        )
        groups = result.scalars().all()
        assert len(groups) >= 1

    @pytest.mark.asyncio
    async def test_run_dedup_scan_group_has_two_members(
        self, db_session: AsyncSession, photos_with_phash
    ):
        """The duplicate group for identical photos should have exactly 2 members."""
        await run_dedup_scan(TEST_USER_ID, db_session)

        group_result = await db_session.execute(
            select(DuplicateGroup).where(DuplicateGroup.user_id == TEST_USER_ID)
        )
        groups = group_result.scalars().all()
        assert len(groups) >= 1

        member_result = await db_session.execute(
            select(DuplicateMember).where(DuplicateMember.group_id == groups[0].id)
        )
        members = member_result.scalars().all()
        assert len(members) == 2

    @pytest.mark.asyncio
    async def test_run_dedup_scan_unique_photo_not_in_group(
        self, db_session: AsyncSession, photos_with_phash
    ):
        """The unique photo should NOT be in any duplicate group."""
        unique_photo = photos_with_phash[2]
        await run_dedup_scan(TEST_USER_ID, db_session)

        member_result = await db_session.execute(
            select(DuplicateMember).where(DuplicateMember.photo_id == unique_photo.id)
        )
        members = member_result.scalars().all()
        assert len(members) == 0

    @pytest.mark.asyncio
    async def test_run_dedup_scan_computes_phash_for_null_photos(
        self, db_session: AsyncSession, photos_no_phash
    ):
        """Photos with phash=NULL should have phash computed during scan."""
        photos, img_bytes = photos_no_phash

        async def mock_download(_url):
            mock_response = MagicMock()
            mock_response.content = img_bytes
            mock_response.raise_for_status = MagicMock()
            return mock_response

        with patch("backend.services.dedup.httpx") as mock_httpx:
            client_mock = MagicMock()
            client_mock.get = AsyncMock(side_effect=mock_download)
            mock_httpx.AsyncClient.return_value.__aenter__ = AsyncMock(return_value=client_mock)
            mock_httpx.AsyncClient.return_value.__aexit__ = AsyncMock(return_value=False)

            await run_dedup_scan(TEST_USER_ID, db_session)

        # All photos should now have phash
        for photo in photos:
            result = await db_session.execute(
                select(Photo).where(Photo.id == photo.id)
            )
            updated_photo = result.scalar_one()
            assert updated_photo.phash is not None
            assert len(updated_photo.phash) > 0

    @pytest.mark.asyncio
    async def test_run_dedup_scan_no_duplicates_no_groups(self, db_session: AsyncSession, test_user):
        """When no photos share similar hashes, no groups should be created."""
        # Insert photos with maximally different hashes
        hashes = ["0000000000000000", "ffffffffffffffff", "aaaaaaaaaaaaaaaa"]
        for i, h in enumerate(hashes):
            db_session.add(Photo(
                id=str(uuid.uuid4()),
                user_id=TEST_USER_ID,
                service="google_photos",
                remote_id=f"unique_{i}",
                filename=f"unique_{i}.jpg",
                file_size=100,
                synced_at=datetime.now(),
                thumbnail_url=f"https://example.com/u{i}.jpg",
                phash=h,
            ))
        await db_session.commit()

        await run_dedup_scan(TEST_USER_ID, db_session)

        result = await db_session.execute(
            select(DuplicateGroup).where(DuplicateGroup.user_id == TEST_USER_ID)
        )
        groups = result.scalars().all()
        assert len(groups) == 0

    @pytest.mark.asyncio
    async def test_run_dedup_scan_incremental_no_regrp(
        self, db_session: AsyncSession, photos_with_phash
    ):
        """Running scan twice should not create duplicate groups for already-grouped photos."""
        await run_dedup_scan(TEST_USER_ID, db_session)

        result1 = await db_session.execute(
            select(DuplicateGroup).where(DuplicateGroup.user_id == TEST_USER_ID)
        )
        count1 = len(result1.scalars().all())

        await run_dedup_scan(TEST_USER_ID, db_session)

        result2 = await db_session.execute(
            select(DuplicateGroup).where(DuplicateGroup.user_id == TEST_USER_ID)
        )
        count2 = len(result2.scalars().all())

        assert count2 == count1
