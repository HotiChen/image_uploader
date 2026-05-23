from pathlib import Path
from functools import lru_cache

import yaml
from pydantic import ConfigDict
from pydantic_settings import BaseSettings


BASE_DIR = Path(__file__).parent.parent


class Settings(BaseSettings):
    model_config = ConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/v1/auth/google/callback"

    flickr_api_key: str = ""
    flickr_api_secret: str = ""
    flickr_redirect_uri: str = "http://localhost:8000/api/v1/auth/flickr/callback"

    r2_access_key: str = ""
    r2_secret_key: str = ""
    r2_endpoint: str = ""
    r2_bucket: str = ""          # 單一 bucket（舊設定，向下相容）
    r2_buckets: str = ""         # 逗號分隔多個 bucket；空白 = 自動探索所有 bucket

    secret_key: str = ""
    database_url: str = "sqlite:///./data.db"
    local_user_id: str = "local"

    # Phase 4 — SaaS settings
    auth_mode: str = "local"           # "local" | "jwt"
    redis_url: str = "redis://localhost:6379/0"
    task_backend: str = "apscheduler"  # "apscheduler" | "celery"
    allowed_origins: str = "http://localhost:8000,http://127.0.0.1:8000"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def load_config_yaml() -> dict:
    config_path = BASE_DIR / "config.yaml"
    if not config_path.exists():
        return {}
    with open(config_path) as f:
        return yaml.safe_load(f) or {}


@lru_cache
def get_yaml_config() -> dict:
    return load_config_yaml()


def is_service_enabled(service: str) -> bool:
    config = get_yaml_config()
    return config.get("services", {}).get(service, {}).get("enabled", False)


def get_enabled_services() -> list[str]:
    config = get_yaml_config()
    return [
        svc
        for svc, cfg in config.get("services", {}).items()
        if cfg.get("enabled", False)
    ]
