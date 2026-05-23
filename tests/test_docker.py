"""
Phase 4 — test_docker.py

Tests for Docker/deployment configuration:
- Dockerfile exists and has valid basic structure
- docker-compose.yml exists and is valid YAML
- docker-compose.yml includes required services: api, worker, redis, postgres
- .dockerignore exists
- alembic.ini and alembic/ directory exist
- .env.example contains all required Phase 4 keys
"""
import os
import subprocess
from pathlib import Path

import pytest
import yaml

# ---------------------------------------------------------------------------
# Project root path
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).parent.parent


# ---------------------------------------------------------------------------
# Dockerfile tests
# ---------------------------------------------------------------------------

class TestDockerfile:
    """Test that Dockerfile exists and has valid structure."""

    def test_dockerfile_exists(self):
        """Dockerfile exists at project root."""
        dockerfile = PROJECT_ROOT / "Dockerfile"
        assert dockerfile.exists(), f"Dockerfile not found at {dockerfile}"

    def test_dockerfile_has_from_instruction(self):
        """Dockerfile contains at least one FROM instruction."""
        dockerfile = PROJECT_ROOT / "Dockerfile"
        content = dockerfile.read_text()
        assert "FROM" in content, "Dockerfile missing FROM instruction"

    def test_dockerfile_has_workdir(self):
        """Dockerfile sets a WORKDIR."""
        dockerfile = PROJECT_ROOT / "Dockerfile"
        content = dockerfile.read_text()
        assert "WORKDIR" in content, "Dockerfile missing WORKDIR instruction"

    def test_dockerfile_has_copy_requirements(self):
        """Dockerfile copies requirements.txt."""
        dockerfile = PROJECT_ROOT / "Dockerfile"
        content = dockerfile.read_text()
        assert "requirements" in content.lower(), "Dockerfile does not reference requirements"

    def test_dockerfile_has_cmd_or_entrypoint(self):
        """Dockerfile has CMD or ENTRYPOINT to run the app."""
        dockerfile = PROJECT_ROOT / "Dockerfile"
        content = dockerfile.read_text()
        assert "CMD" in content or "ENTRYPOINT" in content, \
            "Dockerfile missing CMD/ENTRYPOINT"

    def test_dockerfile_multi_stage_build(self):
        """Dockerfile uses multi-stage build (multiple FROM instructions)."""
        dockerfile = PROJECT_ROOT / "Dockerfile"
        content = dockerfile.read_text()
        from_count = content.upper().count("\nFROM ") + (1 if content.upper().startswith("FROM ") else 0)
        assert from_count >= 2, \
            f"Expected multi-stage build (>=2 FROM), found {from_count}"


# ---------------------------------------------------------------------------
# docker-compose.yml tests
# ---------------------------------------------------------------------------

class TestDockerCompose:
    """Test that docker-compose.yml is valid and contains required services."""

    def test_docker_compose_exists(self):
        """docker-compose.yml exists at project root."""
        compose_file = PROJECT_ROOT / "docker-compose.yml"
        assert compose_file.exists(), f"docker-compose.yml not found at {compose_file}"

    def test_docker_compose_is_valid_yaml(self):
        """docker-compose.yml can be parsed as YAML without errors."""
        compose_file = PROJECT_ROOT / "docker-compose.yml"
        content = compose_file.read_text()
        # Should not raise
        parsed = yaml.safe_load(content)
        assert parsed is not None, "docker-compose.yml is empty or invalid"

    def test_docker_compose_has_services_key(self):
        """docker-compose.yml has a 'services' top-level key."""
        compose_file = PROJECT_ROOT / "docker-compose.yml"
        parsed = yaml.safe_load(compose_file.read_text())
        assert "services" in parsed, "docker-compose.yml missing 'services' key"

    def test_docker_compose_has_api_service(self):
        """docker-compose.yml includes an 'api' service."""
        compose_file = PROJECT_ROOT / "docker-compose.yml"
        parsed = yaml.safe_load(compose_file.read_text())
        services = parsed.get("services", {})
        assert "api" in services, f"'api' service not in docker-compose.yml. Found: {list(services.keys())}"

    def test_docker_compose_has_worker_service(self):
        """docker-compose.yml includes a 'worker' service (Celery worker)."""
        compose_file = PROJECT_ROOT / "docker-compose.yml"
        parsed = yaml.safe_load(compose_file.read_text())
        services = parsed.get("services", {})
        assert "worker" in services, f"'worker' service not in docker-compose.yml. Found: {list(services.keys())}"

    def test_docker_compose_has_redis_service(self):
        """docker-compose.yml includes a 'redis' service."""
        compose_file = PROJECT_ROOT / "docker-compose.yml"
        parsed = yaml.safe_load(compose_file.read_text())
        services = parsed.get("services", {})
        assert "redis" in services, f"'redis' service not in docker-compose.yml. Found: {list(services.keys())}"

    def test_docker_compose_has_postgres_service(self):
        """docker-compose.yml includes a 'postgres' service."""
        compose_file = PROJECT_ROOT / "docker-compose.yml"
        parsed = yaml.safe_load(compose_file.read_text())
        services = parsed.get("services", {})
        assert "postgres" in services, f"'postgres' service not in docker-compose.yml. Found: {list(services.keys())}"

    def test_api_service_exposes_port_8000(self):
        """The 'api' service exposes port 8000."""
        compose_file = PROJECT_ROOT / "docker-compose.yml"
        parsed = yaml.safe_load(compose_file.read_text())
        api_service = parsed["services"]["api"]
        ports = api_service.get("ports", [])
        port_strs = [str(p) for p in ports]
        assert any("8000" in p for p in port_strs), \
            f"api service ports do not include 8000: {ports}"

    def test_worker_depends_on_redis(self):
        """The 'worker' service depends on 'redis'."""
        compose_file = PROJECT_ROOT / "docker-compose.yml"
        parsed = yaml.safe_load(compose_file.read_text())
        worker_service = parsed["services"]["worker"]
        depends_on = worker_service.get("depends_on", [])
        # depends_on can be list or dict
        if isinstance(depends_on, dict):
            deps = list(depends_on.keys())
        else:
            deps = depends_on
        assert "redis" in deps, f"worker does not depend on redis: {deps}"


