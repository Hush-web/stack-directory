"""Screenshot uploads for builder submissions.

Uploaded images are validated by both the declared content type and their
magic bytes (PNG, JPG or WebP, at most 5 MB each, at most 3 per submission)
and stored under ``app/static/uploads/`` with random UUID filenames. The
original client filename is never used on disk, which keeps paths safe and
non-guessable.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Iterable

from starlette.datastructures import UploadFile as StarletteUploadFile

UPLOAD_DIR = Path(__file__).resolve().parent / "static" / "uploads"
UPLOAD_URL_PREFIX = "/static/uploads/"
ALLOWED_TYPES: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
}
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_SCREENSHOTS = 3
_SAFE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")

__all__ = [
    "ALLOWED_TYPES",
    "MAX_SCREENSHOTS",
    "MAX_UPLOAD_BYTES",
    "UPLOAD_DIR",
    "UPLOAD_URL_PREFIX",
    "UploadError",
    "delete_upload",
    "sniff_image_type",
    "store_screenshots",
]


class UploadError(ValueError):
    """Raised when an uploaded screenshot fails validation."""


def sniff_image_type(data: bytes) -> str | None:
    """Return the image MIME type implied by the file's magic bytes."""

    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def delete_upload(url: str) -> None:
    """Remove one previously stored upload (ignores anything not ours)."""

    if not url or not url.startswith(UPLOAD_URL_PREFIX):
        return
    name = url[len(UPLOAD_URL_PREFIX) :]
    if not _SAFE_NAME_RE.match(name):
        return
    try:
        (UPLOAD_DIR / name).unlink(missing_ok=True)
    except OSError:
        pass


async def store_screenshots(files: Iterable[object]) -> tuple[list[str], str]:
    """Validate and store uploaded screenshots.

    Returns ``(saved_urls, error)``. On any failure every file saved during the
    call is removed again, so a rejected submission never leaves orphans behind.
    """

    candidates: list[StarletteUploadFile] = []
    for item in files:
        if not isinstance(item, StarletteUploadFile):
            continue
        if not (item.filename or "").strip():
            continue
        candidates.append(item)

    if len(candidates) > MAX_SCREENSHOTS:
        return [], "Upload up to 3 screenshots per submission."

    saved: list[str] = []
    try:
        for upload in candidates:
            declared = (upload.content_type or "").split(";")[0].strip().lower()
            data = await upload.read(MAX_UPLOAD_BYTES + 1)
            if len(data) > MAX_UPLOAD_BYTES:
                raise UploadError("Each screenshot must be 5 MB or smaller.")
            if not data:
                raise UploadError("One of the screenshots was empty. Choose a PNG, JPG or WebP image.")
            sniffed = sniff_image_type(data)
            if declared not in ALLOWED_TYPES or sniffed is None or sniffed != declared:
                raise UploadError("Screenshots must be PNG, JPG or WebP images.")
            filename = f"{uuid.uuid4().hex}{ALLOWED_TYPES[sniffed]}"
            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            (UPLOAD_DIR / filename).write_bytes(data)
            saved.append(UPLOAD_URL_PREFIX + filename)
        return saved, ""
    except UploadError as exc:
        for url in saved:
            delete_upload(url)
        return [], str(exc)
