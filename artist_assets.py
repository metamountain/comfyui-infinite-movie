"""Infinite Movie · Artist assets (213-P2): the upload core of
POST /infinite_movie/artist/asset/upload. Decodes one PNG/JPEG/WebP (Pillow, CPU
only), applies the EXIF orientation, and writes it as an RGB/RGBA PNG - without
resizing - atomically into the project work folder (unique file name). A failure
leaves every existing file untouched. Returns {"file", "width", "height",
"source": "upload"}; the browser wires the file into the plan (P4)."""

from __future__ import annotations

import io
import os
import re
import uuid

from PIL import Image, ImageOps

from . import artist_nodes

# The accepted source formats (decoded with Pillow).
FORMATS = ("PNG", "JPEG", "WEBP")
# The upload limits (a storyboard asset, not a film frame).
MAX_UPLOAD_BYTES = 20 * 1024 * 1024   # 20 MB
MAX_PIXELS = 32 * 1024 * 1024         # 32 MP
MAX_DIMENSION = 8192

_PROJECT_KEY_RE = re.compile(r"^[0-9a-f]{12}$")
_ASSET_ID_RE = re.compile(r"^c\d+$")


def upload_asset(project_key: str, asset_id: str, image_bytes, root: str = None) -> dict:
    """Decode image_bytes (PNG/JPEG/WebP) and write it as an RGB/RGBA PNG into the
    project work folder (<output>/Infinite Movie/Storyboards/<project_key>/work/).
    The EXIF orientation is applied, the dimensions are preserved (no resize), the
    file name is unique (<asset_id>_<8 hex>.png) and the write is atomic (a failure
    leaves every existing file untouched).

    Raises ValueError on a bad project_key/asset_id, an empty or oversized file, an
    unsupported format, an oversized image (pixels/dimension) or a write failure."""
    key = str(project_key or "").strip().lower()
    if not _PROJECT_KEY_RE.match(key):
        raise ValueError(f"InfiniteMovieArtist: the project key is invalid: {project_key!r}")
    aid = str(asset_id or "").strip()
    if not _ASSET_ID_RE.match(aid):
        raise ValueError(f"InfiniteMovieArtist: the asset id is invalid: {asset_id!r}")

    data = bytes(image_bytes or b"")
    if not data:
        raise ValueError("InfiniteMovieArtist: the uploaded image is empty")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError(f"InfiniteMovieArtist: the uploaded image is too large "
                         f"({len(data)} bytes, max {MAX_UPLOAD_BYTES})")

    try:
        with Image.open(io.BytesIO(data)) as src:
            fmt = (src.format or "").upper()
            if fmt not in FORMATS:
                raise ValueError(f"InfiniteMovieArtist: the uploaded image must be a "
                                 f"PNG, JPEG or WebP file (got {fmt or 'unknown'})")
            im = ImageOps.exif_transpose(src.copy())
            w, h = im.size
            if w * h > MAX_PIXELS:
                raise ValueError(f"InfiniteMovieArtist: the uploaded image is too large "
                                 f"({w}x{h} pixels, max {MAX_PIXELS})")
            if max(w, h) > MAX_DIMENSION:
                raise ValueError(f"InfiniteMovieArtist: the uploaded image is too large "
                                 f"({w}x{h}, max dimension {MAX_DIMENSION})")
            has_alpha = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
            im = im.convert("RGBA" if has_alpha else "RGB")
            png = io.BytesIO()
            im.save(png, format="PNG")
            png_bytes = png.getvalue()
    except ValueError:
        raise
    except Exception as e:  # noqa: BLE001 - a corrupt file must not look like success
        raise ValueError(f"InfiniteMovieArtist: the uploaded image cannot be read: {e}")

    work = os.path.abspath(artist_nodes.work_dir_for_key(key))
    name = f"{aid}_{uuid.uuid4().hex[:8]}.png"
    final = os.path.join(work, name)
    tmp = os.path.join(work, f".{name}.tmp-{uuid.uuid4().hex[:8]}")
    try:
        os.makedirs(work, exist_ok=True)
        with open(tmp, "wb") as fh:
            fh.write(png_bytes)
        os.replace(tmp, final)
    except Exception:
        try:
            if os.path.isfile(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise
    return {"file": name, "width": w, "height": h, "source": "upload"}