# ---------------------------------------------------------------------------
# .dockerignore tests
# ---------------------------------------------------------------------------

class TestDockerIgnore:
    """Test that .dockerignore exists and has appropriate entries."""

    def test_dockerignore_exists(self):
        """.dockerignore exists at project root."""
        dockerignore = PROJECT_ROOT / ".dockerignore"
        assert dockerignore.exists(), ".dockerignore not found at project root"

    def test_dockerignore_excludes_env(self):
        """.dockerignore excludes .env file."""
        dockerignore = PROJECT_ROOT / ".dockerignore"
        content = dockerignore.read_text()
        assert ".env" in content, ".dockerignore should exclude .env"

    def test_dockerignore_excludes_data_db(self):
        """.dockerignore excludes data.db (SQLite database)."""
        dockerignore = PROJECT_ROOT / ".dockerignore"
        content = dockerignore.read_text()
        assert "data.db" in content or "*.db" in content, \
            ".dockerignore should exclude .db files"


# ---------------------------------------------------------------------------
# Alembic configuration tests
# ---------------------------------------------------------------------------

class TestAlembicConfig:
    """Test that Alembic migration setup exists."""

    def test_alembic_ini_exists(self):
        """alembic.ini exists at project root."""
        alembic_ini = PROJECT_ROOT / "alembic.ini"
        assert alembic_ini.exists(), "alembic.ini not found at project root"

    def test_alembic_directory_exists(self):
        """alembic/ directory exists at project root."""
        alembic_dir = PROJECT_ROOT / "alembic"
        assert alembic_dir.is_dir(), "alembic/ directory not found"

    def test_alembic_env_py_exists(self):
        """alembic/env.py exists."""
        env_py = PROJECT_ROOT / "alembic" / "env.py"
        assert env_py.exists(), "alembic/env.py not found"

    def test_alembic_versions_directory_exists(self):
        """alembic/versions/ directory exists."""
        versions_dir = PROJECT_ROOT / "alembic" / "versions"
        assert versions_dir.is_dir(), "alembic/versions/ directory not found"

    def test_initial_migration_exists(self):
        """At least one migration file exists in alembic/versions/."""
        versions_dir = PROJECT_ROOT / "alembic" / "versions"
        migration_files = list(versions_dir.glob("*.py"))
        assert len(migration_files) >= 1, \
            f"No migration files found in {versions_dir}"


# ---------------------------------------------------------------------------
# .env.example Phase 4 keys tests
# ---------------------------------------------------------------------------

class TestEnvExample:
    """Test that .env.example contains all required Phase 4 variables."""

    def test_env_example_exists(self):
        """.env.example exists."""
        env_example = PROJECT_ROOT / ".env.example"
        assert env_example.exists(), ".env.example not found"

    def test_env_example_has_auth_mode(self):
        """.env.example includes AUTH_MODE variable."""
        env_example = PROJECT_ROOT / ".env.example"
        content = env_example.read_text()
        assert "AUTH_MODE" in content, ".env.example missing AUTH_MODE"

    def test_env_example_has_redis_url(self):
        """.env.example includes REDIS_URL variable."""
        env_example = PROJECT_ROOT / ".env.example"
        content = env_example.read_text()
        assert "REDIS_URL" in content, ".env.example missing REDIS_URL"

    def test_env_example_has_task_backend(self):
        """.env.example includes TASK_BACKEND variable."""
        env_example = PROJECT_ROOT / ".env.example"
        content = env_example.read_text()
        assert "TASK_BACKEND" in content, ".env.example missing TASK_BACKEND"

    def test_env_example_has_allowed_origins(self):
        """.env.example includes ALLOWED_ORIGINS variable."""
        env_example = PROJECT_ROOT / ".env.example"
        content = env_example.read_text()
        assert "ALLOWED_ORIGINS" in content, ".env.example missing ALLOWED_ORIGINS"

    def test_env_example_has_postgres_url(self):
        """.env.example includes POSTGRES_URL or DATABASE_URL for PostgreSQL."""
        env_example = PROJECT_ROOT / ".env.example"
        content = env_example.read_text()
        assert "POSTGRES_URL" in content or "DATABASE_URL" in content, \
            ".env.example missing POSTGRES_URL/DATABASE_URL"
