"""
Tests for Pydantic V2 config upgrade — Phase 3 (issue #5).

Verifies that after upgrading `class Config` → `model_config = ConfigDict(...)`,
Settings still loads all expected fields correctly.
"""
import os
from unittest.mock import patch

import pytest
from pydantic import ConfigDict


class TestSettingsLoadsCorrectly:
    """Settings should load from environment variables correctly after V2 upgrade."""

    def test_settings_has_no_deprecation_warning(self):
        """Instantiating Settings should not produce Pydantic V2 deprecation warnings."""
        import warnings
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            from backend.config import Settings
            s = Settings()
        pydantic_warnings = [
            w for w in caught
            if "DeprecationWarning" in str(w.category) and "pydantic" in str(w.filename).lower()
        ]
        assert len(pydantic_warnings) == 0, (
            f"Pydantic V2 DeprecationWarning detected: {[str(w.message) for w in pydantic_warnings]}"
        )

    def test_settings_uses_model_config(self):
        """Settings class must use model_config = ConfigDict(...), not class Config."""
        from backend.config import Settings
        # model_config is a class attribute (ConfigDict) in Pydantic V2
        assert hasattr(Settings, "model_config"), (
            "Settings must define 'model_config' (Pydantic V2 style), not inner 'class Config'"
        )
        # Must NOT have the old-style inner Config class
        assert not hasattr(Settings, "Config") or not isinstance(
            getattr(Settings, "Config", None), type
        ), "Settings must not use old-style inner 'class Config'"

    def test_default_values_are_correct(self):
        """Default values must match .env.example spec."""
        from backend.config import Settings
        s = Settings()
        assert s.database_url == "sqlite:///./data.db"
        assert s.local_user_id == "local"
        assert s.google_redirect_uri == "http://localhost:8000/api/v1/auth/google/callback"
        assert s.flickr_redirect_uri == "http://localhost:8000/api/v1/auth/flickr/callback"

    def test_env_override_works(self):
        """Environment variables must override defaults."""
        with patch.dict(os.environ, {
            "DATABASE_URL": "postgresql://test:test@localhost/testdb",
            "LOCAL_USER_ID": "user123",
        }):
            from backend.config import Settings
            s = Settings()
            assert s.database_url == "postgresql://test:test@localhost/testdb"
            assert s.local_user_id == "user123"

    def test_extra_env_vars_are_ignored(self):
        """Extra environment variables should not cause validation errors (extra='ignore')."""
        with patch.dict(os.environ, {"SOME_RANDOM_ENV_VAR": "value"}):
            from backend.config import Settings
            try:
                s = Settings()
            except Exception as e:
                pytest.fail(f"Settings raised on extra env var: {e}")

    def test_r2_fields_have_empty_defaults(self):
        """R2 credentials default to empty string (not None)."""
        from backend.config import Settings
        s = Settings()
        assert s.r2_access_key == ""
        assert s.r2_secret_key == ""
        assert s.r2_endpoint == ""
        assert s.r2_bucket == ""

    def test_get_settings_returns_same_instance(self):
        """get_settings() is cached — same instance returned on repeated calls."""
        from backend.config import get_settings
        s1 = get_settings()
        s2 = get_settings()
        assert s1 is s2

    def test_is_service_enabled(self):
        """is_service_enabled() reads from config.yaml correctly."""
        from backend.config import is_service_enabled
        # config.yaml has cloudflare_r2: enabled: true
        # (we can only test it doesn't raise; actual value depends on file)
        result = is_service_enabled("cloudflare_r2")
        assert isinstance(result, bool)

    def test_get_enabled_services_returns_list(self):
        """get_enabled_services() returns a list of strings."""
        from backend.config import get_enabled_services
        services = get_enabled_services()
        assert isinstance(services, list)
        for s in services:
            assert isinstance(s, str)


class TestCryptoRequiresSecretKey:
    """S4 — SECRET_KEY must be explicitly set; silent fallback is a security risk."""

    def test_crypto_raises_if_secret_key_missing(self):
        """If SECRET_KEY is empty, encrypt_token must raise RuntimeError, not silently use a temp key."""
        import os
        import importlib
        from unittest.mock import patch

        # Patch settings so secret_key is empty, and reset the cached Fernet instance
        with patch.dict(os.environ, {"SECRET_KEY": ""}):
            # Force reload of crypto module to clear the cached _fernet singleton
            import backend.utils.crypto as crypto_mod
            crypto_mod._fernet = None  # reset singleton

            with patch("backend.config.get_settings") as mock_settings:
                mock_settings.return_value.secret_key = ""
                with pytest.raises(RuntimeError, match="SECRET_KEY"):
                    crypto_mod.encrypt_token("test_plaintext")

        # Clean up singleton so other tests use the real key
        crypto_mod._fernet = None
