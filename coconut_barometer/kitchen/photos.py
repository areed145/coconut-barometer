"""Recipe photos: kept as JPEGs no larger than 1600 px, so a few hundred recipes stay a few tens of MB."""
from __future__ import annotations

import io

MAX_SIDE = 1600
MAX_UPLOAD = 25 * 2**20


def normalize(data: bytes | None) -> bytes | None:
    """A JPEG at most MAX_SIDE on its long side, or None if it isn't a picture Pillow can read."""
    if not data:
        return None
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(data)) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            im.thumbnail((MAX_SIDE, MAX_SIDE))
            out = io.BytesIO()
            im.save(out, "JPEG", quality=85, optimize=True)
            return out.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return None
