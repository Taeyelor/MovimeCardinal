import os
import re
from base64 import b64decode
from io import BytesIO
from logging import getLogger
from math import ceil
from pathlib import Path
from uuid import uuid4


MAX_COVER_BYTES = 8_000_000
MAX_COVER_PIXELS = 24_000_000
LOG = getLogger(__name__)
NAME = re.compile(r"[0-9a-f]{32}\.jpg")
PLACEHOLDER = b64decode(
    "/9j/4AAQSkZJRgABAgAAAQABAAD//gAQTGF2YzYyLjI4LjEwMQD/2wBDAAgEBAQEBAUFBQUFBQYG"
    "BgYGBgYGBgYGBgYHBwcICAgHBwcGBgcHCAgICAkJCQgICAgJCQoKCgwMCwsODg4RERT/xABNAAEB"
    "AAAAAAAAAAAAAAAAAAAABwEBAQEAAAAAAAAAAAAAAAAAAAMEEAEAAAAAAAAAAAAAAAAAAAAAEQEA"
    "AAAAAAAAAAAAAAAAAAAA/8AAEQgAMAAgAwEiAAIRAAMRAP/aAAwDAQACEQMRAD8AlADUmAAAAAAA"
    "AAA//9k="
)


def root():
    return Path(os.environ.get("CARDINAL_COVER_ROOT", "var/covers")).resolve()


def cover_path(name):
    if not NAME.fullmatch(name):
        raise ValueError("تصویر کاور در دسترس نیست.")
    path = (root() / name).resolve()
    if path.parent != root() or not path.is_file():
        raise ValueError("تصویر کاور در دسترس نیست.")
    return path


def store_cover(upload):
    from PIL import Image, ImageOps

    data = upload.read(MAX_COVER_BYTES + 1)
    if len(data) > MAX_COVER_BYTES:
        raise ValueError("حجم کاور باید کمتر از ۸ مگابایت باشد.")
    if data.startswith(b"\xff\xd8\xff"):
        format_name = "JPEG"
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        format_name = "PNG"
    else:
        raise ValueError("کاور باید تصویر JPEG یا PNG باشد.")
    try:
        with Image.open(BytesIO(data), formats=[format_name]) as image:
            if image.width * image.height > MAX_COVER_PIXELS:
                raise ValueError("ابعاد کاور بیش از حد بزرگ است.")
            ImageOps.exif_transpose(image, in_place=True)
            image.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
            rgba = image.convert("RGBA")
            width, height = rgba.size
            canvas = Image.new("RGB", (max(width, ceil(height / 10)), max(height, ceil(width / 10))),
                               "#24273a")
            canvas.paste(rgba, ((canvas.width - width) // 2, (canvas.height - height) // 2),
                         rgba.getchannel("A"))
            encoded = BytesIO()
            canvas.save(encoded, format="JPEG", quality=90)
    except Image.DecompressionBombError:
        raise ValueError("ابعاد کاور بیش از حد بزرگ است.") from None
    except (OSError, SyntaxError):
        raise ValueError("تصویر کاور ناقص است یا قابل خواندن نیست.") from None
    try:
        root().mkdir(parents=True, exist_ok=True)
        name = uuid4().hex + ".jpg"
        (root() / name).write_bytes(encoded.getvalue())
        return name
    except OSError:
        LOG.exception("Could not save anime cover")
        raise ValueError("ذخیرهٔ کاور انجام نشد؛ دسترسی پوشهٔ کاورها را بررسی کنید.") from None
