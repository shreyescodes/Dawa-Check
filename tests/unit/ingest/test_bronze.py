"""Tests for content-addressed bronze storage."""

from __future__ import annotations

from pathlib import Path

import pytest

from dawacheck.ingest.bronze import FileRawStore, RawStoreError, sha256_hex


def test_put_and_get_round_trip(tmp_path: Path) -> None:
    store = FileRawStore(tmp_path)
    payload = b"official nppa gazette bytes"

    digest = store.put(payload)

    assert digest == sha256_hex(payload)
    assert store.has(digest)
    assert store.get(digest) == payload


def test_put_same_bytes_twice_is_idempotent(tmp_path: Path) -> None:
    store = FileRawStore(tmp_path)
    payload = b"same bytes"

    first = store.put(payload)
    second = store.put(payload)

    assert first == second
    assert store.get(first) == payload


def test_get_detects_corrupted_file_on_disk(tmp_path: Path) -> None:
    store = FileRawStore(tmp_path)
    payload = b"original bytes"
    digest = store.put(payload)

    stored_path = tmp_path / digest[:2] / digest[2:4] / digest
    stored_path.write_bytes(b"tampered bytes")

    with pytest.raises(RawStoreError, match="damaged"):
        store.get(digest)
    with pytest.raises(RawStoreError, match="damaged"):
        store.put(payload)


def test_missing_or_malformed_digest_raises(tmp_path: Path) -> None:
    store = FileRawStore(tmp_path)
    missing = "0" * 64

    assert not store.has(missing)
    with pytest.raises(RawStoreError, match="no raw file"):
        store.get(missing)
    for bad in ("../etc/passwd", "not-a-hash", "A" * 64, "a" * 63):
        with pytest.raises(RawStoreError, match="not a SHA-256"):
            store.get(bad)
