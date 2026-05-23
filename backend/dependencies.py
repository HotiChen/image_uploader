"""
backend/dependencies.py — Phase 4

Provides get_current_user_id() FastAPI dependency.

AUTH_MODE=local  → returns LOCAL_USER_ID from env (no token required)
AUTH_MODE=jwt    → extracts and validates JWT from Authorization header

Also provides JWT helper functions for create/decode operations.
"""
import os
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

try:
    from jose import JWTError, jwt as jose_jwt
    _JOSE_AVAILABLE = True
except ImportError:
    _JOSE_AVAILABLE = False

# ---------------------------------------------------------------------------
# JWT configuration
# ---------------------------------------------------------------------------

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24  # 24 hours

_bearer_scheme = HTTPBearer(auto_error=False)


def _get_secret_key() -> str:
    """Read JWT secret key from environment."""
    key = os.environ.get("SECRET_KEY", "")
    if not key:
        from backend.config import get_settings
        key = get_settings().secret_key
    return key


def _get_auth_mode() -> str:
    """Read AUTH_MODE from environment. Defaults to 'local'."""
    return os.environ.get("AUTH_MODE", "local")


# ---------------------------------------------------------------------------
# JWT token utilities
# ---------------------------------------------------------------------------

def create_access_token(
    data: dict,
    secret_key: str | None = None,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a signed JWT access token.

    Args:
        data: Payload dict (must contain 'sub' = user_id).
        secret_key: Override key (used in tests). Defaults to env SECRET_KEY.
        expires_delta: Token lifetime. Defaults to ACCESS_TOKEN_EXPIRE_MINUTES.

    Returns:
        Encoded JWT string.
    """
    if not _JOSE_AVAILABLE:
        raise RuntimeError("python-jose is required for JWT mode. Install it: pip install python-jose[cryptography]")

    secret = secret_key or _get_secret_key()
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jose_jwt.encode(to_encode, secret, algorithm=ALGORITHM)


def decode_access_token(
    token: str,
    secret_key: str | None = None,
) -> str:
    """Decode and validate a JWT token. Returns user_id (sub claim).

    Raises:
        HTTPException(401): if token is invalid or expired.
    """
    if not _JOSE_AVAILABLE:
        raise RuntimeError("python-jose is required for JWT mode.")

    secret = secret_key or _get_secret_key()
    try:
        payload = jose_jwt.decode(token, secret, algorithms=[ALGORITHM])
        user_id: str | None = payload.get("sub")
        if user_id is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token missing 'sub' claim",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return user_id
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )


# ---------------------------------------------------------------------------
# FastAPI dependency: get_current_user_id
# ---------------------------------------------------------------------------

def get_current_user_id_local() -> str:
    """Return LOCAL_USER_ID from environment (used in local mode)."""
    return os.environ.get("LOCAL_USER_ID", "local")


async def get_current_user_id(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)] = None,
) -> str:
    """FastAPI dependency that returns the current user's ID.

    - AUTH_MODE=local → returns LOCAL_USER_ID (no token needed)
    - AUTH_MODE=jwt   → validates Bearer token and extracts user_id
    """
    auth_mode = _get_auth_mode()

    if auth_mode == "local":
        return get_current_user_id_local()

    # JWT mode — token is required
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_access_token(credentials.credentials)
