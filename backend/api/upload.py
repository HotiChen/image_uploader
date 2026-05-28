"""
Upload API — POST /api/v1/upload
"""
import os
import tempfile
import mimetypes
import uuid
from dataclasses import asdict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import JSONResponse
from PIL import Image, UnidentifiedImageError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database import get_db
from backend.dependencies import get_current_user_id
from backend.limiter import limiter
from backend.models.photo import Photo
from backend.services.upload import get_adapter_for_service

_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", status.HTTP_422_UNPROCESSABLE_ENTITY)

router = APIRouter(prefix="/upload", tags=["upload"])

_ALLOWED_IMAGE_MIMES = {
    "image/jpeg", "image/png", "image/gif", "image/webp",
    "image/heic", "image/heif", "image/tiff", "image/bmp",
}

MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB


@router.post("")
@limiter.limit("10/minute")
async def upload_photo(
    request: Request,
    file: UploadFile = File(...),
    target_service: str = Form(...),
    user_id: str = Depends(get_current_user_id),
    db: AsyncSession = Depends(get_db),
):
    # Validate MIME type from Content-Type header (fast check)
    content_type = file.content_type or ""
    if content_type not in _ALLOWED_IMAGE_MIMES:
        raise HTTPException(
            status_code=_HTTP_422,
            detail=f"Unsupported file type: '{content_type}'. Only image files are accepted.",
        )

    # Check service availability before reading the whole file
    adapter = await get_adapter_for_service(target_service, db)
    if adapter is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service '{target_service}' not found or not connected.",
        )

    suffix = mimetypes.guess_extension(content_type) or ".jpg"
    tmp_path: str | None = None
    try:
        # Read file with size limit
        data = await file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File too large. Maximum allowed size is {MAX_UPLOAD_BYTES // (1024*1024)} MB.",
            )

        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp_path = tmp.name
            tmp.write(data)

        # Magic bytes validation via Pillow (defence against spoofed Content-Type)
        try:
            img = Image.open(tmp_path)
            img.verify()
        except (UnidentifiedImageError, Exception):
            raise HTTPException(
                status_code=_HTTP_422,
                detail="File content is not a valid image.",
            )

        # Upload to cloud service
        photo_meta = await adapter.upload(tmp_path, file.filename or "upload")

        # Persist to local DB so it appears in the photo browser immediately
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        db.add(Photo(
            id=str(uuid.uuid4()),
            user_id=user_id,
            service=target_service,
            remote_id=photo_meta.remote_id,
            filename=photo_meta.filename,
            file_size=photo_meta.file_size or len(data),
            width=photo_meta.width,
            height=photo_meta.height,
            taken_at=photo_meta.taken_at,
            thumbnail_url=photo_meta.thumbnail_url,
            synced_at=now,
        ))
        # get_db auto-commits on success

    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Upload failed: {exc}",
        )
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)

    return JSONResponse(content=_photo_meta_to_dict(photo_meta))


def _photo_meta_to_dict(photo_meta) -> dict:
    d = asdict(photo_meta)
    if d.get("taken_at") is not None:
        d["taken_at"] = d["taken_at"].isoformat()
    return d
