"""
Upload API — POST /api/v1/upload

multipart form fields:
  file           (binary) — image file
  target_service (string) — service name

Returns PhotoMeta as JSON.
"""
import os
import tempfile
import mimetypes
from dataclasses import asdict

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import JSONResponse

from backend.dependencies import get_current_user_id
from backend.limiter import limiter
from backend.services.upload import get_adapter_for_service, upload_to_service

# Issue #8: HTTP_422_UNPROCESSABLE_CONTENT replaces deprecated HTTP_422_UNPROCESSABLE_ENTITY
# Fallback for older starlette versions that don't have UNPROCESSABLE_CONTENT yet
_HTTP_422 = getattr(status, "HTTP_422_UNPROCESSABLE_CONTENT", status.HTTP_422_UNPROCESSABLE_ENTITY)

router = APIRouter(prefix="/upload", tags=["upload"])

_ALLOWED_IMAGE_MIMES = {
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/webp",
    "image/heic",
    "image/heif",
    "image/tiff",
    "image/bmp",
}


@router.post("")
@limiter.limit("10/minute")
async def upload_photo(
    request: Request,
    file: UploadFile = File(...),
    target_service: str = Form(...),
    user_id: str = Depends(get_current_user_id),
):
    """
    Upload a photo to the specified cloud service.

    - **file**: image binary (multipart)
    - **target_service**: one of `google_drive`, `google_photos`, `flickr`, `cloudflare_r2`
    """
    # Validate MIME type
    content_type = file.content_type or ""
    if content_type not in _ALLOWED_IMAGE_MIMES:
        raise HTTPException(
            status_code=_HTTP_422,
            detail=f"Unsupported file type: '{content_type}'. Only image files are accepted.",
        )

    # Check service availability before reading the whole file
    adapter = await get_adapter_for_service(target_service)
    if adapter is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service '{target_service}' not found or not connected. "
                   "Check the service is enabled and authenticated.",
        )

    # Write to temp file so adapter.upload(file_path, ...) works
    suffix = mimetypes.guess_extension(content_type) or ".jpg"
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp_path = tmp.name
            data = await file.read()
            tmp.write(data)

        # Use the adapter directly (already loaded above) to avoid a second DB query
        try:
            photo_meta = await adapter.upload(tmp_path, file.filename or "upload")
        except Exception as exc:
            raise RuntimeError(str(exc)) from exc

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
    """Convert PhotoMeta dataclass to JSON-serialisable dict."""
    d = asdict(photo_meta)
    # taken_at is datetime | None — convert to ISO string
    if d.get("taken_at") is not None:
        d["taken_at"] = d["taken_at"].isoformat()
    return d
