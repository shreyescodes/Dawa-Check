"""Bronze: raw files exactly as they were downloaded, addressed by their SHA-256.

A file is stored under its own hash, so storing the same bytes twice is a no-op
and a stored file can never be silently replaced by different bytes. Reading
re-checks the hash: a file damaged on disk fails loudly instead of being parsed.

The filesystem store serves local runs and CI. A deployed pipeline will use an
object-store implementation of the same interface (ADR-007).
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path
from typing import Protocol

_SHA256 = re.compile(r"[0-9a-f]{64}")


class RawStoreError(Exception):
    """A raw file is missing, or its bytes no longer match its hash."""


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class RawStore(Protocol):
    def put(self, data: bytes) -> str:
        """Store the bytes and return their SHA-256 (hex)."""
        ...

    def get(self, sha256: str) -> bytes:
        """Return the bytes stored under this hash, verified."""
        ...

    def has(self, sha256: str) -> bool: ...


class FileRawStore:
    """Content-addressed files under `root/ab/cd/<sha256>`."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def _path(self, sha256: str) -> Path:
        if not _SHA256.fullmatch(sha256):
            raise RawStoreError(f"not a SHA-256 hex digest: {sha256!r}")
        return self._root / sha256[:2] / sha256[2:4] / sha256

    def put(self, data: bytes) -> str:
        digest = sha256_hex(data)
        path = self._path(digest)
        if path.exists():
            self.get(digest)  # an existing copy must still be intact
            return digest
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write to a temporary file and rename, so a crash never leaves half a file
        # under a valid name.
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".partial-")
        try:
            with os.fdopen(handle, "wb") as stream:
                stream.write(data)
            Path(temporary).replace(path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        return digest

    def get(self, sha256: str) -> bytes:
        path = self._path(sha256)
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            raise RawStoreError(f"no raw file stored for {sha256}") from None
        if sha256_hex(data) != sha256:
            raise RawStoreError(f"raw file {sha256} is damaged: its bytes no longer match")
        return data

    def has(self, sha256: str) -> bool:
        return self._path(sha256).exists()
