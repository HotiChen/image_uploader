from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime


@dataclass
class PhotoMeta:
    remote_id: str
    filename: str
    file_size: int
    width: int | None
    height: int | None
    taken_at: datetime | None
    thumbnail_url: str


@dataclass
class QuotaInfo:
    used_bytes: int
    total_bytes: int | None
    photo_count: int


class StorageAdapter(ABC):
    service_name: str

    @abstractmethod
    async def list_photos(
        self, page_token: str | None = None
    ) -> tuple[list[PhotoMeta], str | None]:
        """回傳 (照片列表, 下一頁 token)，token=None 表示最後一頁"""

    @abstractmethod
    async def get_storage_quota(self) -> QuotaInfo: ...

    @abstractmethod
    async def upload(self, file_path: str, filename: str) -> PhotoMeta: ...

    @abstractmethod
    async def get_thumbnail_url(self, remote_id: str, size: int = 256) -> str: ...

    @abstractmethod
    async def validate_token(self) -> bool:
        """檢查 token 是否還有效，用於連線狀態 API"""
