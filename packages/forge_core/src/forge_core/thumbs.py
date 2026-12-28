"""Small WebP copies of the asset previews, for the gallery and the project covers.

Kept in `<project>/.forge/thumbs` (regenerable). The name carries the version folder, the modification time and the
size of the original, so a new version or a file rewritten in place gets a new thumbnail and the old one is dropped.
"""
from __future__ import annotations

import hashlib
import os
import threading
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

SIDES = (256, 512)
FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}   # a GIF would lose its animation
MAX_PIXELS = 120_000_000
_slots = threading.Semaphore(3)   # decoding large renders takes memory


def thumb_url(slug: str, asset: str, version: int, file: str | None) -> str | None:
    """Address of the thumbnail of a preview, or None when the original has to be used."""
    if not file or Path(file).suffix.lower() not in FORMATS:
        return None
    return f"/api/projects/{slug}/thumbs/{asset}/v{version:03d}/{file}"


def thumbnail(root: Path, source: Path, side: int) -> Path:
    """The cached thumbnail of `source`; the original itself when it is already small or cannot be read."""
    st = source.stat()
    name = hashlib.sha1(source.relative_to(root).as_posix().encode(), usedforsecurity=False).hexdigest()[:20]
    folder = root / ".forge" / "thumbs"
    dest = folder / f"{name}-{side}-{st.st_mtime_ns:x}-{st.st_size:x}.webp"
    if dest.is_file():
        return dest
    from PIL import Image

    with _slots:
        if dest.is_file():
            return dest
        try:
            with Image.open(source, formats=(FORMATS[source.suffix.lower()],)) as im:
                if max(im.size) <= side or im.width * im.height > MAX_PIXELS:
                    return source
                im.draft("RGB", (side * 2, side * 2))   # JPEG: decodes at a lower resolution
                small = im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB")
                small.thumbnail((side, side), Image.Resampling.LANCZOS)
                folder.mkdir(parents=True, exist_ok=True)
                tmp = folder / f"{uuid.uuid4().hex}.tmp"
                try:
                    small.save(tmp, "WEBP", quality=84)
                    os.replace(tmp, dest)
                finally:
                    tmp.unlink(missing_ok=True)
        except Exception:  # noqa: BLE001 (whatever Pillow or the disk says: the original still works)
            return dest if dest.is_file() else source
        for old in folder.glob(f"{name}-{side}-*.webp"):
            if old != dest:
                try:
                    old.unlink()
                except OSError:   # being sent to a browser right now
                    pass
    return dest


def build_router(projects) -> APIRouter:
    router = APIRouter()

    @router.get("/api/projects/{slug}/thumbs/{path:path}")
    def get_thumb(slug: str, path: str, request: Request, side: int = 512) -> Response:
        try:
            root = projects.resolve(slug).root.resolve()
        except (KeyError, FileNotFoundError, ValueError):
            raise HTTPException(404) from None
        assets = root / "assets"
        source = (assets / path).resolve()
        if side not in SIDES or not source.is_relative_to(assets) or source.suffix.lower() not in FORMATS or not source.is_file():
            raise HTTPException(404)
        f = thumbnail(root, source, side)
        st = source.stat()
        headers = {"Cache-Control": "no-cache", "ETag": f'"{st.st_mtime_ns:x}-{st.st_size:x}-{side}"'}
        if request.headers.get("if-none-match") == headers["ETag"]:
            return Response(status_code=304, headers=headers)
        return FileResponse(f, headers=headers)

    return router
