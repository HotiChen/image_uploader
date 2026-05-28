"""
backend/api/users.py — Phase 4

User registration, login (JWT), and GET /users/me endpoints.

Routes:
    POST /auth/register  → create new user, return user info
    POST /auth/login     → verify credentials, return JWT access token
    GET  /users/me       → return current user info (requires JWT in jwt mode)

Only active when AUTH_MODE=jwt. In AUTH_MODE=local the routes still exist
but the /users/me endpoint uses the local user dependency.
"""
import asyncio
import uuid
from datetime import datetime, timezone

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database import get_db
from backend.dependencies import create_access_token, get_current_user_id
from backend.models.user import User

router = APIRouter(tags=["users"])


# ---------------------------------------------------------------------------
# Password hashing — bcrypt with cost factor 12
# ---------------------------------------------------------------------------

def _hash_password(password: str) -> str:
    """Hash a password with bcrypt (cost factor 12). Returns the hash string."""
    hashed_bytes = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12))
    return hashed_bytes.decode()


def _verify_password(password: str, hashed: str) -> bool:
    """Verify a password against its bcrypt hash."""
    return bcrypt.checkpw(password.encode(), hashed.encode())


# ---------------------------------------------------------------------------
# UserAuthService — handles user creation and lookup
# ---------------------------------------------------------------------------

class UserAuthService:
    """Encapsulates user auth logic for easy testing."""

    @staticmethod
    async def create_user(db: AsyncSession, email: str, password: str) -> User:
        """Create a new user. Raises 400 if email already exists."""
        result = await db.execute(select(User).where(User.email == email))
        existing = result.scalar_one_or_none()
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email already registered",
            )
        loop = asyncio.get_running_loop()
        hashed = await loop.run_in_executor(None, _hash_password, password)
        user = User(
            id=str(uuid.uuid4()),
            email=email,
            password_hash=hashed,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user

    @staticmethod
    async def authenticate_user(
        db: AsyncSession, email: str, password: str
    ) -> User | None:
        """Return User if credentials are valid, else None."""
        result = await db.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()
        if not user or not user.password_hash:
            return None
        loop = asyncio.get_running_loop()
        ok = await loop.run_in_executor(None, _verify_password, password, user.password_hash)
        if not ok:
            return None
        return user


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str

    @field_validator("password")
    @classmethod
    def password_min_length(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        if len(v.encode()) > 72:
            raise ValueError("Password must be at most 72 bytes")
        return v


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserResponse(BaseModel):
    id: str
    email: str | None

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

users_router = APIRouter(prefix="/users", tags=["users"])
auth_users_router = APIRouter(prefix="/auth", tags=["users"])


@auth_users_router.post("/register", response_model=UserResponse, status_code=201)
async def register(
    body: RegisterRequest,
    db: AsyncSession = Depends(get_db),
):
    """Register a new user with email and password."""
    user = await UserAuthService.create_user(db, body.email, body.password)
    return UserResponse(id=user.id, email=user.email)


@auth_users_router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    db: AsyncSession = Depends(get_db),
):
    """Login with email and password. Returns JWT access token."""
    user = await UserAuthService.authenticate_user(db, body.email, body.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token = create_access_token({"sub": user.id})
    return TokenResponse(access_token=token)


@users_router.get("/me", response_model=UserResponse)
async def get_me(
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    """Return the current authenticated user."""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return UserResponse(id=user.id, email=user.email)
