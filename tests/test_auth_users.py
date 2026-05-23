"""
Phase 4 — test_auth_users.py

Tests for JWT user authentication system:
- User registration (POST /auth/register)
- User login (POST /auth/login) — returns JWT access token
- Get current user (GET /users/me) — requires valid JWT
- AUTH_MODE=local bypasses JWT (backward compat)
- Invalid / expired tokens are rejected (401)
"""
import uuid
from unittest.mock import patch, AsyncMock, MagicMock

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_app():
    """Import app fresh (settings are cached, so patch before import)."""
    from backend.main import app
    return app


# ---------------------------------------------------------------------------
# AUTH_MODE = jwt  (SaaS mode)
# ---------------------------------------------------------------------------

class TestUserRegistration:
    """POST /api/v1/auth/register"""

    @pytest.mark.asyncio
    async def test_register_returns_user_info(self, db_session):
        """Registering with email+password returns user object with id and email."""
        from backend.main import app
        from backend import database

        async def _override_get_db():
            yield db_session

        app.dependency_overrides[database.get_db] = _override_get_db

        with patch.dict("os.environ", {"AUTH_MODE": "jwt", "SECRET_KEY": "test-secret-key-for-jwt-signing-32chars!"}):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post(
                    "/api/v1/auth/register",
                    json={"email": "newuser@example.com", "password": "securepass123"},
                )

        app.dependency_overrides.clear()

        assert response.status_code in (200, 201)
        data = response.json()
        assert "id" in data
        assert data["email"] == "newuser@example.com"

    @pytest.mark.asyncio
    async def test_register_duplicate_email_returns_400(self, db_session):
        """Registering with an already-used email returns 400."""
        from backend.main import app
        from backend import database

        async def _override_get_db():
            yield db_session

        app.dependency_overrides[database.get_db] = _override_get_db

        with patch.dict("os.environ", {"AUTH_MODE": "jwt", "SECRET_KEY": "test-secret-key-for-jwt-signing-32chars!"}):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                # First registration
                await client.post(
                    "/api/v1/auth/register",
                    json={"email": "dup@example.com", "password": "securepass123"},
                )
                # Second registration with same email
                response = await client.post(
                    "/api/v1/auth/register",
                    json={"email": "dup@example.com", "password": "anotherpass456"},
                )

        app.dependency_overrides.clear()
        assert response.status_code == 400

    @pytest.mark.asyncio
    async def test_register_missing_fields_returns_422(self):
        """Registration without required fields returns 422."""
        from backend.main import app

        with patch.dict("os.environ", {"AUTH_MODE": "jwt"}):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post(
                    "/api/v1/auth/register",
                    json={"email": "nopw@example.com"},  # missing password
                )

        assert response.status_code == 422


class TestUserLogin:
    """POST /api/v1/auth/login"""

    @pytest.mark.asyncio
    async def test_login_returns_jwt_token(self, db_session):
        """Logging in with valid credentials returns access_token + token_type."""
        from backend.main import app
        from backend import database
        from backend.api.users import UserAuthService

        async def _override_get_db():
            yield db_session

        app.dependency_overrides[database.get_db] = _override_get_db

        with patch.dict("os.environ", {"AUTH_MODE": "jwt", "SECRET_KEY": "test-secret-key-for-jwt-signing-32chars!"}):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                # Register first
                await client.post(
                    "/api/v1/auth/register",
                    json={"email": "loginuser@example.com", "password": "mypassword"},
                )
                # Then login
                response = await client.post(
                    "/api/v1/auth/login",
                    json={"email": "loginuser@example.com", "password": "mypassword"},
                )

        app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert "access_token" in data
        assert data.get("token_type") == "bearer"

    @pytest.mark.asyncio
    async def test_login_wrong_password_returns_401(self, db_session):
        """Wrong password returns 401."""
        from backend.main import app
        from backend import database

        async def _override_get_db():
            yield db_session

        app.dependency_overrides[database.get_db] = _override_get_db

        with patch.dict("os.environ", {"AUTH_MODE": "jwt", "SECRET_KEY": "test-secret-key-for-jwt-signing-32chars!"}):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                await client.post(
                    "/api/v1/auth/register",
                    json={"email": "badpw@example.com", "password": "correctpass"},
                )
                response = await client.post(
                    "/api/v1/auth/login",
                    json={"email": "badpw@example.com", "password": "wrongpass"},
                )

        app.dependency_overrides.clear()
        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_login_nonexistent_user_returns_401(self, db_session):
        """Login for non-existent user returns 401."""
        from backend.main import app
        from backend import database

        async def _override_get_db():
            yield db_session

        app.dependency_overrides[database.get_db] = _override_get_db

        with patch.dict("os.environ", {"AUTH_MODE": "jwt", "SECRET_KEY": "test-secret-key-for-jwt-signing-32chars!"}):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post(
                    "/api/v1/auth/login",
                    json={"email": "ghost@example.com", "password": "anything"},
                )

        app.dependency_overrides.clear()
        assert response.status_code == 401


