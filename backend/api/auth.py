import json
import secrets
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from google_auth_oauthlib.flow import Flow
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from backend.config import get_settings
from backend.database import get_db
from backend.models.service_token import ServiceToken
from backend.models.user import User
from backend.utils.crypto import encrypt_token, decrypt_token

router = APIRouter(prefix="/auth", tags=["auth"])

# Temporary in-memory store for Flickr OAuth1 request tokens
_flickr_request_tokens: dict[str, dict] = {}

_GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/drive.file",
    "openid",
    "email",
]

_state_store: dict[str, str] = {}


def _get_user_id() -> str:
    return get_settings().local_user_id


async def _ensure_user(db: AsyncSession, user_id: str) -> None:
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        db.add(User(id=user_id))
        await db.flush()


@router.get("/google/start")
async def google_start():
    settings = get_settings()
    if not settings.google_client_id or not settings.google_client_secret:
        raise HTTPException(status_code=400, detail="Google OAuth not configured")

    state = secrets.token_urlsafe(32)
    flow = Flow.from_client_config(
        {
            "web": {
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uris": [settings.google_redirect_uri],
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        },
        scopes=_GOOGLE_SCOPES,
    )
    flow.redirect_uri = settings.google_redirect_uri
    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        state=state,
        prompt="consent",
    )
    _state_store[state] = "pending"
    return {"auth_url": auth_url}


