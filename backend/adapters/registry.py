import importlib
from typing import Any

from backend.adapters.base import StorageAdapter
from backend.config import get_enabled_services, get_settings

_ADAPTER_MODULE_MAP: dict[str, str] = {
    "google_drive": "backend.adapters.google_drive",
    "google_photos": "backend.adapters.google_photos",
    "flickr": "backend.adapters.flickr",
    "cloudflare_r2": "backend.adapters.cloudflare_r2",
}

_ADAPTER_CLASS_MAP: dict[str, str] = {
    "google_drive": "GoogleDriveAdapter",
    "google_photos": "GooglePhotosAdapter",
    "flickr": "FlickrAdapter",
    "cloudflare_r2": "CloudflareR2Adapter",
}


def load_adapter(service: str, **kwargs: Any) -> StorageAdapter:
    module_path = _ADAPTER_MODULE_MAP.get(service)
    class_name = _ADAPTER_CLASS_MAP.get(service)
    if not module_path or not class_name:
        raise ValueError(f"Unknown service: {service}")
    module = importlib.import_module(module_path)
    cls = getattr(module, class_name)
    return cls(**kwargs)


def _get_r2_bucket_list(settings) -> list[str]:
    """決定要使用哪些 R2 bucket。優先順序：r2_buckets > r2_bucket > 自動探索。"""
    if settings.r2_buckets:
        # 明確指定，逗號分隔
        return [b.strip() for b in settings.r2_buckets.split(",") if b.strip()]
    if settings.r2_bucket:
        # 舊設定，向下相容
        return [settings.r2_bucket]
    if settings.r2_access_key and settings.r2_secret_key and settings.r2_endpoint:
        # 自動探索所有 bucket
        from backend.adapters.cloudflare_r2 import CloudflareR2Adapter
        try:
            return CloudflareR2Adapter.list_all_buckets(
                settings.r2_access_key, settings.r2_secret_key, settings.r2_endpoint
            )
        except Exception:
            return []
    return []


def get_all_enabled_adapters() -> dict[str, StorageAdapter]:
    settings = get_settings()
    adapters: dict[str, StorageAdapter] = {}

    for service in get_enabled_services():
        try:
            match service:
                case "cloudflare_r2":
                    # 每個 bucket 建一個獨立 adapter，service key 為 r2_{bucket}
                    for bucket in _get_r2_bucket_list(settings):
                        adapter = load_adapter(
                            "cloudflare_r2",
                            access_key=settings.r2_access_key,
                            secret_key=settings.r2_secret_key,
                            endpoint=settings.r2_endpoint,
                            bucket=bucket,
                        )
                        adapters[f"r2_{bucket}"] = adapter
                    continue
                case "google_drive" | "google_photos":
                    adapter = load_adapter(service)
                case "flickr":
                    adapter = load_adapter(service)
                case _:
                    continue
            adapters[service] = adapter
        except Exception:
            pass

    return adapters
