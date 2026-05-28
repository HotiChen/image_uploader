import json
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete

from backend.adapters.base import StorageAdapter
from backend.adapters.google_drive import GoogleDriveAdapter
from backend.adapters.google_photos import GooglePhotosAdapter
from backend.adapters.cloudflare_r2 import CloudflareR2Adapter
from backend.config import get_settings, get_enabled_services
from backend.database import AsyncSessionLocal
from backend.models.photo import Photo, StorageStat
from backend.models.service_token import ServiceToken
from backend.utils.crypto import decrypt_token

_sync_status: dict[str, dict] = {}


def get_sync_status() -> dict:
    return dict(_sync_status)


async def _load_adapter_for_service(service: str, db: AsyncSession) -> StorageAdapter | None:
    settings = get_settings()
    user_id = settings.local_user_id

    match service:
        case "cloudflare_r2":
            if not settings.r2_access_key:
                return None
            from backend.adapters.registry import _get_r2_bucket_list
            buckets = _get_r2_bucket_list(settings)
            bucket = buckets[0] if buckets else settings.r2_bucket
            if not bucket:
                return None
            return CloudflareR2Adapter(
                access_key=settings.r2_access_key,
                secret_key=settings.r2_secret_key,
                endpoint=settings.r2_endpoint,
                bucket=bucket,
            )

        case _ if service.startswith("r2_"):
            if not settings.r2_access_key:
                return None
            bucket = service[3:]  # strip "r2_" prefix
            return CloudflareR2Adapter(
                access_key=settings.r2_access_key,
                secret_key=settings.r2_secret_key,
                endpoint=settings.r2_endpoint,
                bucket=bucket,
            )

        case "google_drive" | "google_photos":
            result = await db.execute(
                select(ServiceToken).where(
                    ServiceToken.user_id == user_id,
                    ServiceToken.service == "google",
                )
            )
            token_row = result.scalar_one_or_none()
            if not token_row:
                return None

            extra = json.loads(decrypt_token(token_row.extra_data)) if token_row.extra_data else {}
            creds_dict = {
                "access_token": decrypt_token(token_row.access_token),
                "refresh_token": decrypt_token(token_row.refresh_token) if token_row.refresh_token else None,
                "client_id": extra.get("client_id", settings.google_client_id),
                "client_secret": extra.get("client_secret", settings.google_client_secret),
            }
            if service == "google_photos":
                return GooglePhotosAdapter.from_token_dict(creds_dict)
            else:
                return GoogleDriveAdapter.from_token_dict(creds_dict)

        case "flickr":
            result = await db.execute(
                select(ServiceToken).where(
                    ServiceToken.user_id == user_id,
                    ServiceToken.service == "flickr",
                )
            )
            token_row = result.scalar_one_or_none()
            if not token_row:
                return None

            from backend.adapters.flickr import FlickrAdapter
            extra = json.loads(decrypt_token(token_row.extra_data)) if token_row.extra_data else {}
            return FlickrAdapter(
                api_key=settings.flickr_api_key,
                api_secret=settings.flickr_api_secret,
                access_token=extra.get("access_token", ""),
                token_secret=extra.get("token_secret", ""),
            )

        case _:
            return None


async def sync_service(service: str) -> dict:
    _sync_status[service] = {"status": "running", "progress": 0}
    settings = get_settings()
    user_id = settings.local_user_id
    logger = logging.getLogger(__name__)

    async with AsyncSessionLocal() as db:
        try:
            adapter = await _load_adapter_for_service(service, db)
            if adapter is None:
                _sync_status[service] = {"status": "idle", "progress": 0, "error": "Not configured"}
                return {"service": service, "synced": 0, "error": "Not configured"}

            now = datetime.now(timezone.utc).replace(tzinfo=None)
            synced_count = 0
            page_token = None
            page_num = 0

            # Process photos page by page — avoid loading entire library into memory
            while True:
                photos, page_token = await adapter.list_photos(page_token)

                for photo_meta in photos:
                    result = await db.execute(
                        select(Photo).where(
                            Photo.user_id == user_id,
                            Photo.service == service,
                            Photo.remote_id == photo_meta.remote_id,
                        )
                    )
                    existing = result.scalar_one_or_none()
                    if existing:
                        existing.filename = photo_meta.filename
                        existing.file_size = photo_meta.file_size
                        existing.width = photo_meta.width
                        existing.height = photo_meta.height
                        existing.taken_at = photo_meta.taken_at
                        existing.thumbnail_url = photo_meta.thumbnail_url
                        existing.synced_at = now
                    else:
                        db.add(
                            Photo(
                                id=str(uuid.uuid4()),
                                user_id=user_id,
                                service=service,
                                remote_id=photo_meta.remote_id,
                                filename=photo_meta.filename,
                                file_size=photo_meta.file_size,
                                width=photo_meta.width,
                                height=photo_meta.height,
                                taken_at=photo_meta.taken_at,
                                thumbnail_url=photo_meta.thumbnail_url,
                                synced_at=now,
                            )
                        )
                    synced_count += 1

                # Commit each page so memory stays bounded and partial progress is saved
                await db.commit()
                page_num += 1
                _sync_status[service] = {"status": "running", "progress": min(page_num * 10, 90)}

                if not page_token:
                    break

        except Exception as e:
            await db.rollback()
            _sync_status[service] = {"status": "idle", "progress": 0, "error": str(e)}
            return {"service": service, "synced": 0, "error": str(e)}

    # Fetch quota separately — its failure should NOT roll back photo data
    async with AsyncSessionLocal() as db:
        try:
            adapter = await _load_adapter_for_service(service, db)
            if adapter:
                now = datetime.now(timezone.utc).replace(tzinfo=None)
                quota = await adapter.get_storage_quota()
                result = await db.execute(
                    select(StorageStat).where(
                        StorageStat.user_id == user_id,
                        StorageStat.service == service,
                    )
                )
                stat = result.scalar_one_or_none()
                if stat:
                    stat.used_bytes = quota.used_bytes
                    stat.total_bytes = quota.total_bytes
                    stat.photo_count = quota.photo_count
                    stat.updated_at = now
                else:
                    db.add(
                        StorageStat(
                            user_id=user_id,
                            service=service,
                            used_bytes=quota.used_bytes,
                            total_bytes=quota.total_bytes,
                            photo_count=quota.photo_count,
                            updated_at=now,
                        )
                    )
                await db.commit()
        except Exception as quota_err:
            logger.warning("Quota fetch failed for %s: %s", service, quota_err)

    now_iso = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
    _sync_status[service] = {"status": "idle", "progress": 100, "last_synced": now_iso}
    return {"service": service, "synced": synced_count}


async def sync_all() -> list[dict]:
    results = []
    for service in get_enabled_services():
        result = await sync_service(service)
        results.append(result)
    return results