@router.get("/google/callback")
async def google_callback(
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    if state not in _state_store:
        raise HTTPException(status_code=400, detail="Invalid state parameter")
    del _state_store[state]

    settings = get_settings()
    flow = Flow.from_client_config(
        {
            "web": {
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uris": [settings.google_redirect_uri],
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
            }
        },
        scopes=_GOOGLE_SCOPES,
        state=state,
    )
    flow.redirect_uri = settings.google_redirect_uri
    flow.fetch_token(code=code)
    creds = flow.credentials

    user_id = _get_user_id()
    await _ensure_user(db, user_id)

    token_data = json.dumps(
        {
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
        }
    )

    result = await db.execute(
        select(ServiceToken).where(
            ServiceToken.user_id == user_id,
            ServiceToken.service == "google",
        )
    )
    existing = result.scalar_one_or_none()

    encrypted_access = encrypt_token(creds.token or "")
    encrypted_refresh = encrypt_token(creds.refresh_token or "") if creds.refresh_token else None

    if existing:
        existing.access_token = encrypted_access
        existing.refresh_token = encrypted_refresh
        existing.token_expiry = creds.expiry
        existing.extra_data = encrypt_token(token_data)
    else:
        db.add(
            ServiceToken(
                id=str(uuid.uuid4()),
                user_id=user_id,
                service="google",
                access_token=encrypted_access,
                refresh_token=encrypted_refresh,
                token_expiry=creds.expiry,
                extra_data=encrypt_token(token_data),
            )
        )

    return RedirectResponse(url="/?connected=google")


@router.get("/status")
async def auth_status(db: AsyncSession = Depends(get_db)):
    user_id = _get_user_id()
    result = await db.execute(
        select(ServiceToken).where(ServiceToken.user_id == user_id)
    )
    tokens = result.scalars().all()
    connected = {t.service for t in tokens}

    # 取得所有動態服務（含每個 R2 bucket）
    from backend.adapters.registry import get_all_enabled_adapters
    adapters = get_all_enabled_adapters()

    return {
        svc: "connected" if _service_key(svc) in connected else "disconnected"
        for svc in adapters.keys()
    }


def _service_key(service: str) -> str:
    if service in ("google_drive", "google_photos"):
        return "google"
    return service  # r2_imagepicker → r2_imagepicker（直接對應）


# ---------------------------------------------------------------------------
# Cloudflare R2 — API Key 驗證（不需要 OAuth）
# ---------------------------------------------------------------------------

@router.get("/cloudflare_r2/start")
async def r2_start(db: AsyncSession = Depends(get_db)):
    """驗證 R2 API Key，為每個 bucket 寫入 DB marker。"""
    settings = get_settings()
    if not settings.r2_access_key or not settings.r2_secret_key or not settings.r2_endpoint:
        raise HTTPException(status_code=400, detail="Cloudflare R2 not configured in .env")

    from backend.adapters.cloudflare_r2 import CloudflareR2Adapter
    from backend.adapters.registry import _get_r2_bucket_list

    buckets = _get_r2_bucket_list(settings)
    if not buckets:
        raise HTTPException(status_code=400, detail="No R2 buckets found")

    user_id = _get_user_id()
    await _ensure_user(db, user_id)

    connected = []
    for bucket in buckets:
        adapter = CloudflareR2Adapter(
            access_key=settings.r2_access_key,
            secret_key=settings.r2_secret_key,
            endpoint=settings.r2_endpoint,
            bucket=bucket,
        )
        if not await adapter.validate_token():
            continue

        service_key = f"r2_{bucket}"
        result = await db.execute(
            select(ServiceToken).where(
                ServiceToken.user_id == user_id,
                ServiceToken.service == service_key,
            )
        )
        existing = result.scalar_one_or_none()
        if existing:
            existing.access_token = encrypt_token("r2_api_key")
        else:
            db.add(ServiceToken(
                id=str(uuid.uuid4()),
                user_id=user_id,
                service=service_key,
                access_token=encrypt_token("r2_api_key"),
            ))
        connected.append(bucket)

    return {"auth_url": f"/?connected=cloudflare_r2&buckets={','.join(connected)}"}


# ---------------------------------------------------------------------------
# Flickr OAuth1 flow
# ---------------------------------------------------------------------------

@router.get("/flickr/start")
async def flickr_start():
    settings = get_settings()
    if not settings.flickr_api_key or not settings.flickr_api_secret:
        raise HTTPException(status_code=400, detail="Flickr OAuth not configured")

    import flickrapi
    flickr = flickrapi.FlickrAPI(
        settings.flickr_api_key,
        settings.flickr_api_secret,
        format="parsed-json",
    )

    # Get a request token
    request_token = flickr.get_request_token(oauth_callback=settings.flickr_redirect_uri)
    # flickrapi stores the request token internally; we persist oauth_token for lookup
    oauth_token = request_token["oauth_token"]
    _flickr_request_tokens[oauth_token] = {
        "oauth_token": request_token["oauth_token"],
        "oauth_token_secret": request_token["oauth_token_secret"],
    }

    auth_url = flickr.auth_url(perms="read")
    return {"auth_url": auth_url}


@router.get("/flickr/callback")
async def flickr_callback(
    oauth_token: str = Query(...),
    oauth_verifier: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    settings = get_settings()

    stored = _flickr_request_tokens.pop(oauth_token, None)
    if not stored:
        raise HTTPException(status_code=400, detail="Invalid oauth_token (unknown request token)")

    import flickrapi
    flickr = flickrapi.FlickrAPI(
        settings.flickr_api_key,
        settings.flickr_api_secret,
        format="parsed-json",
    )
    flickr.verifier = oauth_verifier

    access_token_resp = flickr.get_access_token(oauth_verifier)
    access_token = access_token_resp["oauth_token"]
    token_secret = access_token_resp["oauth_token_secret"]

    user_id = _get_user_id()
    await _ensure_user(db, user_id)

    extra = json.dumps({"access_token": access_token, "token_secret": token_secret})

    result = await db.execute(
        select(ServiceToken).where(
            ServiceToken.user_id == user_id,
            ServiceToken.service == "flickr",
        )
    )
    existing = result.scalar_one_or_none()

    encrypted_access = encrypt_token(access_token)
    encrypted_extra = encrypt_token(extra)

    if existing:
        existing.access_token = encrypted_access
        existing.extra_data = encrypted_extra
    else:
        db.add(
            ServiceToken(
                id=str(uuid.uuid4()),
                user_id=user_id,
                service="flickr",
                access_token=encrypted_access,
                extra_data=encrypted_extra,
            )
        )

    return RedirectResponse(url="/?connected=flickr")
