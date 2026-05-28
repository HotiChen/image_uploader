"""
Duplicate detection engine — Phase 2 implementation.

Flow:
1. Compute pHash for photos where phash IS NULL (download thumbnail → imagehash.phash)
2. Build BK-tree over all phashes; compare new photos (hamming distance ≤ threshold)
3. Write results to duplicate_groups + duplicate_members (incremental)
"""
import uuid
from datetime import datetime, timezone
from io import BytesIO

import httpx
import imagehash
import pybktree
from PIL import Image
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from backend.config import get_yaml_config
from backend.models.photo import Photo
from backend.models.duplicate_group import DuplicateGroup, DuplicateMember


# ---------------------------------------------------------------------------
# pHash helpers
# ---------------------------------------------------------------------------

def _hamming_distance(a: str, b: str) -> int:
    """Hamming distance between two hex pHash strings."""
    val_a = int(a, 16)
    val_b = int(b, 16)
    return bin(val_a ^ val_b).count("1")


async def _resolve_thumbnail_url(url: str) -> str | None:
    """Convert r2:// pseudo-URLs to a fetchable HTTPS presigned URL."""
    if not url.startswith("r2://"):
        return url
    from backend.config import get_settings
    from backend.adapters.cloudflare_r2 import CloudflareR2Adapter
    settings = get_settings()
    rest = url[5:]  # strip r2://
    bucket, key = rest.split("/", 1)
    adapter = CloudflareR2Adapter(
        access_key=settings.r2_access_key,
        secret_key=settings.r2_secret_key,
        endpoint=settings.r2_endpoint,
        bucket=bucket,
    )
    return await adapter.get_thumbnail_url(key)


async def compute_phash(thumbnail_url: str) -> str:
    """Download a thumbnail and compute its pHash as a hex string."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(thumbnail_url)
        resp.raise_for_status()
        image_data = resp.content

    img = Image.open(BytesIO(image_data)).convert("RGB")
    h = imagehash.phash(img)
    return str(h)


# ---------------------------------------------------------------------------
# Main scan function
# ---------------------------------------------------------------------------

async def run_dedup_scan(user_id: str, db: AsyncSession) -> None:
    """
    Full incremental duplicate scan for a user:
    1. Compute phash for photos with phash IS NULL
    2. Find duplicates using BK-tree (hamming distance ≤ threshold)
    3. Write new duplicate groups (skip already-grouped photos)
    """
    config = get_yaml_config()
    threshold: int = config.get("dedup", {}).get("hamming_threshold", 10)

    # Step 1: compute phash for photos that don't have one yet
    null_phash_result = await db.execute(
        select(Photo).where(Photo.user_id == user_id, Photo.phash.is_(None))
    )
    null_photos = null_phash_result.scalars().all()

    for photo in null_photos:
        if not photo.thumbnail_url:
            continue
        try:
            url = await _resolve_thumbnail_url(photo.thumbnail_url)
            if not url:
                continue
            phash_str = await compute_phash(url)
            photo.phash = phash_str
        except Exception:
            # Skip this photo if download/hash fails; leave phash as NULL
            pass

    await db.flush()

    # Step 2: load all photos that have phash
    all_phash_result = await db.execute(
        select(Photo).where(Photo.user_id == user_id, Photo.phash.is_not(None))
    )
    all_photos = all_phash_result.scalars().all()

    if len(all_photos) < 2:
        await db.commit()
        return

    # Step 3: load already-grouped photo IDs to avoid re-grouping
    grouped_result = await db.execute(
        select(DuplicateMember.photo_id)
        .join(DuplicateGroup, DuplicateMember.group_id == DuplicateGroup.id)
        .where(DuplicateGroup.user_id == user_id)
    )
    already_grouped_ids: set[str] = {row[0] for row in grouped_result.all()}

    # Step 4: build BK-tree from ALL photos with phash
    # pybktree expects (distance_func, items)
    tree = pybktree.BKTree(_hamming_distance)
    # Map phash hex → list of photo ids (multiple photos can share same hash)
    hash_to_photos: dict[str, list[str]] = {}
    for photo in all_photos:
        if photo.phash not in hash_to_photos:
            hash_to_photos[photo.phash] = []
        hash_to_photos[photo.phash].append(photo.id)
        tree.add(photo.phash)

    # Step 5: find new duplicates (only for photos NOT yet in a group)
    new_photos = [p for p in all_photos if p.id not in already_grouped_ids]

    # Track new groups: set of frozensets of photo_ids already processed this run
    processed_pairs: set[frozenset] = set()
    new_groups: list[tuple[str, list[str]]] = []  # (group_id, [photo_ids])

    for photo in new_photos:
        if photo.id in already_grouped_ids:
            continue
        if not photo.phash:
            continue

        # Find all hashes within threshold
        matches = tree.find(photo.phash, threshold)
        # matches is list of (distance, hash_str)
        matched_photo_ids: set[str] = set()
        for _dist, matched_hash in matches:
            for pid in hash_to_photos.get(matched_hash, []):
                if pid != photo.id:
                    matched_photo_ids.add(pid)

        if not matched_photo_ids:
            continue

        # Build a group containing this photo + all its matches
        group_photo_ids = {photo.id} | matched_photo_ids

        # Skip if this exact group was already created in this run
        frozen_group = frozenset(group_photo_ids)
        if frozen_group in processed_pairs:
            continue
        processed_pairs.add(frozen_group)

        # Skip if all members are already grouped
        if group_photo_ids.issubset(already_grouped_ids):
            continue

        group_id = str(uuid.uuid4())
        new_groups.append((group_id, list(group_photo_ids)))

        # Mark these as grouped so they won't be re-processed this run
        already_grouped_ids.update(group_photo_ids)

    # Step 6: persist new groups
    for group_id, photo_ids in new_groups:
        db.add(DuplicateGroup(
            id=group_id,
            user_id=user_id,
            detected_at=datetime.now(timezone.utc).replace(tzinfo=None),
        ))
        for pid in photo_ids:
            db.add(DuplicateMember(group_id=group_id, photo_id=pid))

    await db.commit()
