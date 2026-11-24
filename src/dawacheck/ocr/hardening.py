"""In-memory image hardening for prescription uploads (SPEC §5 step 2).

Enforces byte caps, sniffs real file magic bytes (rejecting PDFs, SVGs, HTML and
polyglots), inspects header dimensions before pixel decoding to block
decompression bombs, applies EXIF orientation, downscales to a bounded longest
edge, and re-encodes as a fresh RGB JPEG stripping all EXIF/GPS/XMP metadata.
Images stay strictly in RAM — never written to disk, database, caches or logs.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from io import BytesIO
from typing import Literal

from PIL import Image, ImageOps, UnidentifiedImageError

from dawacheck.ocr.schemas import ImageValidationError

MAX_UPLOAD_BYTES = 8 * 1024 * 1024  # 8 MiB
MAX_PIXELS = 25_000_000  # 25 megapixels (decompression bomb defense)
MAX_INPUT_DIMENSION = 8_000  # 8,000 px max width or height
TARGET_MAX_EDGE = 1_600  # longest side after downscaling (SPEC §5)
JPEG_QUALITY = 82

_ALLOWED_PIL_FORMATS = frozenset({"JPEG", "PNG", "WEBP"})


@dataclass(frozen=True, slots=True)
class HardenedImage:
    data: bytes
    media_type: Literal["image/jpeg"]
    width: int
    height: int
    original_width: int
    original_height: int
    original_bytes: int
    original_mime: str


def sniff_image_mime(raw_bytes: bytes) -> str | None:
    """Detect supported raster image MIME type solely from file magic bytes."""
    if len(raw_bytes) < 12:
        return None
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw_bytes[:4] == b"RIFF" and raw_bytes[8:12] == b"WEBP":
        return "image/webp"
    return None


def _flatten_to_rgb(img: Image.Image) -> Image.Image:
    """Convert any PIL image mode cleanly to opaque RGB over a white canvas."""
    if img.mode == "RGB":
        return img
    if img.mode in {"RGBA", "LA", "PA"} or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return img.convert("RGB")


def harden_image(
    raw_bytes: bytes,
    *,
    max_upload_bytes: int = MAX_UPLOAD_BYTES,
    max_pixels: int = MAX_PIXELS,
    max_input_dimension: int = MAX_INPUT_DIMENSION,
    target_max_edge: int = TARGET_MAX_EDGE,
    jpeg_quality: int = JPEG_QUALITY,
) -> HardenedImage:
    """Validate, EXIF-transpose, downscale and re-encode an uploaded photo in RAM."""
    if not raw_bytes:
        raise ImageValidationError("Uploaded image is empty.")
    if len(raw_bytes) > max_upload_bytes:
        raise ImageValidationError("Image exceeds the 8 MB upload limit.")

    sniffed_mime = sniff_image_mime(raw_bytes)
    if sniffed_mime is None:
        raise ImageValidationError(
            "Unsupported file type. Please upload a JPEG, PNG, or WebP photo."
        )

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            opened_cm = Image.open(BytesIO(raw_bytes))
        with opened_cm as opened:
            if opened.format not in _ALLOWED_PIL_FORMATS:
                raise ImageValidationError(
                    "Unsupported file type. Please upload a JPEG, PNG, or WebP photo."
                )

            orig_w, orig_h = opened.size
            if orig_w <= 0 or orig_h <= 0:
                raise ImageValidationError("Image dimensions are invalid.")
            if orig_w > max_input_dimension or orig_h > max_input_dimension:
                raise ImageValidationError("Image dimensions exceed safety limits.")
            if orig_w * orig_h > max_pixels:
                raise ImageValidationError("Image resolution exceeds safety limits.")

            # Decode pixels only after header bomb checks pass.
            transposed = ImageOps.exif_transpose(opened)
            rgb = _flatten_to_rgb(transposed)

            width, height = rgb.size
            longest = max(width, height)
            if longest > target_max_edge:
                scale = target_max_edge / longest
                new_w = max(1, round(width * scale))
                new_h = max(1, round(height * scale))
                rgb = rgb.resize((new_w, new_h), Image.Resampling.LANCZOS)

            # Copy raw pixels into a fresh Image instance so zero EXIF, GPS,
            # XMP, ICC profile, or comment metadata can survive re-encoding.
            clean = Image.frombytes("RGB", rgb.size, rgb.tobytes())
            out_buf = BytesIO()
            clean.save(out_buf, format="JPEG", quality=jpeg_quality, optimize=True)
            encoded = out_buf.getvalue()
            final_w, final_h = clean.size
    except ImageValidationError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ImageValidationError("Image resolution exceeds safety limits.") from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ImageValidationError("Uploaded file could not be decoded as a valid image.") from exc

    if not encoded or len(encoded) > max_upload_bytes:
        raise ImageValidationError("Processed image exceeds size limits.")

    return HardenedImage(
        data=encoded,
        media_type="image/jpeg",
        width=final_w,
        height=final_h,
        original_width=orig_w,
        original_height=orig_h,
        original_bytes=len(raw_bytes),
        original_mime=sniffed_mime,
    )