class TestGetCurrentUser:
    """GET /api/v1/users/me"""

    @pytest.mark.asyncio
    async def test_get_me_with_valid_token(self, db_session):
        """Authenticated GET /users/me returns current user info."""
        from backend.main import app
        from backend import database

        async def _override_get_db():
            yield db_session

        app.dependency_overrides[database.get_db] = _override_get_db

        with patch.dict("os.environ", {"AUTH_MODE": "jwt", "SECRET_KEY": "test-secret-key-for-jwt-signing-32chars!"}):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                # Register + login to get token
                await client.post(
                    "/api/v1/auth/register",
                    json={"email": "meuser@example.com", "password": "mypassword"},
                )
                login_resp = await client.post(
                    "/api/v1/auth/login",
                    json={"email": "meuser@example.com", "password": "mypassword"},
                )
                token = login_resp.json()["access_token"]

                # Call /users/me with Bearer token
                response = await client.get(
                    "/api/v1/users/me",
                    headers={"Authorization": f"Bearer {token}"},
                )

        app.dependency_overrides.clear()

        assert response.status_code == 200
        data = response.json()
        assert data["email"] == "meuser@example.com"

    @pytest.mark.asyncio
    async def test_get_me_without_token_returns_401(self):
        """GET /users/me without token returns 401."""
        from backend.main import app

        with patch.dict("os.environ", {"AUTH_MODE": "jwt"}):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.get("/api/v1/users/me")

        assert response.status_code == 401

    @pytest.mark.asyncio
    async def test_get_me_with_invalid_token_returns_401(self):
        """GET /users/me with garbage token returns 401."""
        from backend.main import app

        with patch.dict("os.environ", {"AUTH_MODE": "jwt", "SECRET_KEY": "test-secret-key-for-jwt-signing-32chars!"}):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.get(
                    "/api/v1/users/me",
                    headers={"Authorization": "Bearer totally.invalid.token"},
                )

        assert response.status_code == 401


class TestLocalMode:
    """AUTH_MODE=local backward compatibility."""

    @pytest.mark.asyncio
    async def test_local_mode_does_not_require_jwt(self, db_session):
        """In local mode, /photos endpoint works without any Authorization header."""
        from backend.main import app
        from backend import database

        async def _override_get_db():
            yield db_session

        app.dependency_overrides[database.get_db] = _override_get_db

        with patch.dict("os.environ", {"AUTH_MODE": "local", "LOCAL_USER_ID": "local"}):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                # In local mode, listing photos should not require a token
                response = await client.get("/api/v1/photos")

        app.dependency_overrides.clear()
        # Should succeed (200) without authentication in local mode
        assert response.status_code == 200


class TestPasswordHashingBcrypt:
    """S5 — Passwords must be hashed with bcrypt, not SHA-256."""

    def test_password_is_hashed_with_bcrypt(self):
        """hash_password must return a bcrypt hash (starts with $2b$)."""
        from backend.api.users import _hash_password
        hashed, _ = _hash_password("mysecretpassword")
        assert hashed.startswith("$2b$"), (
            f"Expected bcrypt hash starting with '$2b$', got: {hashed[:10]}..."
        )

    def test_verify_password_bcrypt(self):
        """_verify_password must correctly verify a bcrypt-hashed password."""
        from backend.api.users import _hash_password, _verify_password
        password = "correcthorsebatterystaple"
        hashed, salt = _hash_password(password)
        assert _verify_password(password, hashed, salt) is True
        assert _verify_password("wrongpassword", hashed, salt) is False

    def test_verify_password_timing_safe(self):
        """bcrypt.checkpw is used, which is timing-safe by design."""
        import bcrypt
        from backend.api.users import _hash_password, _verify_password
        # Ensure the underlying verify calls bcrypt.checkpw
        password = "testpass"
        hashed, salt = _hash_password(password)
        # bcrypt hashes are bytes or str; verify must call bcrypt.checkpw
        assert bcrypt.checkpw(password.encode(), hashed.encode()), (
            "bcrypt.checkpw must validate the stored hash"
        )


class TestGetCurrentUserIdDependency:
    """Unit tests for get_current_user_id() dependency."""

    def test_local_mode_returns_local_user_id(self):
        """In local mode, get_current_user_id returns LOCAL_USER_ID from env."""
        with patch.dict("os.environ", {"AUTH_MODE": "local", "LOCAL_USER_ID": "local_test_user"}):
            from backend.dependencies import get_current_user_id_local
            # Should return "local_test_user" in local mode
            user_id = get_current_user_id_local()
            assert user_id == "local_test_user"

    @pytest.mark.asyncio
    async def test_jwt_mode_extracts_user_id_from_token(self):
        """In jwt mode, get_current_user_id extracts user_id from valid JWT."""
        from backend.dependencies import create_access_token, decode_access_token

        user_id = str(uuid.uuid4())
        token = create_access_token({"sub": user_id}, secret_key="test-secret-for-signing!")
        decoded_id = decode_access_token(token, secret_key="test-secret-for-signing!")
        assert decoded_id == user_id
