"""
Google Photos Adapter — uses Google Photos Library API (REST).

OAuth2 token is shared with Google Drive (service='google' in service_tokens).
"""
import asyncio
from datetime import datetime

import httpx
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

from backend.adapters.base import PhotoMeta, QuotaInfo, StorageAdapter

_PHOTOS_API_BASE = "https://photoslibrary.googleapis.com/v1"
_DRIVE_API_BASE = "https://www.googleapis.com/drive/v3"

_SCOPES = [
    "https://www.googleapis.com/auth/photoslibrary.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/drive.file",
]


class GooglePhotosAdapter(StorageAdapter):
    service_name = "google_photos"

    def __init__(self, credentials: Credentials):
        self._credentials = credentials

    @classmethod
    def from_token_dict(cls, token_dict: dict) -> "GooglePhotosAdapter":
        creds = Credentials(
            token=token_dict.get("access_token"),
            refresh_token=token_dict.get("refresh_token"),
            token_uri="https://oauth2.googleapis.com/token",
            client_id=token_dict.get("client_id"),
            client_secret=token_dict.get("client_secret"),
            scopes=_SCOPES,
        )
        return cls(creds)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _refresh_if_needed(self) -> None:
        if self._credentials.expired and self._credentials.refresh_token:
            self._credentials.refresh(Request())

    def _auth_headers(self) -> dict[str, str]:
        self._refresh_if_needed()
        return {"Authorization": f"Bearer {self._credentials.token}"}

    async def _http_get(self, url: str, params: dict | None = None) -> dict:
        """Async GET against Google Photos Library API."""
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, headers=self._auth_headers(), params=params or {})
            resp.raise_for_status()
            return resp.json()

    async def _http_get_drive(self, url: str, params: dict | None = None) -> dict:
        """Async GET against Google Drive API (for quota info)."""
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, headers=self._auth_headers(), params=params or {})
            resp.raise_for_status()
            return resp.json()

    async def _count_photos(self) -> int:
        """Count total photos by paginating through mediaItems.list."""
        count = 0
        page_token: str | None = None
        while True:
            params: dict = {"pageSize": 100}
            if page_token:
                params["pageToken"] = page_token
            resp = await self._http_get(f"{_PHOTOS_API_BASE}/mediaItems", params=params)
            items = resp.get("mediaItems", [])
            count += len(items)
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
        return count

    # ------------------------------------------------------------------
    # StorageAdapter interface
    # ------------------------------------------------------------------

    async def list_photos(
        self, page_token: str | None = None
    ) -> tuple[list[PhotoMeta], str | None]:
        params: dict = {"pageSize": 100}
        if page_token:
            params["pageToken"] = page_token

        resp = await self._http_get(f"{_PHOTOS_API_BASE}/mediaItems", params=params)
        items = resp.get("mediaItems", [])
        photos = [self._item_to_photo_meta(item) for item in items]
        next_token = resp.get("nextPageToken") or None
        return photos, next_token

    async def get_storage_quota(self) -> QuotaInfo:
        resp = await self._http_get_drive(
            f"{_DRIVE_API_BASE}/about",
            params={"fields": "storageQuota"},
        )
        quota = resp.get("storageQuota", {})
        used = int(quota.get("usage", 0))
        limit_str = quota.get("limit")
        total = int(limit_str) if limit_str else None
        photo_count = await self._count_photos()
        return QuotaInfo(used_bytes=used, total_bytes=total, photo_count=photo_count)

    async def upload(self, file_path: str, filename: str) -> PhotoMeta:
        """Upload a photo using Google Photos Library API (upload + create)."""
        import mimetypes

        content_type = mimetypes.guess_type(filename)[0] or "image/jpeg"

        async with httpx.AsyncClient() as client:
            # Step 1: upload raw bytes
            with open(file_path, "rb") as f:
                data = f.read()

            upload_resp = await client.post(
                f"{_PHOTOS_API_BASE}/uploads",
                headers={
                    **self._auth_headers(),
                    "Content-Type": "application/octet-stream",
                    "X-Goog-Upload-Content-Type": content_type,
                    "X-Goog-Upload-Protocol": "raw",
                },
                content=data,
            )
            upload_resp.raise_for_status()
            upload_token = upload_resp.text

            # Step 2: create media item
            create_resp = await client.post(
                f"{_PHOTOS_API_BASE}/mediaItems:batchCreate",
                headers={**self._auth_headers(), "Content-Type": "application/json"},
                json={
                    "newMediaItems": [
                        {
                            "description": filename,
                            "simpleMediaItem": {
                                "fileName": filename,
                                "uploadToken": upload_token,
                            },
                        }
                    ]
                },
            )
            create_resp.raise_for_status()
            result_data = create_resp.json()

        new_item = result_data["newMediaItemResults"][0]["mediaItem"]
        return self._item_to_photo_meta(new_item)

    async def get_thumbnail_url(self, remote_id: str, size: int = 256) -> str:
        resp = await self._http_get(f"{_PHOTOS_API_BASE}/mediaItems/{remote_id}")
        base_url = resp.get("baseUrl", "")
        return f"{base_url}=w{size}"

    async def validate_token(self) -> bool:
        try:
            await self._http_get(f"{_PHOTOS_API_BASE}/mediaItems", params={"pageSize": 1})
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Private: parse API response to PhotoMeta
    # ------------------------------------------------------------------

    def _item_to_photo_meta(self, item: dict) -> PhotoMeta:
        meta = item.get("mediaMetadata", {})
        taken_at: datetime | None = None
        creation_time = meta.get("creationTime")
        if creation_time:
            for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S.%fZ"):
                try:
                    taken_at = datetime.strptime(creation_time, fmt)
                    break
                except ValueError:
                    continue

        width = meta.get("width")
        height = meta.get("height")

        base_url = item.get("baseUrl", "")
        thumbnail_url = f"{base_url}=w256" if base_url else ""

        return PhotoMeta(
            remote_id=item.get("id", ""),
            filename=item.get("filename", ""),
            file_size=0,  # Photos Library API does not expose file size directly
            width=int(width) if width else None,
            height=int(height) if height else None,
            taken_at=taken_at,
            thumbnail_url=thumbnail_url,
        )
