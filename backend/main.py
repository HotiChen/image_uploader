import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from backend.database import init_db
from backend.limiter import limiter
from backend.api.auth import router as auth_router
from backend.api.stats import router as stats_router
from backend.api.sync import router as sync_router
from backend.api.photos import router as photos_router
from backend.api.duplicates import router as duplicates_router
from backend.api.upload import router as upload_router
from backend.api.users import users_router, auth_users_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()

    # Determine which task backend to use
    from backend.config import get_settings
    settings = get_settings()

    if settings.task_backend == "celery":
        logger.info("Task backend: Celery (workers must be started separately)")
    else:
        # Default: APScheduler
        from backend.tasks.sync_task import create_scheduler
        scheduler = create_scheduler()
        scheduler.start()
        logger.info("APScheduler started — sync job registered")

        try:
            yield
        finally:
            scheduler.shutdown(wait=False)
            logger.info("APScheduler stopped")
        return

    yield


def _get_allowed_origins() -> list[str]:
    """Read ALLOWED_ORIGINS from env (comma-separated). Fallback to localhost."""
    from backend.config import get_settings
    raw = get_settings().allowed_origins
    if not raw:
        return ["http://localhost:8000", "http://127.0.0.1:8000"]
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


app = FastAPI(title="Photo Manager", version="0.1.0", lifespan=lifespan)

# Attach rate limiter to app state
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_get_allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

API_PREFIX = "/api/v1"
app.include_router(auth_router, prefix=API_PREFIX)
app.include_router(auth_users_router, prefix=API_PREFIX)
app.include_router(users_router, prefix=API_PREFIX)
app.include_router(stats_router, prefix=API_PREFIX)
app.include_router(sync_router, prefix=API_PREFIX)
app.include_router(photos_router, prefix=API_PREFIX)
app.include_router(duplicates_router, prefix=API_PREFIX)
app.include_router(upload_router, prefix=API_PREFIX)

_frontend_dir = Path(__file__).parent.parent / "frontend"
if _frontend_dir.exists():
    app.mount("/static", StaticFiles(directory=str(_frontend_dir)), name="static")

    @app.get("/")
    async def serve_index():
        return FileResponse(str(_frontend_dir / "index.html"))
