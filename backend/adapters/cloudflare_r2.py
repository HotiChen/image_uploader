import asyncio
import mimetypes
import os
from datetime import datetime, timezone
from functools import partial

import boto3
from botocore.exceptions import ClientError, NoCredentialsError

from backend.adapters.base import PhotoMeta, QuotaInfo, StorageAdapter

_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic", ".heif", ".tiff", ".bmp"}


class CloudflareR2Adapter(StorageAdapter):
    service_name = "cloudflare_r2"  # 預設值；多 bucket 時由 __init__ 覆寫

    def __init__(self, access_key: str, secret_key: str, endpoint: str, bucket: str):
        self._bucket = bucket
        self._endpoint = endpoint
        self._access_key = access_key
        self._secret_key = secret_key
        # 每個 bucket 有獨立的 service_name
        self.service_name = f"r2_{bucket}"
        self._client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name="auto",
        )

    @classmethod
    def list_all_buckets(cls, access_key: str, secret_key: str, endpoint: str) -> list[str]:
        """列出帳號下所有 bucket 名稱。"""
        client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            region_name="auto",
        )
        resp = client.list_buckets()
        return [b["Name"] for b in resp.get("Buckets", [])]

    def _is_image(self, key: str) -> bool:
        ext = os.path.splitext(key)[1].lower()
        return ext in _IMAGE_EXTENSIONS

    def _obj_to_photo_meta(self, obj: dict) -> PhotoMeta:
        key = obj["Key"]
        return PhotoMeta(
            remote_id=key,
            filename=os.path.basename(key),
            file_size=obj.get("Size", 0),
            width=None,
            height=None,
            taken_at=obj.get("LastModified"),
            thumbnail_url=f"r2://{self._bucket}/{key}",
        )

    async def list_photos(
        self, page_token: str | None = None
    ) -> tuple[list[PhotoMeta], str | None]:
        loop = asyncio.get_event_loop()
        kwargs: dict = {"Bucket": self._bucket, "MaxKeys": 100}
        if page_token:
            kwargs["ContinuationToken"] = page_token

        resp = await loop.run_in_executor(
            None, partial(self._client.list_objects_v2, **kwargs)
        )
        objects = resp.get("Contents", [])
        photos = [self._obj_to_photo_meta(o) for o in objects if self._is_image(o["Key"])]
        next_token = resp.get("NextContinuationToken")
        return photos, next_token

    async def get_storage_quota(self) -> QuotaInfo:
        loop = asyncio.get_event_loop()
        photo_count = 0
        used_bytes = 0
        paginator = self._client.get_paginator("list_objects_v2")

        def _paginate():
            nonlocal photo_count, used_bytes
            for page in paginator.paginate(Bucket=self._bucket):
                for obj in page.get("Contents", []):
                    if self._is_image(obj["Key"]):
                        photo_count += 1
                        used_bytes += obj.get("Size", 0)

        await loop.run_in_executor(None, _paginate)
        return QuotaInfo(used_bytes=used_bytes, total_bytes=None, photo_count=photo_count)

    async def upload(self, file_path: str, filename: str) -> PhotoMeta:
        loop = asyncio.get_event_loop()
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        file_size = os.path.getsize(file_path)

        def _upload():
            with open(file_path, "rb") as f:
                self._client.upload_fileobj(
                    f,
                    self._bucket,
                    filename,
                    ExtraArgs={"ContentType": content_type},
                )

        await loop.run_in_executor(None, _upload)
        return PhotoMeta(
            remote_id=filename,
            filename=filename,
            file_size=file_size,
            width=None,
            height=None,
            taken_at=datetime.now(timezone.utc).replace(tzinfo=None),
            thumbnail_url=f"r2://{self._bucket}/{filename}",
        )

    async def get_thumbnail_url(self, remote_id: str, size: int = 256) -> str:
        """生成 presigned URL，有效期 1 小時，瀏覽器可直接存取。"""
        loop = asyncio.get_event_loop()
        url = await loop.run_in_executor(
            None,
            partial(
                self._client.generate_presigned_url,
                "get_object",
                Params={"Bucket": self._bucket, "Key": remote_id},
                ExpiresIn=3600,
            ),
        )
        return url

    async def validate_token(self) -> bool:
        loop = asyncio.get_event_loop()
        try:
            await loop.run_in_executor(
                None, partial(self._client.list_objects_v2, Bucket=self._bucket, MaxKeys=1)
            )
            return True
        except (ClientError, NoCredentialsError):
            return False
