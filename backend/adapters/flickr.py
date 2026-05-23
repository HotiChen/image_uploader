"""
Flickr Adapter — uses flickrapi (sync) wrapped in asyncio.run_in_executor.

OAuth1 token stored in service_tokens.extra_data (JSON):
  {"access_token": "...", "token_secret": "..."}
"""
import asyncio
from datetime import datetime
from functools import partial

import flickrapi

from backend.adapters.base import PhotoMeta, QuotaInfo, StorageAdapter

_THUMBNAIL_SIZE = "m"  # Flickr size suffix for ~240px thumbnail


class FlickrAdapter(StorageAdapter):
    service_name = "flickr"

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        access_token: str,
        token_secret: str,
    ):
        self._api = flickrapi.FlickrAPI(
            api_key,
            api_secret,
            format="parsed-json",
            token=flickrapi.auth.FlickrAccessToken(
                token=access_token,
                token_secret=token_secret,
                access_level="read",
            ),
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _call_api(self, method_func, *args, **kwargs) -> dict:
        """Run a synchronous flickrapi call in the default thread executor."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, partial(method_func, *args, **kwargs))

    # ------------------------------------------------------------------
    # StorageAdapter interface
    # ------------------------------------------------------------------

    async def list_photos(
        self, page_token: str | None = None
    ) -> tuple[list[PhotoMeta], str | None]:
        page = int(page_token) if page_token else 1

        resp = await self._call_api(
            self._api.photos.search,
            user_id="me",
            page=page,
            per_page=100,
            extras="date_taken,url_m,o_dims",
        )

        photos_data = resp.get("photos", {})
        items = photos_data.get("photo", [])
        current_page = int(photos_data.get("page", 1))
        total_pages = int(photos_data.get("pages", 1))

        photos = [self._photo_to_meta(p) for p in items]
        next_token = str(current_page + 1) if current_page < total_pages else None
        return photos, next_token

    async def get_storage_quota(self) -> QuotaInfo:
        resp = await self._call_api(
            self._api.people.getInfo,
            user_id="me",
        )
        person = resp.get("person", {})

        photo_count_raw = person.get("photos", {}).get("count", {})
        if isinstance(photo_count_raw, dict):
            photo_count = int(photo_count_raw.get("_content", 0))
        else:
            photo_count = int(photo_count_raw or 0)

        quota_info = person.get("quota", {})
        used_bytes_raw = quota_info.get("usedbytes", 0)
        max_bytes_raw = quota_info.get("maxbytes", None)

        used_bytes = int(used_bytes_raw) if used_bytes_raw else 0
        total_bytes = int(max_bytes_raw) if max_bytes_raw else None

        return QuotaInfo(
            used_bytes=used_bytes,
            total_bytes=total_bytes,
            photo_count=photo_count,
        )

    async def upload(self, file_path: str, filename: str) -> PhotoMeta:
        loop = asyncio.get_event_loop()
        resp = await loop.run_in_executor(
            None,
            partial(self._api.upload, filename=file_path, title=filename),
        )
        photo_id = resp.find("photoid").text
        return PhotoMeta(
            remote_id=photo_id,
            filename=filename,
            file_size=0,
            width=None,
            height=None,
            taken_at=datetime.utcnow(),
            thumbnail_url=f"https://live.staticflickr.com/{photo_id}_{_THUMBNAIL_SIZE}.jpg",
        )

    async def get_thumbnail_url(self, remote_id: str, size: int = 256) -> str:
        # Flickr: fetch photo info to get the farm/server/secret for URL construction
        resp = await self._call_api(
            self._api.photos.getInfo,
            photo_id=remote_id,
        )
        photo = resp.get("photo", {})
        farm = photo.get("farm", "")
        server = photo.get("server", "")
        secret = photo.get("secret", "")
        return f"https://farm{farm}.staticflickr.com/{server}/{remote_id}_{secret}_m.jpg"

    async def validate_token(self) -> bool:
        try:
            await self._call_api(
                self._api.people.getInfo,
                user_id="me",
            )
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Private: parse photo dict to PhotoMeta
    # ------------------------------------------------------------------

    def _photo_to_meta(self, photo: dict) -> PhotoMeta:
        date_taken_str = photo.get("datetaken", "")
        taken_at: datetime | None = None
        if date_taken_str:
            try:
                taken_at = datetime.strptime(date_taken_str, "%Y-%m-%d %H:%M:%S")
            except ValueError:
                pass

        width_raw = photo.get("width_m") or photo.get("o_width")
        height_raw = photo.get("height_m") or photo.get("o_height")

        thumbnail_url = photo.get("url_m", "")

        return PhotoMeta(
            remote_id=photo.get("id", ""),
            filename=photo.get("title", ""),
            file_size=0,
            width=int(width_raw) if width_raw else None,
            height=int(height_raw) if height_raw else None,
            taken_at=taken_at,
            thumbnail_url=thumbnail_url,
        )
