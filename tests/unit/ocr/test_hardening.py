"""Tests for in-memory image hardening (EXIF stripping, orientation, bomb defense, MIME sniff)."""

from __future__ import annotations

import struct
import zlib
from io import BytesIO

import pytest
from PIL import Image

from dawacheck.ocr.hardening import TARGET_MAX_EDGE, harden_image, sniff_image_mime
from dawacheck.ocr.schemas import ImageValidationError


def _make_jpeg_bytes(
    width: int = 800,
    height: int = 600,
    *,
    with_exif_and_gps: bool = False,
    orientation: int | None = None,
) -> bytes:
    img = Image.new("RGB", (width, height), (240, 245, 250))
    buf = BytesIO()
    if with_exif_and_gps or orientation is not None:
        exif = Image.Exif()
        if with_exif_and_gps:
            exif[0x010F] = "SecretCameraMake"  # Make
            exif[0x0110] = "SecretPhoneModel"  # Model
            exif[0x010E] = "Patient-Aarav-SecretClinic-GPS"  # ImageDescription
            exif[0x0131] = "GPS-12.9716-77.5946"  # Software
        if orientation is not None:
            exif[0x0112] = orientation
        img.save(buf, format="JPEG", quality=85, exif=exif.tobytes())
    else:
        img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def _make_huge_dimension_png(width: int, height: int) -> bytes:
    """Create a tiny valid-header PNG claiming huge dimensions (decompression bomb header)."""

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(b"\x00"))
        + _chunk(b"IEND", b"")
    )


def test_harden_strips_exif_metadata_and_applies_orientation() -> None:
    raw = _make_jpeg_bytes(800, 400, with_exif_and_gps=True, orientation=6)
    assert b"SecretCameraMake" in raw
    assert b"Patient-Aarav-SecretClinic-GPS" in raw

    hardened = harden_image(raw)

    assert hardened.media_type == "image/jpeg"
    assert hardened.original_mime == "image/jpeg"
    # Orientation=6 rotates 90 deg CW, swapping 800x400 -> 400x800.
    assert hardened.width == 400
    assert hardened.height == 800
    assert b"SecretCameraMake" not in hardened.data
    assert b"SecretPhoneModel" not in hardened.data
    assert b"Patient-Aarav-SecretClinic-GPS" not in hardened.data
    assert b"GPS-12.9716" not in hardened.data
    assert b"Exif" not in hardened.data

    with Image.open(BytesIO(hardened.data)) as out_img:
        assert out_img.format == "JPEG"
        assert dict(out_img.getexif()) == {}


def test_harden_downscales_oversized_photo_preserving_aspect_ratio() -> None:
    raw = _make_jpeg_bytes(3000, 1500)
    hardened = harden_image(raw)

    assert hardened.original_width == 3000
    assert hardened.original_height == 1500
    assert hardened.width == TARGET_MAX_EDGE
    assert hardened.height == 800


def test_harden_accepts_rgba_png_and_flattens_transparency_onto_white() -> None:
    img = Image.new("RGBA", (200, 120), (0, 0, 0, 0))
    buf = BytesIO()
    img.save(buf, format="PNG")

    hardened = harden_image(buf.getvalue())
    assert hardened.original_mime == "image/png"
    assert hardened.media_type == "image/jpeg"
    with Image.open(BytesIO(hardened.data)) as out_img:
        pixel = out_img.getpixel((10, 10))
        assert isinstance(pixel, tuple)
        assert min(pixel) >= 250


def test_harden_accepts_webp_and_reencodes_as_jpeg() -> None:
    img = Image.new("RGB", (320, 240), (220, 220, 220))
    buf = BytesIO()
    img.save(buf, format="WEBP")

    hardened = harden_image(buf.getvalue())
    assert hardened.original_mime == "image/webp"
    assert hardened.media_type == "image/jpeg"
    assert sniff_image_mime(hardened.data) == "image/jpeg"


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"short",
        b"%PDF-1.7\n1 0 obj << /Type /Catalog >> endobj",
        b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>",
        b"<!DOCTYPE html><html><body>not an image</body></html>",
        b"GIF89a\x01\x00\x01\x00\x00\xff\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x00;",
        b"polyglot-prefix" + _make_jpeg_bytes(40, 40),
        b"\xff\xd8\xff\xe0corrupted-not-actually-a-jpeg-body",
    ],
)
def test_harden_rejects_non_images_and_corrupted_payloads(payload: bytes) -> None:
    with pytest.raises(ImageValidationError):
        harden_image(payload)


def test_harden_rejects_oversized_upload_bytes() -> None:
    raw = _make_jpeg_bytes(64, 64)
    with pytest.raises(ImageValidationError, match="8 MB"):
        harden_image(raw, max_upload_bytes=len(raw) - 1)


def test_harden_blocks_decompression_bomb_before_decoding_pixels() -> None:
    # Claims 10,000 x 10,000 (100 MP) in a < 150-byte PNG header.
    bomb = _make_huge_dimension_png(10_000, 10_000)
    assert len(bomb) < 512

    with pytest.raises(ImageValidationError, match="safety limits"):
        harden_image(bomb)

    # Also test pixel-count cap even when each side <= 8000 (e.g. 6000 x 6000 = 36 MP > 25 MP).
    bomb_mp = _make_huge_dimension_png(6_000, 6_000)
    with pytest.raises(ImageValidationError, match="safety limits"):
        harden_image(bomb_mp)
