"""
Upload coordination — Phase 3.

Provides:
- get_adapter_for_service(): load the correct adapter for a target service
- upload_to_service(): run upload with exponential backoff retry (max 3 attempts)
"""
import asyncio
import logging
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession

from backend.adapters.base import PhotoMeta, StorageAdapter
from backend.services.sync import _load_adapter_for_service
from backend.database import AsyncSessionLocal

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3
_BASE_DELAY = 1.0  # seconds


async def get_adapter_for_service(service: str, db: AsyncSession | None = None) -> StorageAdapter | None:
    """Return the StorageAdapter for the given service, or None if not available."""
    if db is not None:
        return await _load_adapter_for_service(service, db)

    async with AsyncSessionLocal() as session:
        return await _load_adapter_for_service(service, session)


async def upload_to_service(
    service: str,
    file_path: str,
    filename: str,
    db: AsyncSession | None = None,
) -> PhotoMeta:
    """
    Upload a file to the specified service with exponential backoff retry.

    Raises:
        ValueError: service not found / not connected
        RuntimeError: upload failed after all retries
    """
    adapter = await get_adapter_for_service(service, db)
    if adapter is None:
        raise ValueError(f"Service '{service}' is not configured or not connected")

    last_exc: Exception | None = None
    for attempt in range(1, _MAX_RETRIES + 1):
        try:
            return await adapter.upload(file_path, filename)
        except Exception as exc:
            last_exc = exc
            if attempt < _MAX_RETRIES:
                delay = _BASE_DELAY * (2 ** (attempt - 1))
                logger.warning(
                    "Upload attempt %d/%d failed for %s: %s. Retrying in %.1fs",
                    attempt, _MAX_RETRIES, service, exc, delay,
                )
                await asyncio.sleep(delay)
            else:
                logger.error(
                    "Upload failed after %d attempts for %s: %s",
                    _MAX_RETRIES, service, exc,
                )

    raise RuntimeError(f"Upload to '{service}' failed after {_MAX_RETRIES} attempts: {last_exc}") from last_exc
