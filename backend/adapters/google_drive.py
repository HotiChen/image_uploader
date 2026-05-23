import json
from datetime import datetime

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from backend.adapters.base import PhotoMeta, QuotaInfo, StorageAdapter

_IMAGE_MIME_TYPES = {
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "image/heic",
    "image/tiff",
    "image/bmp",
}

_SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/drive.file",
]


class GoogleDriveAdapter(StorageAdapter):
    service_name = "google_drive"

    def __init__(self, credentials: Credentials):
        self._credentials = credentials

    @classmethod
    def from_token_dict(cls, token_dict: dict) -> "GoogleDriveAdapter":
        creds = Credentials(
            token=token_dict.get("access_token"),
            refresh_token=token_dict.get("refresh_token"),
            token_uri="https://oauth2.googleapis.com/token",
            client_id=token_dict.get("client_id"),
            client_secret=token_dict.get("client_secret"),
            scopes=_SCOPES,
        )
        return cls(creds)

    def _refresh_if_needed(self) -> None:
        if self._credentials.expired and self._credentials.refresh_token:
            self._credentials.refresh(Request())

    def _build_service(self):
        self._refresh_if_needed()
        return build("drive", "v3", credentials=self._credentials, cache_discovery=False)

    def _file_to_photo_meta(self, f: dict) -> PhotoMeta:
        image_meta = f.get("imageMediaMetadata", {})
        taken_str = image_meta.get("time")
        taken_at: datetime | None = None
        if taken_str:
            for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
                try:
                    taken_at = datetime.strptime(taken_str, fmt)
                    break
                except ValueError:
                    continue

        return PhotoMeta(
            remote_id=f["id"],
            filename=f.get("name", ""),
            file_size=int(f.get("size", 0)),
            width=image_meta.get("width"),
            height=image_meta.get("height"),
            taken_at=taken_at,
            thumbnail_url=f.get("thumbnailLink", ""),
        )

    async def list_photos(
        self, page_token: str | None = None
    ) -> tuple[list[PhotoMeta], str | None]:
        import asyncio
        loop = asyncio.get_event_loop()

        def _list():
            service = self._build_service()
            mime_query = " or ".join(f"mimeType='{m}'" for m in _IMAGE_MIME_TYPES)
            kwargs: dict = {
                "q": f"({mime_query}) and trashed=false",
                "fields": "nextPageToken,files(id,name,size,mimeType,thumbnailLink,imageMediaMetadata)",
                "pageSize": 100,
            }
            if page_token:
                kwargs["pageToken"] = page_token
            return service.files().list(**kwargs).execute()

        resp = await loop.run_in_executor(None, _list)
        files = resp.get("files", [])
        photos = [self._file_to_photo_meta(f) for f in files]
        return photos, resp.get("nextPageToken")

    async def get_storage_quota(self) -> QuotaInfo:
        import asyncio
        loop = asyncio.get_event_loop()

        def _quota():
            service = self._build_service()
            return service.about().get(fields="storageQuota").execute()

        resp = await loop.run_in_executor(None, _quota)
        quota = resp.get("storageQuota", {})
        used = int(quota.get("usage", 0))
        limit_str = quota.get("limit")
        total = int(limit_str) if limit_str else None

        def _count():
            service = self._build_service()
            mime_query = " or ".join(f"mimeType='{m}'" for m in _IMAGE_MIME_TYPES)
            count = 0
            token = None
            while True:
                kwargs: dict = {
                    "q": f"({mime_query}) and trashed=false",
                    "fields": "nextPageToken,files(id)",
                    "pageSize": 1000,
                }
                if token:
                    kwargs["pageToken"] = token
                r = service.files().list(**kwargs).execute()
                count += len(r.get("files", []))
                token = r.get("nextPageToken")
                if not token:
                    break
            return count

        photo_count = await loop.run_in_executor(None, _count)
        return QuotaInfo(used_bytes=used, total_bytes=total, photo_count=photo_count)

    async def upload(self, file_path: str, filename: str) -> PhotoMeta:
        import asyncio
        import mimetypes
        import os
        loop = asyncio.get_event_loop()
        content_type = mimetypes.guess_type(filename)[0] or "image/jpeg"

        def _upload():
            service = self._build_service()
            metadata = {"name": filename}
            media = MediaFileUpload(file_path, mimetype=content_type)
            resp = service.files().create(
                body=metadata,
                media_body=media,
                fields="id,name,size,thumbnailLink,imageMediaMetadata",
            ).execute()
            return resp

        resp = await loop.run_in_executor(None, _upload)
        return self._file_to_photo_meta(resp)

    async def get_thumbnail_url(self, remote_id: str, size: int = 256) -> str:
        import asyncio
        loop = asyncio.get_event_loop()

        def _get():
            service = self._build_service()
            f = service.files().get(
                fileId=remote_id, fields="thumbnailLink"
            ).execute()
            return f.get("thumbnailLink", "")

        return await loop.run_in_executor(None, _get)

    async def validate_token(self) -> bool:
        import asyncio
        loop = asyncio.get_event_loop()
        try:
            def _check():
                service = self._build_service()
                service.about().get(fields="user").execute()
            await loop.run_in_executor(None, _check)
            return True
        except Exception:
            return False
